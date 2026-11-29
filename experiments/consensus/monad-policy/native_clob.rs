//! In-process native application / real EthBlockPolicy integration probe.
//! Upstream test signatures and synthetic envelope-account balances are intentional.
use alloy_consensus::{Header, SignableTransaction, Transaction, TxEip1559};
use alloy_primitives::{Address, TxKind, B256, U256};
use alloy_signer::SignerSync;
use alloy_signer_local::PrivateKeySigner;
use clob_rs_core::{
    canonical_bytes, digest_bytes,
    market::{MarketCommand, MarketReceipt, MultiMarket},
    Command, Funding, Outcome,
};
use monad_chain_config::{revision::MockChainRevision, MockChainConfig};
use monad_consensus_types::{
    block::{BlockPolicy, BlockPolicyError, ConsensusFullBlock},
    block_validator::BlockValidator,
    checkpoint::RootInfo,
    metrics::Metrics,
    payload::RoundSignature,
};
use monad_crypto::{
    certificate_signature::CertificateKeyPair, NopKeyPair, NopPubKey, NopSignature,
};
use monad_eth_block_policy::{EthBlockPolicy, EthValidatedBlock};
use monad_eth_block_validator::EthBlockValidator;
use monad_eth_testutil::{generate_block_with_txs, recover_tx, S1};
use monad_eth_types::{EthAccount, EthExecutionProtocol, EthHeader};
use monad_execution_state_read::{ExecutionStateRead, ExecutionStateReadError};
use monad_testutil::signing::MockSignatures;
use monad_types::{BlockId, Epoch, NodeId, Round, SeqNum, Stake, GENESIS_BLOCK_ID};
use serde::Deserialize;
use serde_json::json;
use std::{collections::BTreeMap, str::FromStr};

type Sigs = MockSignatures<NopSignature>;
type Block = EthValidatedBlock<NopSignature, Sigs>;
type Policy = EthBlockPolicy<NopSignature, Sigs, MockChainConfig, MockChainRevision>;

#[derive(Deserialize)]
struct Trace {
    version: u8,
    markets: usize,
    funding: Vec<Funding>,
    #[serde(default)]
    initial: Vec<MarketCommand>,
    batches: Vec<Vec<MarketCommand>>,
}

#[derive(Default)]
struct NativeReader {
    // A full header is keyed by both height and actual consensus branch ID, like the upstream API.
    headers: BTreeMap<(BlockId, SeqNum), EthHeader>,
    reads: Vec<(BlockId, SeqNum, bool)>,
}
impl ExecutionStateRead<NopSignature, Sigs> for NativeReader {
    fn get_account_statuses<'a>(
        &mut self,
        id: &BlockId,
        h: &SeqNum,
        _: bool,
        addresses: impl Iterator<Item = &'a Address>,
    ) -> Result<Vec<Option<EthAccount>>, ExecutionStateReadError> {
        if !self.headers.contains_key(&(*id, *h)) {
            return Err(ExecutionStateReadError::NotAvailableYet);
        }
        // One fixture carrier transaction per height. This is the envelope ledger, separate from CLOB assets.
        Ok(addresses
            .map(|_| {
                Some(EthAccount {
                    nonce: h.0,
                    balance: U256::from(10_u128.pow(28)),
                    ..Default::default()
                })
            })
            .collect())
    }
    fn get_execution_result(
        &mut self,
        id: &BlockId,
        height: &SeqNum,
        finalized: bool,
    ) -> Result<EthHeader, ExecutionStateReadError> {
        self.reads.push((*id, *height, finalized));
        self.headers
            .get(&(*id, *height))
            .cloned()
            .ok_or(ExecutionStateReadError::NotAvailableYet)
    }
    fn raw_read_earliest_finalized_block(&self) -> Option<SeqNum> {
        None
    }
    fn raw_read_latest_finalized_block(&self) -> Option<SeqNum> {
        None
    }
    fn read_valset_at_block(&mut self, _: SeqNum, _: Epoch) -> Vec<(NopPubKey, NopPubKey, Stake)> {
        vec![]
    }
    fn total_db_lookups(&self) -> u64 {
        self.reads.len() as u64
    }
}

fn app_genesis(trace: &Trace) -> MultiMarket {
    let mut state = MultiMarket::new(trace.markets, &trace.funding).unwrap();
    for &c in &trace.initial {
        assert!(
            matches!(c.command, Command::Place(_)),
            "genesis requires placements"
        );
        assert!(
            matches!(state.execute(0, c).receipt.outcome, Outcome::Placed { .. }),
            "rejected genesis placement"
        );
    }
    state.snapshot().verify().unwrap();
    state
}
fn fingerprint<T: serde::Serialize>(value: &T) -> B256 {
    B256::from_str(&digest_bytes(&canonical_bytes(value))).unwrap()
}

fn sha(bytes: &[u8]) -> B256 {
    B256::from_str(&digest_bytes(bytes)).unwrap()
}

fn application_id(
    manifest: B256,
    height: u64,
    parent: B256,
    body: B256,
    delayed: &[EthHeader],
) -> B256 {
    let mut bytes = b"clob-rs/block/1\0".to_vec();
    bytes.extend(manifest);
    bytes.extend(height.to_be_bytes());
    bytes.extend(parent);
    bytes.extend(body);
    if height < 3 {
        assert!(delayed.is_empty());
        bytes.push(0);
    } else {
        let [header] = delayed else {
            panic!("one delayed result required")
        };
        assert_eq!(header.0.number, height - 3);
        assert_eq!(header.0.extra_data.len(), 32);
        bytes.push(1);
        bytes.extend(header.0.number.to_be_bytes());
        bytes.extend_from_slice(&header.0.extra_data);
        bytes.extend(header.0.state_root);
        bytes.extend(header.0.receipts_root);
    }
    sha(&bytes)
}
fn commitment(
    state: &MultiMarket,
    receipts: &Vec<MarketReceipt>,
    h: u64,
    app_id: B256,
) -> EthHeader {
    state.snapshot().verify().unwrap();
    EthHeader(Header {
        number: h,
        state_root: fingerprint(&state.snapshot()),
        receipts_root: fingerprint(receipts),
        extra_data: app_id.to_vec().into(),
        ..Default::default()
    })
}
fn carrier(
    batch: &[MarketCommand],
    height: u64,
) -> alloy_consensus::transaction::Recovered<alloy_consensus::TxEnvelope> {
    let tx = TxEip1559 {
        chain_id: 1337,
        nonce: height - 1,
        gas_limit: 2_000_000,
        max_fee_per_gas: 1_000_000_000_000,
        to: TxKind::Call(Address::repeat_byte(0x42)),
        input: canonical_bytes(batch).into(),
        ..Default::default()
    };
    let signer = PrivateKeySigner::from_bytes(&S1).unwrap();
    let signature = signer.sign_hash_sync(&tx.signature_hash()).unwrap();
    recover_tx(tx.into_signed(signature).into())
}
fn candidate(
    policy: &Policy,
    chain: &[Block],
    batch: &[MarketCommand],
    delayed: Vec<EthHeader>,
) -> Block {
    let h = chain.len() as u64 + 1;
    let refs = chain.iter().collect::<Vec<_>>();
    let (fee, trend, moment) = policy.compute_base_fee(&refs, &MockChainConfig::DEFAULT);
    let b = generate_block_with_txs(
        Round(h),
        SeqNum(h),
        fee,
        &MockChainConfig::DEFAULT,
        vec![carrier(batch, h)],
    );
    let (mut hdr, body) = b.block.split();
    hdr.timestamp_ns = h as u128 * 1_000_000_000;
    hdr.execution_inputs.timestamp = h;
    (hdr.base_fee, hdr.base_fee_trend, hdr.base_fee_moment) = (fee, trend, moment);
    let key = NopKeyPair::from_bytes(&mut [42; 32]).unwrap();
    hdr.author = NodeId::new(key.pubkey());
    hdr.round_signature = RoundSignature::new(Round(h), &key);
    hdr.execution_inputs.mix_hash = hdr.round_signature.get_hash().0;
    if let Some(parent) = chain.last() {
        hdr.qc.info.id = parent.get_id();
        hdr.qc.info.round = parent.get_block_round();
        hdr.qc.info.epoch = parent.get_epoch();
    }
    hdr.delayed_execution_results = delayed;
    <EthBlockValidator<NopSignature, Sigs> as BlockValidator<
        NopSignature,
        Sigs,
        EthExecutionProtocol,
        Policy,
        NativeReader,
        MockChainConfig,
        MockChainRevision,
    >>::validate(
        &EthBlockValidator::default(),
        hdr,
        body,
        Some(&key.pubkey()),
        &MockChainConfig::DEFAULT,
        &mut Metrics::default(),
    )
    .unwrap()
}
fn check(
    policy: &Policy,
    chain: &[Block],
    block: &Block,
    reader: &mut NativeReader,
) -> Result<(), BlockPolicyError> {
    policy.check_coherency(
        block,
        chain.iter().collect(),
        RootInfo {
            round: Round(0),
            seq_num: SeqNum(0),
            epoch: Epoch(1),
            block_id: GENESIS_BLOCK_ID,
            timestamp_ns: 0,
        },
        reader,
        &MockChainConfig::DEFAULT,
    )
}
fn execute(
    state: &mut MultiMarket,
    position: &mut u64,
    block: &Block,
    app_id: B256,
) -> (EthHeader, Vec<MarketReceipt>) {
    // Read body bytes owned by the actual upstream header/body container.
    let transactions = &block.body().execution_body.transactions;
    assert_eq!(transactions.len(), 1);
    let bytes = transactions[0].input();
    let mut cmds: Vec<MarketCommand> = serde_json::from_slice(bytes).unwrap();
    assert_eq!(canonical_bytes(&cmds).as_slice(), bytes.as_ref());
    cmds.sort_by_key(|c| matches!(c.command, Command::Place(_)));
    let mut receipts = vec![];
    for c in cmds {
        receipts.push(state.execute(*position, c));
        *position += 1;
    }
    (
        commitment(state, &receipts, block.get_seq_num().0, app_id),
        receipts,
    )
}

#[test]
fn native_clob_delayed_execution_policy() {
    let trace: Trace = serde_json::from_slice(
        &std::fs::read(std::env::var("CLOB_POLICY_TRACE").unwrap()).unwrap(),
    )
    .unwrap();
    assert_eq!(trace.version, 2);

    let bytes = std::fs::read(std::env::var("CLOB_POLICY_MANIFEST").unwrap()).unwrap();
    let manifest: serde_json::Value = serde_json::from_slice(&bytes).unwrap();
    let payloads: Vec<_> = trace
        .batches
        .iter()
        .map(|b| digest_bytes(&canonical_bytes(b)))
        .collect();
    assert_eq!(
        manifest,
        json!({"version":1,"markets":trace.markets,"funding":trace.funding,"initial":trace.initial,"payload_sha256":payloads})
    );
    assert!((1..=64).contains(&trace.markets) && trace.batches.len() <= 10000);
    let manifest_id = sha(&bytes);
    let mut genesis_input = b"clob-rs/genesis/1\0".to_vec();
    genesis_input.extend(manifest_id);
    let mut parent_app = sha(&genesis_input);
    let mut native = app_genesis(&trace);
    let genesis = commitment(&native, &vec![], 0, parent_app);
    let mut reader = NativeReader::default();
    reader
        .headers
        .insert((GENESIS_BLOCK_ID, SeqNum(0)), genesis.clone());
    let mut policy = Policy::new(SeqNum(0), 3);
    let mut chain: Vec<Block> = vec![];
    let mut pos = 0;
    let mut rows = vec![];
    let mut all = vec![];
    let mut mismatch = 0;
    let mut unavailable = 0;
    for batch in trace
        .batches
        .iter()
        .chain([Vec::new(), Vec::new(), Vec::new()].iter())
    {
        let h = chain.len() as u64 + 1;
        // The proposer uses the pinned production builder-side delayed-result function.
        let delayed = policy
            .get_expected_execution_results(SeqNum(h), chain.iter().collect(), &mut reader)
            .unwrap();
        assert_eq!(delayed.len(), usize::from(h >= 3));
        if let Some(header) = delayed.first() {
            assert_eq!(header.0.number, h - 3);
        }
        assert!(batch.len() <= 4096 && canonical_bytes(batch).len() <= 4 << 20);
        assert!(batch.iter().all(|c| c.market < trace.markets));
        let body_hash = sha(&canonical_bytes(batch));
        let app_id = application_id(manifest_id, h, parent_app, body_hash, &delayed);
        let b = candidate(&policy, &chain, batch, delayed.clone());
        check(&policy, &chain, &b, &mut reader).unwrap();
        if h >= 3 {
            let id = if h == 3 {
                GENESIS_BLOCK_ID
            } else {
                chain[(h - 4) as usize].get_id()
            };
            let key = (id, SeqNum(h - 3));
            assert_eq!(reader.reads.last(), Some(&(id, SeqNum(h - 3), h == 3)));
            let header = reader.headers.remove(&key).unwrap();
            assert!(check(&policy, &chain, &b, &mut reader).is_err());
            unavailable += 1;
            reader.headers.insert(key, header.clone());
            // Independent error controls on state and receipt fields of a well-formed proposal.
            for field in ["state", "receipts", "app_id"] {
                let mut changed = header.clone();
                if field == "state" {
                    changed.0.state_root = B256::repeat_byte(0x45)
                } else if field == "receipts" {
                    changed.0.receipts_root = B256::repeat_byte(0x67)
                } else {
                    changed.0.extra_data = B256::repeat_byte(0x77).to_vec().into()
                }
                let wrong = candidate(&policy, &chain, batch, vec![changed]);
                assert_eq!(
                    check(&policy, &chain, &wrong, &mut reader),
                    Err(BlockPolicyError::ExecutionResultMismatch)
                );
                mismatch += 1;
            }
        }
        let (header, receipts) = execute(&mut native, &mut pos, &b, app_id);
        rows.push(json!({"height":h,"anchor":delayed.first().map(|v|v.0.number), "commands":receipts.len(),
            "body_sha256":body_hash,"block_id":app_id,"parent":parent_app,"upstream_id":B256::from(b.get_id().0.0),"upstream_body_id":B256::from(b.get_body_id().0.0),"state":header.0.state_root,"ordered_block_receipts":header.0.receipts_root}));
        all.extend(receipts);
        reader.headers.insert((b.get_id(), b.get_seq_num()), header);
        chain.push(b);
        parent_app = app_id;
    }

    // A different protocol header can carry the same CLOB body. An unexecuted
    // sibling with the same height and same app ID must not inherit these roots.
    let mut alt = candidate(
        &policy,
        &[],
        trace.batches.first().map(Vec::as_slice).unwrap_or_default(),
        vec![],
    );
    let (mut hdr, body) = alt.block.split();
    hdr.timestamp_ns += 1;
    alt.block = ConsensusFullBlock::new(hdr, body).unwrap();
    assert_ne!(alt.get_id(), chain[0].get_id());
    check(&policy, &[], &alt, &mut reader).unwrap();
    assert!(matches!(
        policy.get_expected_execution_results(SeqNum(4), vec![&alt], &mut reader),
        Err(ExecutionStateReadError::NotAvailableYet)
    ));
    assert_eq!(reader.reads.last(), Some(&(alt.get_id(), SeqNum(1), false)));
    // Exercise the actual notified-commit cache API without constructing a QC.
    <Policy as BlockPolicy<
        NopSignature,
        Sigs,
        EthExecutionProtocol,
        NativeReader,
        MockChainConfig,
        MockChainRevision,
    >>::update_committed_block(&mut policy, &chain[0]);
    let anchor = policy
        .get_expected_execution_results(SeqNum(4), vec![&chain[1], &chain[2]], &mut reader)
        .unwrap();
    assert_eq!(
        anchor,
        vec![reader.headers[&(chain[0].get_id(), SeqNum(1))].clone()]
    );
    assert_eq!(
        reader.reads.last(),
        Some(&(chain[0].get_id(), SeqNum(1), true))
    );
    println!(
        "CLOB_POLICY_OBSERVATION {}",
        json!({"blocks":rows,"manifest_sha256":manifest_id,"genesis_id":sha(&genesis_input),"branch_lookup_control":true,"committed_lookup_control":true,"commands":pos,"state":fingerprint(&native.snapshot()),
        "all_receipts":fingerprint(&all),"unavailable_controls":unavailable,"mismatch_controls":mismatch,
        "genesis_state":genesis.0.state_root,"empty_receipts":genesis.0.receipts_root,"early_headers":2,"delay":3})
    );
}

#[test]
#[should_panic(expected = "genesis requires placements")]
fn genesis_rejects_an_otherwise_successful_cancel() {
    let trace:Trace=serde_json::from_value(json!({"version":2,"markets":1,"batches":[],
        "funding":[{"owner":1,"base":5,"quote":0}],
        "initial":[{"market":0,"command":{"Place":{"id":1,"owner":1,"side":"Sell","price":10,"quantity":2,"tif":"Gtc"}}},
                   {"market":0,"command":{"Cancel":{"id":1,"owner":1}}}]
    })).unwrap();
    app_genesis(&trace);
}
