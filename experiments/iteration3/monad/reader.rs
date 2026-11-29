//! Upstream execution reader backed by this validator's own native results.
use crate::provider::{Commitment, Provider};
use alloy_consensus::Header;
use alloy_primitives::{Address, B256, U256};
use anyhow::{ensure, Result};
use monad_eth_types::{EthAccount, EthHeader};
use monad_execution_state_read::{ExecutionStateRead, ExecutionStateReadError};
use monad_node_config::{SignatureCollectionType, SignatureType};
use monad_types::{BlockId, Epoch, SeqNum, Stake};

pub fn to_header(value: &Commitment) -> EthHeader {
    EthHeader(Header {
        number: value.height,
        state_root: B256::from(value.state_root),
        receipts_root: B256::from(value.receipts_root),
        extra_data: value.block_id.to_vec().into(),
        ..Header::default()
    })
}
pub fn from_header(header: &EthHeader) -> Result<Commitment> {
    ensure!(
        header.0.extra_data.len() == 32,
        "invalid delayed normalized block ID"
    );
    let c = Commitment {
        height: header.0.number,
        block_id: header.0.extra_data.as_ref().try_into()?,
        state_root: header.0.state_root.0,
        receipts_root: header.0.receipts_root.0,
        fills: 0,
    };
    ensure!(
        to_header(&c) == *header,
        "unexpected fields in native execution header"
    );
    Ok(c)
}
pub type Roster = Vec<(monad_secp::PubKey, monad_bls::BlsPubKey, Stake)>;
#[derive(Clone)]
pub struct Reader {
    provider: Provider,
    carrier: Address,
    roster: Roster,
    lookups: u64,
}
impl Reader {
    pub fn new(provider: Provider, carrier: Address, roster: Roster) -> Self {
        assert_eq!(
            roster.len(),
            4,
            "expected the configured four-node genesis roster"
        );
        Self {
            provider,
            carrier,
            roster,
            lookups: 0,
        }
    }
}
impl ExecutionStateRead<SignatureType, SignatureCollectionType> for Reader {
    fn get_account_statuses<'a>(
        &mut self,
        id: &BlockId,
        height: &SeqNum,
        finalized: bool,
        addresses: impl Iterator<Item = &'a Address>,
    ) -> Result<Vec<Option<EthAccount>>, ExecutionStateReadError> {
        self.lookups += 1;
        if !self.provider.has_block(id.0 .0, height.0, finalized) {
            return Err(ExecutionStateReadError::NotAvailableYet);
        }
        // One fixed signed EIP-1559 carrier is admitted at each sequence number.
        // This synthetic account belongs only to the envelope, independent of exchange collateral.
        Ok(addresses
            .map(|address| {
                (*address == self.carrier).then(|| EthAccount {
                    nonce: height.0,
                    balance: U256::from(10u128.pow(28)),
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
        self.lookups += 1;
        self.provider
            .result(id.0 .0, height.0, finalized)
            .as_ref()
            .map(to_header)
            .ok_or(ExecutionStateReadError::NotAvailableYet)
    }
    fn raw_read_earliest_finalized_block(&self) -> Option<SeqNum> {
        Some(SeqNum(0))
    }
    fn raw_read_latest_finalized_block(&self) -> Option<SeqNum> {
        Some(SeqNum(self.provider.executed_finalized_height()))
    }
    fn read_valset_at_block(&mut self, height: SeqNum, epoch: Epoch) -> Roster {
        assert!(
            height.0 <= self.provider.finalized_height() && epoch == Epoch(1),
            "unconfigured validator epoch"
        );
        self.roster.clone()
    }
    fn total_db_lookups(&self) -> u64 {
        self.lookups
    }
}
