//! Bounded native CLOB admission at the real MonadState validator and coherency interfaces.
use std::{
    path::Path,
    sync::{Arc, Mutex},
};

use alloy_consensus::{
    constants::EMPTY_WITHDRAWALS, proofs::calculate_transaction_root, SignableTransaction,
    Transaction, TxEip1559, TxEnvelope, EMPTY_OMMER_ROOT_HASH,
};
use alloy_eips::eip2718::Encodable2718;
use alloy_primitives::{Address, TxKind};
use alloy_signer::SignerSync;
use alloy_signer_local::PrivateKeySigner;
use anyhow::{anyhow, ensure, Context, Result};
use monad_bls::BlsPubKey;
use monad_chain_config::{revision::MockChainRevision, MockChainConfig};
use monad_consensus_types::{
    block::{
        BlockPolicy, BlockPolicyError, ConsensusBlockHeader, OptimisticCommit,
        ProposedExecutionInputs,
    },
    block_validator::BlockValidator,
    checkpoint::RootInfo,
    metrics::Metrics,
    payload::ConsensusBlockBody,
};
use monad_eth_block_policy::{EthBlockPolicy, EthValidatedBlock};
use monad_eth_block_validator::EthBlockValidator;
use monad_eth_testutil::S1;
use monad_eth_types::{EthBlockBody, EthHeader, ProposedEthHeader};
use monad_execution_state_read::ExecutionStateReadError;
use monad_executor_glue::{MempoolEvent, MonadEvent, TxPoolCommand};
use monad_types::{SeqNum, Stake, GENESIS_BLOCK_ID};

pub use crate::reader::Reader;
use crate::reader::{from_header, to_header};
use crate::{provider::Provider, Commit, Event, Tx, EPT, SCT, ST};

pub type Chain = MockChainConfig;
pub type Revision = MockChainRevision;
type Block = EthValidatedBlock<ST, SCT>;
type Stock = EthBlockPolicy<ST, SCT, Chain, Revision>;
type StockValidator = EthBlockValidator<ST, SCT>;
const MAX_BODY: usize = 4 << 20;

fn carrier(height: u64, body: &[u8], signer: &PrivateKeySigner) -> Result<TxEnvelope> {
    ensure!(
        body.len() <= MAX_BODY,
        "carrier exceeds application byte limit"
    );
    let tx = TxEip1559 {
        chain_id: 1337,
        nonce: height.checked_sub(1).context("carrier at genesis")?,
        // All authorized bodies are canonical JSON. Using the all-nonzero EIP-7623
        // floor also safely covers any byte sequence checked before decoding.
        gas_limit: (21_000 + 40 * body.len() as u64).max(2_000_000),
        max_fee_per_gas: 1_000_000_000_000,
        to: TxKind::Call(Address::repeat_byte(0x42)),
        input: body.to_vec().into(),
        ..Default::default()
    };
    ensure!(
        tx.gas_limit <= monad_eth_block_policy::validation::TFM_MAX_GAS_LIMIT,
        "carrier exceeds the pinned Monad transaction gas cap"
    );
    let signature = signer.sign_hash_sync(&tx.signature_hash())?;
    Ok(tx.into_signed(signature).into())
}

#[derive(Clone)]
pub struct Policy {
    stock: Arc<Mutex<Stock>>,
    provider: Provider,
}

impl BlockPolicy<ST, SCT, EPT, Reader, Chain, Revision> for Policy {
    type ValidatedBlock = Block;
    fn check_coherency(
        &self,
        block: &Block,
        extending: Vec<&Block>,
        root: RootInfo,
        state: &mut Reader,
        chain: &Chain,
    ) -> Result<(), BlockPolicyError> {
        self.stock
            .lock()
            .expect("native policy lock")
            .check_coherency(block, extending, root, state, chain)?;
        let height = block.get_seq_num().0;
        let parent = block.get_parent_id().0 .0;
        let app = self
            .provider
            .proposal(height, parent)
            .map_err(|_| BlockPolicyError::BlockNotCoherent)?
            .ok_or(BlockPolicyError::ExecutionStateReadError(
                ExecutionStateReadError::NotAvailableYet,
            ))?;
        let txs = &block.body().execution_body.transactions;
        let [tx] = txs.as_slice() else {
            return Err(BlockPolicyError::BlockNotCoherent);
        };
        if app.bytes.as_slice() != tx.input().as_ref() {
            return Err(BlockPolicyError::BlockNotCoherent);
        }
        let proposed = &block.header().delayed_execution_results;
        let expected = app
            .anchor
            .as_ref()
            .map(to_header)
            .into_iter()
            .collect::<Vec<_>>();
        if proposed != &expected {
            return Err(BlockPolicyError::ExecutionResultMismatch);
        }
        let anchor = proposed
            .first()
            .map(from_header)
            .transpose()
            .map_err(|_| BlockPolicyError::ExecutionResultMismatch)?;
        let id = self
            .provider
            .admit(
                height,
                block.get_id().0 .0,
                parent,
                tx.input().as_ref(),
                anchor.as_ref(),
            )
            .map_err(|_| BlockPolicyError::BlockNotCoherent)?;
        if id != app.id {
            return Err(BlockPolicyError::BlockNotCoherent);
        }
        Ok(())
    }
    fn get_expected_execution_results(
        &self,
        h: SeqNum,
        extending: Vec<&Block>,
        state: &mut Reader,
    ) -> Result<Vec<EthHeader>, ExecutionStateReadError> {
        self.stock
            .lock()
            .expect("native policy lock")
            .get_expected_execution_results(h, extending, state)
    }
    fn update_committed_block(&mut self, b: &Block) {
        let mut inner = self.stock.lock().expect("native policy lock");
        <Stock as BlockPolicy<ST, SCT, EPT, Reader, Chain, Revision>>::update_committed_block(
            &mut inner, b,
        )
    }
    fn reset(&mut self, blocks: Vec<&Block>) {
        let mut inner = self.stock.lock().expect("native policy lock");
        <Stock as BlockPolicy<ST, SCT, EPT, Reader, Chain, Revision>>::reset(&mut inner, blocks)
    }
}

pub struct Validator {
    signer: PrivateKeySigner,
}
impl BlockValidator<ST, SCT, EPT, Policy, Reader, Chain, Revision> for Validator {
    type BlockValidationError = anyhow::Error;
    fn validate(
        &self,
        header: ConsensusBlockHeader<ST, SCT, EPT>,
        body: ConsensusBlockBody<EPT>,
        author: Option<&BlsPubKey>,
        config: &Chain,
        metrics: &mut Metrics,
    ) -> Result<Block> {
        let b=<StockValidator as BlockValidator<ST,SCT,EPT,Stock,Reader,Chain,Revision>>::validate(
            &StockValidator::default(),header,body,author,config,metrics).map_err(|e|anyhow!("Ethereum proposal validation: {e:?}"))?;
        let [tx] = b.body().execution_body.transactions.as_slice() else {
            return Err(anyhow!("requires one signed carrier"));
        };
        ensure!(
            b.system_txns.is_empty()
                && b.validated_txns.len() == 1
                && b.validated_txns[0].tx.signer() == self.signer.address(),
            "unexpected application carrier signer or transaction count"
        );
        ensure!(
            *tx == carrier(b.get_seq_num().0, tx.input().as_ref(), &self.signer)?,
            "wrong canonical carrier"
        );
        Ok(b)
    }
}

pub struct App {
    policy: Policy,
    signer: PrivateKeySigner,
    roster: Vec<(monad_secp::PubKey, BlsPubKey, Stake)>,
}
impl App {
    pub fn open(dir: &Path, roster: &[(monad_secp::PubKey, BlsPubKey, Stake)]) -> Result<Self> {
        let signer = PrivateKeySigner::from_bytes(&S1)?;
        let provider = Provider::open(dir, GENESIS_BLOCK_ID.0 .0)?;
        Ok(Self {
            policy: Policy {
                stock: Arc::new(Mutex::new(Stock::new(SeqNum(0), 3))),
                provider,
            },
            signer,
            roster: roster.to_vec(),
        })
    }
    pub fn policy(&self) -> Policy {
        self.policy.clone()
    }
    pub fn reader(&self) -> Reader {
        Reader::new(
            self.policy.provider.clone(),
            self.signer.address(),
            self.roster.clone(),
        )
    }
    pub fn validator(&self) -> Validator {
        Validator {
            signer: self.signer.clone(),
        }
    }
    pub fn chain(&self) -> Chain {
        MockChainConfig::DEFAULT
    }
    pub fn consensus_ready(&self) -> Result<()> {
        self.policy.provider.consensus_ready()
    }

    pub fn vote_dispatch(&self, id: [u8; 32]) -> Result<()> {
        self.policy.provider.vote_dispatch(id)
    }
    pub fn commit(&self, notification: &Commit) -> Result<()> {
        if let OptimisticCommit::Finalized(block) = notification {
            self.policy.provider.finalize(block.get_id().0 .0)?
        }
        Ok(())
    }
    pub fn proposal(&self, request: &Tx) -> Result<Option<Event>> {
        let TxPoolCommand::CreateProposal {
            epoch,
            round,
            seq_num,
            high_qc,
            round_signature,
            last_round_tc,
            fresh_proposal_certificate,
            tx_limit,
            proposal_gas_limit,
            proposal_byte_limit,
            beneficiary,
            timestamp_ns,
            extending_blocks,
            delayed_execution_results,
            ..
        } = request
        else {
            return Ok(None);
        };
        let Some(payload) = self
            .policy
            .provider
            .proposal(seq_num.0, high_qc.get_block_id().0 .0)?
        else {
            return Ok(None);
        };
        let delayed = payload
            .anchor
            .as_ref()
            .map(to_header)
            .into_iter()
            .collect::<Vec<_>>();
        ensure!(
            &delayed == delayed_execution_results,
            "proposal ancestor commitment diverged from actual Monad policy"
        );
        let tx = carrier(seq_num.0, &payload.bytes, &self.signer)?;
        ensure!(
            *tx_limit >= 1
                && tx.gas_limit() <= *proposal_gas_limit
                && tx.encode_2718_len() as u64 <= *proposal_byte_limit,
            "carrier exceeds requested proposal limits"
        );
        let (fee, trend, moment) = self
            .policy
            .stock
            .lock()
            .expect("native policy lock")
            .compute_base_fee(extending_blocks, &self.chain());
        let header = ProposedEthHeader {
            ommers_hash: EMPTY_OMMER_ROOT_HASH.0,
            beneficiary: Address::from(*beneficiary),
            transactions_root: calculate_transaction_root(&[tx.clone()]).0,
            number: seq_num.0,
            gas_limit: *proposal_gas_limit,
            timestamp: (*timestamp_ns / 1_000_000_000).try_into()?,
            mix_hash: round_signature.get_hash().0,
            base_fee_per_gas: fee,
            withdrawals_root: EMPTY_WITHDRAWALS.0,
            requests_hash: Some([0; 32]),
            ..Default::default()
        };
        let body = EthBlockBody {
            transactions: std::iter::once(tx).collect(),
            ..Default::default()
        };
        Ok(Some(MonadEvent::MempoolEvent(MempoolEvent::Proposal {
            epoch: *epoch,
            round: *round,
            seq_num: *seq_num,
            high_qc: high_qc.clone(),
            timestamp_ns: *timestamp_ns,
            round_signature: round_signature.clone(),
            base_fee: fee,
            base_fee_trend: trend,
            base_fee_moment: moment,
            delayed_execution_results: delayed_execution_results.clone(),
            proposed_execution_inputs: ProposedExecutionInputs { header, body },
            last_round_tc: last_round_tc.clone(),
            fresh_proposal_certificate: fresh_proposal_certificate.clone(),
        })))
    }
}

#[cfg(test)]
#[path = "application_tests.rs"]
mod tests;
