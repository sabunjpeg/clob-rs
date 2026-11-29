//! Crash-recoverable, single-writer journal for the fixed-roster consensus fixture.
//! The caller supplies public, typed RLP event bytes and actual signed outbound bytes.
use anyhow::{anyhow, bail, ensure, Context, Result};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    fs::{File, OpenOptions},
    io::{ErrorKind, Read, Seek, SeekFrom, Write},
    os::{fd::AsRawFd, unix::fs::OpenOptionsExt},
    path::Path,
};

const HEADER: &[u8; 8] = b"CLOBWAL1";
const FRAME: &[u8; 4] = b"FRM1";
const PREFIX: usize = 49;
const DIGEST: usize = 32;
const MAX_BODY: usize = 64 << 20;
const EVENT: u8 = 1;
const FENCE: u8 = 2;
type Hash = [u8; DIGEST];

fn digest(bytes: &[u8]) -> Hash {
    Sha256::digest(bytes).into()
}

fn record_digest(prefix: &[u8], body: &[u8]) -> Hash {
    let mut h = Sha256::new();
    h.update(prefix);
    h.update(body);
    h.finalize().into()
}

fn kind_id(kind: &str) -> Result<u8> {
    match kind {
        "Proposal" => Ok(1),
        "Vote" => Ok(2),
        "Timeout" => Ok(3),
        "NoEndorsement" => Ok(4),
        _ => bail!("unknown consensus fence kind {kind}"),
    }
}

pub struct Wal {
    file: File,
    frame_no: u64,
    events: u64,
    previous: Hash,
    fenced: BTreeMap<(u8, u64), Hash>,
    poisoned: bool,
}

impl Wal {
    /// The binding commits to the node identity, roster, genesis and workload.
    /// Public records have no secret signing material. Dropping the file releases
    /// the advisory lock, including when a validator is killed.
    pub fn open(node_dir: &Path, binding: &[u8; 32]) -> Result<(Self, Vec<Vec<u8>>)> {
        let path = node_dir.join("wal.bin");
        let mut options = OpenOptions::new();
        options.read(true).write(true).custom_flags(libc::O_NOFOLLOW);
        let mut file = match options.create_new(true).mode(0o600).open(&path) {
            Ok(file) => file,
            Err(e) if e.kind() == ErrorKind::AlreadyExists => {
                options.create_new(false).open(&path)?
            }
            Err(e) => return Err(e.into()),
        };
        // SAFETY: file owns a valid descriptor throughout this call.
        if unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } != 0 {
            return Err(std::io::Error::last_os_error()).context("acquiring exclusive WAL lock");
        }
        ensure!(file.metadata()?.is_file(), "WAL must be a regular file");

        let mut header = Vec::from(HEADER.as_slice());
        header.extend_from_slice(binding);
        let file_len = file.metadata()?.len();
        if file_len < header.len() as u64 {
            let mut partial = vec![0; file_len as usize];
            file.read_exact(&mut partial)?;
            ensure!(header.starts_with(&partial), "bad partial WAL header");
            file.write_all(&header[partial.len()..])?;
        } else {
            let mut actual = [0; 40];
            file.read_exact(&mut actual)?;
            ensure!(actual.as_slice() == header, "WAL version or node binding differs");
        }
        // In particular, handle a crash after creating the file but before
        // syncing its name. No signing may occur until both calls succeed.
        file.sync_all()?;
        File::open(node_dir)?.sync_all()?;
        let mut wal = Self {
            file,
            frame_no: 0,
            events: 0,
            previous: digest(&header),
            fenced: BTreeMap::new(),
            poisoned: false,
        };
        let mut events = Vec::new();
        let end = wal.file.metadata()?.len();
        loop {
            let start = wal.file.stream_position()?;
            if start == end {
                break;
            }
            let remaining = end - start;
            let mut prefix = [0; PREFIX];
            let available = remaining.min(PREFIX as u64) as usize;
            wal.file.read_exact(&mut prefix[..available])?;
            ensure!(
                prefix[..available.min(4)] == FRAME[..available.min(4)],
                "invalid WAL frame marker"
            );
            if available < PREFIX {
                wal.truncate_tail(start)?;
                break;
            }
            let seq = u64::from_be_bytes(prefix[4..12].try_into()?);
            let tag = prefix[12];
            let size = u32::from_be_bytes(prefix[13..17].try_into()?) as usize;
            ensure!(seq == wal.frame_no.checked_add(1).context("WAL sequence exhausted")?
                && prefix[17..] == wal.previous, "WAL sequence or digest chain mismatch");
            ensure!(matches!(tag, EVENT | FENCE) && (1..=MAX_BODY).contains(&size)
                && (tag != FENCE || size == 41), "invalid WAL record type or length");
            let head_hash = digest(&prefix);
            let hash_available = (remaining - PREFIX as u64).min(DIGEST as u64) as usize;
            let mut actual = [0; DIGEST];
            wal.file.read_exact(&mut actual[..hash_available])?;
            ensure!(actual[..hash_available] == head_hash[..hash_available], "WAL prefix checksum");
            let complete_size = PREFIX + 2 * DIGEST + size;
            if remaining < complete_size as u64 {
                wal.truncate_tail(start)?;
                break;
            }
            let mut body = vec![0; size];
            wal.file.read_exact(&mut body)?;
            wal.file.read_exact(&mut actual)?;
            ensure!(actual == record_digest(&prefix, &body), "WAL record checksum");
            if tag == EVENT {
                events.push(body);
                wal.events += 1;
            } else {
                let kind = body[0];
                ensure!((1..=4).contains(&kind), "unknown WAL fence type");
                let round = u64::from_be_bytes(body[1..9].try_into()?);
                let payload_hash: Hash = body[9..].try_into()?;
                ensure!(wal.fenced.insert((kind, round), payload_hash).is_none(), "duplicate WAL fence");
            }
            wal.frame_no = seq;
            wal.previous = actual;
        }
        Ok((wal, events))
    }

    fn truncate_tail(&mut self, start: u64) -> Result<()> {
        self.file.set_len(start)?;
        self.file.sync_all()?;
        self.file.seek(SeekFrom::Start(start))?;
        Ok(())
    }

    fn append(&mut self, tag: u8, body: &[u8]) -> Result<()> {
        ensure!(!self.poisoned, "WAL write failed earlier; reopen before use");
        ensure!(!body.is_empty() && body.len() <= MAX_BODY, "invalid WAL payload size");
        let seq = self.frame_no.checked_add(1).context("WAL sequence exhausted")?;
        let mut prefix = Vec::with_capacity(PREFIX);
        prefix.extend_from_slice(FRAME);
        prefix.extend_from_slice(&seq.to_be_bytes());
        prefix.push(tag);
        prefix.extend_from_slice(&(body.len() as u32).to_be_bytes());
        prefix.extend_from_slice(&self.previous);
        let record = record_digest(&prefix, body);
        // A partial write or a failed sync leaves durability uncertain. Prevent
        // all further signing in this process until recovery rereads the journal.
        self.poisoned = true;
        self.file.write_all(&prefix)?;
        self.file.write_all(&digest(&prefix))?;
        self.file.write_all(body)?;
        self.file.write_all(&record)?;
        self.file.sync_data()?;
        self.frame_no = seq;
        self.previous = record;
        self.poisoned = false;
        Ok(())
    }

    /// Persist an event before state.update, returning its one-based event index.
    pub fn append_event(&mut self, bytes: &[u8]) -> Result<u64> {
        self.append(EVENT, bytes)?;
        self.events += 1;
        Ok(self.events)
    }

    /// Fence signed outbound bytes before handing them to the transport.
    pub fn fence(&mut self, kind: &str, round: u64, payload: &[u8]) -> Result<()> {
        ensure!(!self.poisoned, "WAL write failed earlier; reopen before use");
        ensure!(!payload.is_empty(), "empty signed outbound payload");
        let tag = kind_id(kind)?;
        let id = digest(payload);
        if let Some(old) = self.fenced.get(&(tag, round)) {
            return if old == &id {
                Ok(())
            } else {
                Err(anyhow!("conflicting {kind} fence at round {round}"))
            };
        }
        let mut body = Vec::with_capacity(41);
        body.push(tag);
        body.extend_from_slice(&round.to_be_bytes());
        body.extend_from_slice(&id);
        self.append(FENCE, &body)?;
        self.fenced.insert((tag, round), id);
        Ok(())
    }
}
