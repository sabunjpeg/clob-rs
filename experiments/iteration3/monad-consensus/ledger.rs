use crate::{Commit, EPT, Event, SCT, ST};
use alloy_rlp::{Decodable, Encodable};
use anyhow::{Context, Result, ensure};
use monad_blocksync::messages::message::{
    BlockSyncBodyResponse, BlockSyncHeadersResponse, BlockSyncResponseMessage,
};
use monad_consensus_types::{
    block::{BlockRange, ConsensusBlockHeader, OptimisticCommit},
    payload::{ConsensusBlockBody, ConsensusBlockBodyId},
};
use monad_executor_glue::{BlockSyncEvent, LedgerCommand};
use monad_types::BlockId;
use serde_json::json;
use std::{
    collections::{HashSet, VecDeque},
    fs::{self, File},
    io::Write,
    path::{Path, PathBuf},
};

pub fn decode<T: Decodable>(bytes: &[u8]) -> Result<T> {
    let mut input = bytes;
    let result = T::decode(&mut input)?;
    ensure!(input.is_empty(), "trailing wire bytes");
    Ok(result)
}

pub(crate) fn store(dir: &Path, name: &str, data: &[u8]) -> Result<()> {
    let target = dir.join(name);
    if target.exists() {
        ensure!(
            fs::read(target)? == data,
            "durable content mismatch at {name}"
        );
        return Ok(());
    }
    let temp = dir.join(".writing");
    let mut out = File::create(&temp)?;
    out.write_all(data)?;
    out.sync_all()?;
    fs::rename(temp, target)?;
    File::open(dir)?.sync_all()?;
    Ok(())
}

pub struct Ledger {
    dir: PathBuf,
    tip: u64,
    durable_at_open: u64,
    headers_seen: HashSet<BlockId>,
    bodies_seen: HashSet<ConsensusBlockBodyId>,
}

impl Ledger {
    pub fn open(dir: &Path) -> Result<Self> {
        for name in ["headers", "bodies", "finalized"] {
            fs::create_dir_all(dir.join(name))?;
        }
        let mut durable = 0;
        for entry in fs::read_dir(dir.join("finalized"))? {
            let entry = entry?;
            let name = entry.file_name();
            let name = name.to_string_lossy();
            if name == ".writing" {
                continue;
            }
            durable = durable.max(
                name.strip_suffix(".json")
                    .context("bad finality filename")?
                    .parse()?,
            );
        }
        Ok(Self {
            dir: dir.into(),
            tip: 0,
            durable_at_open: durable,
            headers_seen: HashSet::new(),
            bodies_seen: HashSet::new(),
        })
    }
    pub fn finish_replay(&self) -> Result<()> {
        ensure!(
            self.tip >= self.durable_at_open,
            "WAL did not reproduce durable finality"
        );
        Ok(())
    }
    pub fn commit(&mut self, c: &Commit, event_index: u64) -> Result<()> {
        let (block, finalized) = match c {
            OptimisticCommit::Proposed { block, .. } | OptimisticCommit::Voted(block) => {
                (block, false)
            }
            OptimisticCommit::Finalized(block) => (block, true),
        };
        let id = hex::encode(block.get_id().0.0);
        let body_id = hex::encode(block.get_body_id().0.0);
        store(
            &self.dir.join("headers"),
            &id,
            &alloy_rlp::encode(block.header()),
        )?;
        store(
            &self.dir.join("bodies"),
            &body_id,
            &alloy_rlp::encode(block.body()),
        )?;
        self.headers_seen.insert(block.get_id());
        self.bodies_seen.insert(block.get_body_id());
        if finalized {
            let height = block.get_seq_num().0;
            ensure!(
                height == self.tip + 1,
                "unexpected finalized sequence {} after {}",
                height,
                self.tip
            );
            let finals = self.dir.join("finalized");
            let name = format!("{height}.json");
            if let Ok(raw) = fs::read(finals.join(&name)) {
                let prior: serde_json::Value = serde_json::from_slice(&raw)?;
                ensure!(
                    prior["block_id"] == id
                        && prior["height"] == height
                        && prior["wal_event"] == event_index,
                    "durable finality differs on replay"
                );
            } else {
                let data = json!({"height":height,"block_id":id,"parent_id":hex::encode(block.get_parent_id().0.0),
                    "body_id":body_id,"block_round":block.get_block_round().0,"wal_event":event_index,"mono_ns":crate::mono_ns()});
                store(&finals, &name, &serde_json::to_vec(&data)?)?;
            }
            self.tip = height;
        }
        Ok(())
    }
    pub fn fetch(&self, cmd: LedgerCommand<ST, SCT, EPT>) -> Result<Event> {
        let response = match cmd {
            LedgerCommand::LedgerFetchHeaders(range) => {
                BlockSyncResponseMessage::HeadersResponse(self.headers(range)?)
            }
            LedgerCommand::LedgerFetchPayload(id) => {
                BlockSyncResponseMessage::PayloadResponse(self.body(id)?)
            }
            _ => anyhow::bail!("unexpected ledger command"),
        };
        Ok(Event::BlockSyncEvent(BlockSyncEvent::SelfResponse {
            response,
        }))
    }
    fn headers(&self, range: BlockRange) -> Result<BlockSyncHeadersResponse<ST, SCT, EPT>> {
        let mut current: BlockId = range.last_block_id;
        let mut result = VecDeque::new();
        for _ in 0..range.num_blocks.0 {
            let path = self.dir.join("headers").join(hex::encode(current.0.0));
            if !self.headers_seen.contains(&current) {
                return Ok(BlockSyncHeadersResponse::NotAvailable(range));
            }
            let header: ConsensusBlockHeader<ST, SCT, EPT> = decode(&fs::read(path)?)?;
            ensure!(header.get_id() == current, "corrupt stored header");
            current = header.get_parent_id();
            result.push_front(header);
        }
        Ok(BlockSyncHeadersResponse::Found((range, result.into())))
    }
    fn body(&self, id: ConsensusBlockBodyId) -> Result<BlockSyncBodyResponse<EPT>> {
        let path = self.dir.join("bodies").join(hex::encode(id.0.0));
        if !self.bodies_seen.contains(&id) {
            return Ok(BlockSyncBodyResponse::NotAvailable(id));
        }
        let body: ConsensusBlockBody<EPT> = decode(&fs::read(path)?)?;
        ensure!(body.get_id() == id, "corrupt stored payload");
        Ok(BlockSyncBodyResponse::Found(body))
    }
}
