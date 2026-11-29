// Pinned monad-node and its file executor use these actual Secp/BLS types.
use monad_bls::{BlsKeyPair, BlsSignature};
use monad_consensus_types::{
    block::ConsensusBlockHeader, quorum_certificate::QuorumCertificate, voting::Vote,
};
use monad_crypto::{certificate_signature::CertificateSignature, signing_domain};
use monad_node_config::{
    SignatureCollectionType as Collection, SignatureType as IdentitySignature,
};
use monad_validator::{
    signature_collection::SignatureCollection, validator_mapping::ValidatorMapping,
};

type FileBlock = EthValidatedBlock<IdentitySignature, Collection>;
type FilePolicy = EthBlockPolicy<IdentitySignature, Collection, MockChainConfig, MockChainRevision>;
type FileFull = ConsensusFullBlock<IdentitySignature, Collection, EthExecutionProtocol>;

// Dedicated private synthetic fixtures for offline serialization checks.
fn keys() -> Vec<(monad_secp::KeyPair, BlsKeyPair)> {
    (1..=4u8)
        .map(|n| {
            (
                monad_secp::KeyPair::from_bytes(&mut [n; 32]).unwrap(),
                BlsKeyPair::from_bytes(&mut [n + 4; 32]).unwrap(),
            )
        })
        .collect()
}
type Roster = ValidatorMapping<monad_secp::PubKey, BlsKeyPair>;
fn roster(keys: &[(monad_secp::KeyPair, BlsKeyPair)]) -> Roster {
    Roster::new(
        keys.iter()
            .map(|(id, bls)| (NodeId::new(id.pubkey()), bls.pubkey())),
    )
}

fn fixture_qc(parent: Option<&FileBlock>) -> QuorumCertificate<Collection> {
    let Some(parent) = parent else {
        return QuorumCertificate::genesis_qc();
    };
    let vote = Vote {
        id: parent.get_id(),
        epoch: parent.get_epoch(),
        round: parent.get_block_round(),
    };
    let bytes = alloy_rlp::encode(vote);
    let keys = keys();
    let mapping = roster(&keys);
    let signed: Vec<_> = keys
        .iter()
        .take(3)
        .map(|(id, key)| {
            (
                NodeId::new(id.pubkey()),
                BlsSignature::sign::<signing_domain::Vote>(&bytes, key),
            )
        })
        .collect();
    QuorumCertificate::new(
        vote,
        Collection::new::<signing_domain::Vote>(signed, &mapping, &bytes).unwrap(),
    )
}

struct FileReader(NativeReader);
impl ExecutionStateRead<IdentitySignature, Collection> for FileReader {
    fn get_account_statuses<'a>(
        &mut self,
        id: &BlockId,
        h: &SeqNum,
        finalized: bool,
        addresses: impl Iterator<Item = &'a Address>,
    ) -> Result<Vec<Option<EthAccount>>, ExecutionStateReadError> {
        self.0.get_account_statuses(id, h, finalized, addresses)
    }
    fn get_execution_result(
        &mut self,
        id: &BlockId,
        h: &SeqNum,
        finalized: bool,
    ) -> Result<EthHeader, ExecutionStateReadError> {
        self.0.get_execution_result(id, h, finalized)
    }
    fn raw_read_earliest_finalized_block(&self) -> Option<SeqNum> {
        None
    }
    fn raw_read_latest_finalized_block(&self) -> Option<SeqNum> {
        None
    }
    fn read_valset_at_block(
        &mut self,
        _: SeqNum,
        _: Epoch,
    ) -> Vec<(monad_secp::PubKey, monad_bls::BlsPubKey, Stake)> {
        keys()
            .into_iter()
            .map(|(identity, key)| (identity.pubkey(), key.pubkey(), Stake::from(1_u64)))
            .collect()
    }
    fn total_db_lookups(&self) -> u64 {
        self.0.reads.len() as u64
    }
}

fn verify_file_block(full: FileFull) -> FileBlock {
    let (hdr, body) = full.split();
    let keys = keys();
    let mapping = roster(&keys);
    let expected_author = &keys[(hdr.block_round.0 as usize - 1) % keys.len()];
    assert_eq!(hdr.author, NodeId::new(expected_author.0.pubkey()));
    if hdr.seq_num.0 == 1 {
        assert_eq!(hdr.qc, QuorumCertificate::genesis_qc());
    } else {
        let msg = alloy_rlp::encode(hdr.qc.info);
        let signers = hdr
            .qc
            .signatures
            .verify::<signing_domain::Vote>(&mapping, &msg)
            .unwrap();
        assert_eq!(signers.len(), 3);
    }
    <EthBlockValidator<IdentitySignature, Collection> as BlockValidator<
        IdentitySignature,
        Collection,
        EthExecutionProtocol,
        FilePolicy,
        FileReader,
        MockChainConfig,
        MockChainRevision,
    >>::validate(
        &EthBlockValidator::default(),
        hdr,
        body,
        Some(&expected_author.1.pubkey()),
        &MockChainConfig::DEFAULT,
        &mut Metrics::default(),
    )
    .unwrap()
}

fn file_candidate(
    policy: &FilePolicy,
    chain: &[FileBlock],
    batch: &[MarketCommand],
    delayed: Vec<EthHeader>,
) -> FileBlock {
    let h = chain.len() as u64 + 1;
    let (fee, trend, moment) =
        policy.compute_base_fee(&chain.iter().collect::<Vec<_>>(), &MockChainConfig::DEFAULT);
    let fixture = generate_block_with_txs(
        Round(h),
        SeqNum(h),
        fee,
        &MockChainConfig::DEFAULT,
        vec![carrier(batch, h)],
    );
    let (old, body) = fixture.block.split();
    let keys = keys();
    let author = &keys[(h as usize - 1) % keys.len()];
    let signature = RoundSignature::new(Round(h), &author.1);
    let mut inputs = old.execution_inputs;
    inputs.timestamp = h;
    inputs.mix_hash = signature.get_hash().0;
    let hdr = ConsensusBlockHeader::new(
        NodeId::new(author.0.pubkey()),
        Epoch(1),
        Round(h),
        delayed,
        inputs,
        body.get_id(),
        fixture_qc(chain.last()),
        SeqNum(h),
        h as u128 * 1_000_000_000,
        signature,
        fee,
        trend,
        moment,
    );
    verify_file_block(FileFull::new(hdr, body).unwrap())
}
fn file_check<R: ExecutionStateRead<IdentitySignature, Collection>>(
    policy: &FilePolicy,
    chain: &[FileBlock],
    block: &FileBlock,
    reader: &mut R,
) {
    if let Some(parent) = chain.last() {
        assert_eq!(block.get_qc().info.id, parent.get_id());
        assert_eq!(block.get_qc().info.round, parent.get_block_round());
        assert_eq!(block.get_qc().info.epoch, parent.get_epoch());
    }
    policy
        .check_coherency(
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
        .unwrap();
}
fn file_execute(
    state: &mut MultiMarket,
    pos: &mut u64,
    block: &FileBlock,
    app: B256,
    markets: usize,
) -> EthHeader {
    let transactions = &block.body().execution_body.transactions;
    assert_eq!(transactions.len(), 1);
    let bytes = transactions[0].input();
    assert!(bytes.len() <= 4 << 20);
    let mut cmds: Vec<MarketCommand> = serde_json::from_slice(bytes).unwrap();
    assert!(cmds.len() <= 4096 && cmds.iter().all(|c| c.market < markets));
    assert_eq!(canonical_bytes(&cmds).as_slice(), bytes.as_ref());
    cmds.sort_by_key(|c| matches!(c.command, Command::Place(_)));
    let receipts = cmds
        .into_iter()
        .map(|cmd| {
            let r = state.execute(*pos, cmd);
            *pos += 1;
            r
        })
        .collect();
    commitment(state, &receipts, block.get_seq_num().0, app)
}
