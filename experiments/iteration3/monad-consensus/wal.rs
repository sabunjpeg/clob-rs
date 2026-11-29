//! Crash-recoverable, single-writer journal for the fixed-roster consensus fixture.
//! The caller supplies public, typed RLP event bytes and actual signed outbound bytes.
use anyhow::{Context, Result, anyhow, bail, ensure};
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

const KINDS: [&str; 4] = ["Proposal", "Vote", "Timeout", "NoEndorsement"];
type SavedFence = (&'static str, u64, Hash);

fn kind_id(kind: &str) -> Result<u8> {
    let position = KINDS
        .iter()
        .position(|name| *name == kind)
        .with_context(|| format!("unknown consensus fence kind {kind}"))?;
    Ok(position as u8 + 1)
}

pub struct Wal {
    file: File,
    frame_no: u64,
    events: u64,
    previous: Hash,
    fenced: BTreeMap<(u8, u64), Hash>,
    fences_by_event: BTreeMap<u64, Vec<SavedFence>>,
    poisoned: bool,
}

impl Wal {
    /// The binding commits to the node identity, roster, genesis and workload.
    /// Public records have no secret signing material. Dropping the file releases
    /// the advisory lock, including when a validator is killed.
    pub fn open(node_dir: &Path, binding: &[u8; 32]) -> Result<(Self, Vec<Vec<u8>>)> {
        let path = node_dir.join("wal.bin");
        let mut options = OpenOptions::new();
        options
            .read(true)
            .write(true)
            .custom_flags(libc::O_NOFOLLOW);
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
            ensure!(
                actual.as_slice() == header,
                "WAL version or node binding differs"
            );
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
            fences_by_event: BTreeMap::new(),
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
            ensure!(
                seq == wal
                    .frame_no
                    .checked_add(1)
                    .context("WAL sequence exhausted")?
                    && prefix[17..] == wal.previous,
                "WAL sequence or digest chain mismatch"
            );
            ensure!(
                matches!(tag, EVENT | FENCE)
                    && (1..=MAX_BODY).contains(&size)
                    && (tag != FENCE || size == 41),
                "invalid WAL record type or length"
            );
            let head_hash = digest(&prefix);
            let hash_available = (remaining - PREFIX as u64).min(DIGEST as u64) as usize;
            let mut actual = [0; DIGEST];
            wal.file.read_exact(&mut actual[..hash_available])?;
            ensure!(
                actual[..hash_available] == head_hash[..hash_available],
                "WAL prefix checksum"
            );
            let complete_size = PREFIX + 2 * DIGEST + size;
            if remaining < complete_size as u64 {
                wal.truncate_tail(start)?;
                break;
            }
            let mut body = vec![0; size];
            wal.file.read_exact(&mut body)?;
            wal.file.read_exact(&mut actual)?;
            ensure!(
                actual == record_digest(&prefix, &body),
                "WAL record checksum"
            );
            if tag == EVENT {
                events.push(body);
                wal.events += 1;
            } else {
                let kind = body[0];
                ensure!((1..=4).contains(&kind), "unknown WAL fence type");
                let round = u64::from_be_bytes(body[1..9].try_into()?);
                let payload_hash: Hash = body[9..].try_into()?;
                ensure!(
                    !wal.fenced.contains_key(&(kind, round)),
                    "duplicate WAL fence"
                );
                wal.index_fence(kind, round, payload_hash);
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
        ensure!(
            !self.poisoned,
            "WAL write failed earlier; reopen before use"
        );
        ensure!(
            !body.is_empty() && body.len() <= MAX_BODY,
            "invalid WAL payload size"
        );
        let seq = self
            .frame_no
            .checked_add(1)
            .context("WAL sequence exhausted")?;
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

    fn index_fence(&mut self, tag: u8, round: u64, id: Hash) {
        self.fenced.insert((tag, round), id);
        self.fences_by_event.entry(self.events).or_default().push((
            KINDS[usize::from(tag) - 1],
            round,
            id,
        ));
    }

    /// Identities first fenced after this event, in the original durable order.
    /// Event zero identifies initialization. Equal retransmissions reuse their
    /// earlier fence and therefore do not introduce another record.
    pub fn fenced_at(&self, event_index: u64) -> &[(&'static str, u64, [u8; 32])] {
        self.fences_by_event
            .get(&event_index)
            .map_or(&[], Vec::as_slice)
    }

    /// Fence signed outbound bytes before handing them to the transport.
    pub fn fence(&mut self, kind: &str, round: u64, payload: &[u8]) -> Result<()> {
        ensure!(
            !self.poisoned,
            "WAL write failed earlier; reopen before use"
        );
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
        self.index_fence(tag, round, id);
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::sync::atomic::{AtomicU64, Ordering};

    static NEXT: AtomicU64 = AtomicU64::new(0);
    struct Dir(std::path::PathBuf);
    impl Dir {
        fn new() -> Self {
            let id = NEXT.fetch_add(1, Ordering::Relaxed);
            let dir =
                std::env::temp_dir().join(format!("clob-fixture-wal-{}-{id}", std::process::id()));
            fs::create_dir(&dir).unwrap();
            Self(dir)
        }
    }
    impl Drop for Dir {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn restart_replays_events_in_order_and_preserves_signing_fences() -> Result<()> {
        let tmp = Dir::new();
        let binding = [5; 32];
        let (mut wal, events) = Wal::open(&tmp.0, &binding)?;
        assert!(events.is_empty());
        assert!(Wal::open(&tmp.0, &binding).is_err());
        assert_eq!(wal.append_event(b"first")?, 1);
        wal.fence("Vote", 9, b"signed vote")?;
        assert_eq!(wal.append_event(b"second")?, 2);
        drop(wal);
        assert!(Wal::open(&tmp.0, &[6; 32]).is_err());
        let (mut wal, recovered) = Wal::open(&tmp.0, &binding)?;
        assert_eq!(recovered, [b"first".to_vec(), b"second".to_vec()]);
        assert!(wal.fenced_at(0).is_empty());
        assert_eq!(wal.fenced_at(1), &[("Vote", 9, digest(b"signed vote"))]);
        assert!(wal.fenced_at(2).is_empty());
        let old = wal.file.metadata()?.len();
        wal.fence("Vote", 9, b"signed vote")?;
        assert_eq!(old, wal.file.metadata()?.len());
        assert!(wal.fence("Vote", 9, b"different vote").is_err());
        wal.fence("Timeout", 9, b"signed timeout")?;
        assert_eq!(
            wal.fenced_at(2),
            &[("Timeout", 9, digest(b"signed timeout"))]
        );
        assert_eq!(wal.append_event(b"third")?, 3);
        Ok(())
    }

    #[test]
    fn interrupted_final_frame_recovers_only_complete_prefix() -> Result<()> {
        let tmp = Dir::new();
        let path = tmp.0.join("wal.bin");
        let binding = [9; 32];
        let (mut wal, _) = Wal::open(&tmp.0, &binding)?;
        wal.append_event(b"durable prior event")?;
        wal.fence("Proposal", 1, b"durable prior proposal")?;
        let durable = wal.file.metadata()?.len() as usize;
        wal.append_event(b"incomplete terminal event")?;
        drop(wal);
        let full = fs::read(&path)?;
        for cut in [
            1,
            4,
            18,
            PREFIX,
            PREFIX + DIGEST - 1,
            PREFIX + DIGEST + 1,
            full.len() - durable - 1,
        ] {
            fs::write(&path, &full[..durable + cut])?;
            let (mut wal, events) = Wal::open(&tmp.0, &binding)?;
            assert_eq!(events, [b"durable prior event".to_vec()]);
            assert_eq!(wal.file.metadata()?.len() as usize, durable);
            assert!(wal.fence("Proposal", 1, b"conflicting").is_err());
            assert_eq!(wal.append_event(b"replacement")?, 2);
        }
        Ok(())
    }

    #[test]
    fn corruption_and_invalid_record_order_fail_closed() -> Result<()> {
        let tmp = Dir::new();
        let path = tmp.0.join("wal.bin");
        let binding = [2; 32];
        let (mut wal, _) = Wal::open(&tmp.0, &binding)?;
        wal.append_event(b"alpha")?;
        let second = wal.file.metadata()?.len() as usize;
        wal.append_event(b"beta")?;
        drop(wal);
        let full = fs::read(&path)?;
        for position in [
            1,
            12,
            second,
            second + 11,
            second + 12,
            second + 16,
            second + 24,
            second + PREFIX,
            second + PREFIX + DIGEST,
            full.len() - 1,
        ] {
            let mut bytes = full.clone();
            bytes[position] ^= 1;
            fs::write(&path, &bytes)?;
            assert!(Wal::open(&tmp.0, &binding).is_err());
        }
        let mut missing = full[..40].to_vec();
        missing.extend_from_slice(&full[second..]);
        fs::write(&path, &missing)?;
        assert!(Wal::open(&tmp.0, &binding).is_err());
        Ok(())
    }
}
