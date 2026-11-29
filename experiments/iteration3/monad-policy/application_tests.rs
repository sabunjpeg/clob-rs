//! Normal-entry-point checks for the signed carrier, local body and delayed commitment.
use super::*;
use monad_bls::BlsKeyPair;
use monad_consensus_types::voting::Vote;
use monad_consensus_types::{
    block::ConsensusFullBlock,
    payload::{ConsensusBlockBody, ConsensusBlockBodyInner, RoundSignature},
    quorum_certificate::QuorumCertificate,
};
use monad_crypto::{
    certificate_signature::{CertificateKeyPair, CertificateSignature},
    signing_domain,
};
use monad_types::{Epoch, NodeId, Round};
use monad_validator::{
    signature_collection::SignatureCollection, validator_mapping::ValidatorMapping,
};
use sha2::{Digest, Sha256};
use std::{
    fs,
    path::PathBuf,
    time::{SystemTime, UNIX_EPOCH},
};

struct FixtureDir(PathBuf);
impl Drop for FixtureDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn stock_validation_binds_the_signed_heavy_body_before_coherency() {
    // An admitted batch where the old carrier's 2M gas limit is below the Prague floor.
    let placement=br#"{"market":0,"command":{"Place":{"id":1,"owner":0,"side":"Buy","price":1,"quantity":1,"tif":"Gtc"}}}"#;
    let mut batch = vec![b'['];
    for n in 0..1024 {
        if n != 0 {
            batch.push(b',')
        }
        batch.extend_from_slice(placement);
    }
    batch.push(b']');
    let when = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let dir =
        FixtureDir(std::env::temp_dir().join(format!("clob-policy-{}-{when}", std::process::id())));
    fs::create_dir(&dir.0).unwrap();
    fs::create_dir(dir.0.join("inbox")).unwrap();
    let digest = hex::encode(Sha256::digest(&batch));
    let config = serde_json::json!({"version":1,"markets":1,"initial":[],"funding":[{"owner":0,"base":10,"quote":10}],
        "payload_sha256":[digest]});
    fs::write(
        dir.0.join("manifest.json"),
        serde_json::to_vec(&config).unwrap(),
    )
    .unwrap();
    let keys: Vec<_> = (1..=4u8)
        .map(|i| {
            (
                monad_secp::KeyPair::from_bytes(&mut [i; 32]).unwrap(),
                BlsKeyPair::from_bytes(&mut [i + 4; 32]).unwrap(),
            )
        })
        .collect();
    let roster: Vec<_> = keys
        .iter()
        .map(|(id, bls)| (id.pubkey(), bls.pubkey(), Stake::from(1_u64)))
        .collect();
    let app = App::open(&dir.0, &roster).unwrap();
    let author = NodeId::new(keys[0].0.pubkey());
    let sig = RoundSignature::new(Round(1), &keys[0].1);
    let create = Tx::CreateProposal {
        node_id: author,
        epoch: Epoch(1),
        round: Round(1),
        seq_num: SeqNum(1),
        high_qc: QuorumCertificate::genesis_qc(),
        round_signature: sig.clone(),
        last_round_tc: None,
        fresh_proposal_certificate: None,
        tx_limit: 3750,
        proposal_gas_limit: 150_000_000,
        proposal_byte_limit: 1_500_000,
        beneficiary: [0; 20],
        timestamp_ns: 1_000_000_000,
        extending_blocks: vec![],
        delayed_execution_results: vec![],
    };
    assert!(app.proposal(&create).unwrap().is_none());
    fs::write(dir.0.join("inbox/1.json"), b"[]").unwrap();
    assert!(app.proposal(&create).unwrap().is_none());
    fs::write(dir.0.join("inbox/1.json"), &batch).unwrap();
    let Some(MonadEvent::MempoolEvent(MempoolEvent::Proposal {
        proposed_execution_inputs,
        base_fee,
        base_fee_trend,
        base_fee_moment,
        ..
    })) = app.proposal(&create).unwrap()
    else {
        panic!("missing proposal")
    };
    let [generated] = proposed_execution_inputs.body.transactions.as_slice() else {
        panic!("expected one carrier")
    };
    assert_eq!(generated.input().as_ref(), batch.as_slice());
    assert_eq!(generated.gas_limit(), 21_000 + 40 * batch.len() as u64);
    assert!(generated.gas_limit() > 2_000_000);
    // Independently signed by eth-account 0.13.7 with the pinned public S1 fixture.
    assert_eq!(batch.len(), 102401);
    assert_eq!(
        hex::encode(generated.tx_hash()),
        "428406b80e1723def139af30d0b50e5240809c4af3d5e9e3a37803b8cf0b1c57"
    );
    let assemble = |tx: TxEnvelope, delayed: Vec<EthHeader>| {
        let body = ConsensusBlockBody::new(ConsensusBlockBodyInner {
            execution_body: EthBlockBody {
                transactions: std::iter::once(tx.clone()).collect(),
                ..Default::default()
            },
        });
        let mut inputs = proposed_execution_inputs.header.clone();
        inputs.transactions_root = calculate_transaction_root(&[tx]).0;
        let hdr = ConsensusBlockHeader::new(
            author,
            Epoch(1),
            Round(1),
            delayed,
            inputs,
            body.get_id(),
            QuorumCertificate::genesis_qc(),
            SeqNum(1),
            1_000_000_000,
            sig.clone(),
            base_fee,
            base_fee_trend,
            base_fee_moment,
        );
        let full = ConsensusFullBlock::new(hdr, body).unwrap();
        let (hdr, body) = full.split();
        app.validator().validate(
            hdr,
            body,
            Some(&keys[0].1.pubkey()),
            &app.chain(),
            &mut Metrics::default(),
        )
    };
    let check = |block: &Block| {
        let root = RootInfo {
            round: Round(0),
            seq_num: SeqNum(0),
            epoch: Epoch(1),
            block_id: GENESIS_BLOCK_ID,
            timestamp_ns: 0,
        };
        app.policy()
            .check_coherency(block, vec![], root, &mut app.reader(), &app.chain())
    };
    let other_signer =
        PrivateKeySigner::from_bytes(&alloy_primitives::B256::repeat_byte(77)).unwrap();
    assert!(assemble(carrier(1, &batch, &other_signer).unwrap(), vec![]).is_err());
    let other_body = assemble(carrier(1, b"[]", &app.signer).unwrap(), vec![]).unwrap();
    assert_eq!(check(&other_body), Err(BlockPolicyError::BlockNotCoherent));
    let other_anchor = assemble(
        generated.clone(),
        vec![EthHeader(alloy_consensus::Header::default())],
    )
    .unwrap();
    assert_eq!(
        check(&other_anchor),
        Err(BlockPolicyError::ExecutionResultMismatch)
    );
    let block = assemble(generated.clone(), vec![]).unwrap();
    check(&block).unwrap();
    check(&block).unwrap();
    app.vote_dispatch(block.get_id().0 .0).unwrap();
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(5);
    while app
        .policy
        .provider
        .result(block.get_id().0 .0, 1, false)
        .is_none()
    {
        assert!(
            std::time::Instant::now() < deadline,
            "native result never became available"
        );
        std::thread::sleep(std::time::Duration::from_millis(1));
    }
    // Reach H4 through real stateless validation and policy callbacks. The
    // first non-genesis H-3 result must bind its individual economic roots.
    let mapping = ValidatorMapping::<monad_secp::PubKey, BlsKeyPair>::new(
        keys.iter()
            .map(|(id, key)| (NodeId::new(id.pubkey()), key.pubkey())),
    );
    let mut lineage = vec![block];
    let mut reader = app.reader();
    for height in 2..=4 {
        let parent = lineage.last().unwrap();
        let vote = Vote {
            id: parent.get_id(),
            round: parent.get_block_round(),
            epoch: parent.get_epoch(),
        };
        let message = alloy_rlp::encode(vote);
        let votes: Vec<_> = keys
            .iter()
            .take(3)
            .map(|(id, sk)| {
                (
                    NodeId::new(id.pubkey()),
                    monad_bls::BlsSignature::sign::<signing_domain::Vote>(&message, sk),
                )
            })
            .collect();
        let aggregator = SCT::new::<signing_domain::Vote>(votes, &mapping, &message).unwrap();
        let qc = QuorumCertificate::new(vote, aggregator);
        let delayed = app
            .policy()
            .get_expected_execution_results(SeqNum(height), lineage.iter().collect(), &mut reader)
            .unwrap();
        let round_signature = RoundSignature::new(Round(height), &keys[0].1);
        let request = Tx::CreateProposal {
            node_id: author,
            epoch: Epoch(1),
            round: Round(height),
            seq_num: SeqNum(height),
            high_qc: qc.clone(),
            round_signature: round_signature.clone(),
            last_round_tc: None,
            fresh_proposal_certificate: None,
            tx_limit: 3750,
            proposal_gas_limit: 150_000_000,
            proposal_byte_limit: 1_500_000,
            beneficiary: [0; 20],
            timestamp_ns: 1_000_000_000 * height as u128,
            extending_blocks: lineage.clone(),
            delayed_execution_results: delayed.clone(),
        };
        let Some(MonadEvent::MempoolEvent(MempoolEvent::Proposal {
            proposed_execution_inputs,
            base_fee,
            base_fee_trend,
            base_fee_moment,
            ..
        })) = app.proposal(&request).unwrap()
        else {
            panic!("missing drain")
        };
        let expected_tx = [
            "965b5e826ad931d2b9296b634d44efa7ef595e7a307ce274c973fd96bd9b1f53",
            "8206f67dfa3e833e078347e1262146e45e9baa5e69ddfe1f1a2d686fd221c351",
            "0dfc93bd3e9a17d3ff5ffc96451a5233563f753f0eeb4f9c5259c4cb2039881e",
        ];
        assert_eq!(
            hex::encode(proposed_execution_inputs.body.transactions[0].tx_hash()),
            expected_tx[(height - 2) as usize]
        );
        let body = ConsensusBlockBody::new(ConsensusBlockBodyInner {
            execution_body: proposed_execution_inputs.body,
        });
        let hdr = ConsensusBlockHeader::new(
            author,
            Epoch(1),
            Round(height),
            delayed,
            proposed_execution_inputs.header,
            body.get_id(),
            qc,
            SeqNum(height),
            1_000_000_000 * height as u128,
            round_signature,
            base_fee,
            base_fee_trend,
            base_fee_moment,
        );
        let root = || RootInfo {
            round: Round(0),
            seq_num: SeqNum(0),
            epoch: Epoch(1),
            block_id: GENESIS_BLOCK_ID,
            timestamp_ns: 0,
        };
        let validate = |header| {
            app.validator()
                .validate(
                    header,
                    body.clone(),
                    Some(&keys[0].1.pubkey()),
                    &app.chain(),
                    &mut Metrics::default(),
                )
                .unwrap()
        };
        if height == 4 {
            for field in 0..3 {
                let mut altered = hdr.clone();
                let actual = &mut altered.delayed_execution_results[0].0;
                match field {
                    0 => actual.state_root = alloy_primitives::B256::repeat_byte(23),
                    1 => actual.receipts_root = alloy_primitives::B256::repeat_byte(38),
                    _ => {
                        actual.extra_data = alloy_primitives::B256::repeat_byte(71).to_vec().into()
                    }
                }
                let candidate = validate(altered);
                let status = app.policy().check_coherency(
                    &candidate,
                    lineage.iter().collect(),
                    root(),
                    &mut reader,
                    &app.chain(),
                );
                assert_eq!(status, Err(BlockPolicyError::ExecutionResultMismatch));
                assert!(app.vote_dispatch(candidate.get_id().0 .0).is_err());
                assert!(!app
                    .policy
                    .provider
                    .has_block(candidate.get_id().0 .0, height, false));
            }
        }
        let valid = validate(hdr);
        app.policy()
            .check_coherency(
                &valid,
                lineage.iter().collect(),
                root(),
                &mut reader,
                &app.chain(),
            )
            .unwrap();
        lineage.push(valid);
    }
}
