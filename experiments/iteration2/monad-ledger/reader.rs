// Composable native-result overlay for the same state-read trait used by monad-node.
struct ResultReader<B> {
    backend: B,
    genesis: EthHeader,
    ledger: PathBuf,
    cache: PathBuf,
    disk_reads: usize,
}

fn io_unavailable(e: std::io::Error) -> ExecutionStateReadError {
    if e.kind() == std::io::ErrorKind::NotFound {
        ExecutionStateReadError::NotAvailableYet
    } else {
        ExecutionStateReadError::NeverAvailable
    }
}

impl<B: ExecutionStateRead<IdentitySignature, Collection>> ResultReader<B> {
    fn check_finalized(
        &self,
        requested: &BlockId,
        h: SeqNum,
    ) -> Result<(), ExecutionStateReadError> {
        let target =
            fs::read_link(self.ledger.join("headers/finalized_head")).map_err(io_unavailable)?;
        let text = target
            .file_name()
            .and_then(|v| v.to_str())
            .ok_or(ExecutionStateReadError::NeverAvailable)?;
        let mut id =
            as_block_id(B256::from_str(text).map_err(|_| ExecutionStateReadError::NeverAvailable)?);
        let files = Files::new(self.ledger.clone());
        let mut child_height = None;
        loop {
            let hdr = files.read_bft_header(&id).map_err(io_unavailable)?;
            if hdr.get_id() != id
                || child_height.is_some_and(|child| Some(child) != hdr.seq_num.0.checked_add(1))
            {
                return Err(ExecutionStateReadError::NeverAvailable);
            }
            if hdr.seq_num < h {
                return Err(ExecutionStateReadError::NotAvailableYet);
            }
            if hdr.seq_num == h {
                return if id == *requested {
                    Ok(())
                } else {
                    Err(ExecutionStateReadError::NeverAvailable)
                };
            }
            child_height = Some(hdr.seq_num.0);
            id = hdr.get_parent_id();
        }
    }
}

impl<B: ExecutionStateRead<IdentitySignature, Collection>>
    ExecutionStateRead<IdentitySignature, Collection> for ResultReader<B>
{
    fn get_account_statuses<'a>(
        &mut self,
        id: &BlockId,
        h: &SeqNum,
        finalized: bool,
        addresses: impl Iterator<Item = &'a Address>,
    ) -> Result<Vec<Option<EthAccount>>, ExecutionStateReadError> {
        self.backend
            .get_account_statuses(id, h, finalized, addresses)
    }
    fn get_execution_result(
        &mut self,
        id: &BlockId,
        h: &SeqNum,
        finalized: bool,
    ) -> Result<EthHeader, ExecutionStateReadError> {
        if *h == SeqNum(0) {
            return if *id == GENESIS_BLOCK_ID {
                Ok(self.genesis.clone())
            } else {
                Err(ExecutionStateReadError::NeverAvailable)
            };
        }
        if finalized {
            self.check_finalized(id, *h)?;
        }
        let bytes = fs::read(record_path(&self.cache, *id)).map_err(io_unavailable)?;
        let entry: ResultFile =
            serde_json::from_slice(&bytes).map_err(|_| ExecutionStateReadError::NeverAvailable)?;
        if entry.height != h.0
            || entry.upstream_id != id_bytes(*id)
            || entry.result.0.number != h.0
            || entry.result.0.extra_data.as_ref() != entry.application_id.as_slice()
        {
            return Err(ExecutionStateReadError::NeverAvailable);
        }
        self.disk_reads += 1;
        Ok(entry.result)
    }
    fn raw_read_earliest_finalized_block(&self) -> Option<SeqNum> {
        self.backend.raw_read_earliest_finalized_block()
    }
    fn raw_read_latest_finalized_block(&self) -> Option<SeqNum> {
        self.backend.raw_read_latest_finalized_block()
    }
    fn read_valset_at_block(
        &mut self,
        h: SeqNum,
        e: Epoch,
    ) -> Vec<(monad_secp::PubKey, monad_bls::BlsPubKey, Stake)> {
        self.backend.read_valset_at_block(h, e)
    }
    fn total_db_lookups(&self) -> u64 {
        self.backend.total_db_lookups() + self.disk_reads as u64
    }
}
