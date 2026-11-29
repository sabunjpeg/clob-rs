//! Per-validator native application, bounded worker and branch-indexed durable journal.
//! The frozen per-height body uniquely determines its application state. Different
//! consensus IDs may only reuse a materialized level after checking their own parent.
use anyhow::{anyhow, bail, ensure, Context, Result};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    collections::HashMap,
    ffi::c_void,
    fs::{self, File, OpenOptions},
    io::{Read, Seek, SeekFrom, Write},
    os::fd::AsRawFd,
    path::{Path, PathBuf},
    sync::{
        mpsc::{sync_channel, SyncSender},
        Arc, Condvar, Mutex,
    },
    thread,
    time::{Duration, Instant},
};

pub type Hash = [u8; 32];
pub const DELAY: usize = 3;
const MAX_BODY: usize = 4 * 1024 * 1024;
const MAX_RECORD: usize = 2 * MAX_BODY + 4096;
const MAX_MANIFEST: usize = 16 * 1024 * 1024;
const HEARTBEATS: usize = 12;

#[link(name = "clob_pipeline_eval")]
unsafe extern "C" {
    fn clob_eval_new(
        manifest: *const u8,
        len: usize,
        state: *mut u8,
        receipts: *mut u8,
    ) -> *mut c_void;
    fn clob_eval_validate(markets: u64, data: *const u8, len: usize) -> i32;
    fn clob_eval_block(
        eval: *mut c_void,
        data: *const u8,
        len: usize,
        state: *mut u8,
        receipts: *mut u8,
        fills: *mut u64,
    ) -> i32;
    fn clob_eval_free(eval: *mut c_void);
}
struct Eval(*mut c_void);
// Sole ownership moves from the recovery replay to the worker. Both use the same
// sequential, heap-owned evaluator with no thread-local or external handles.
unsafe impl Send for Eval {}
impl Drop for Eval {
    fn drop(&mut self) {
        unsafe { clob_eval_free(self.0) };
    }
}
impl Eval {
    fn open(bytes: &[u8]) -> Result<(Self, Roots)> {
        let mut r = Roots::default();
        let p = unsafe {
            clob_eval_new(
                bytes.as_ptr(),
                bytes.len(),
                r.state.as_mut_ptr(),
                r.receipts.as_mut_ptr(),
            )
        };
        ensure!(!p.is_null(), "native evaluator rejected the manifest");
        Ok((Self(p), r))
    }
    fn execute(&mut self, body: &[u8]) -> Result<Roots> {
        let mut r = Roots::default();
        let result = unsafe {
            clob_eval_block(
                self.0,
                body.as_ptr(),
                body.len(),
                r.state.as_mut_ptr(),
                r.receipts.as_mut_ptr(),
                &mut r.fills,
            )
        };
        ensure!(result == 0, "native evaluator rejected scheduled body");
        Ok(r)
    }
}
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, Default)]
struct Roots {
    state: Hash,
    receipts: Hash,
    fills: u64,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Commitment {
    pub height: u64,
    pub block_id: Hash,
    pub state_root: Hash,
    pub receipts_root: Hash,
    pub fills: u64,
}
impl Commitment {
    fn same_header(&self, other: &Self) -> bool {
        (
            self.height,
            self.block_id,
            self.state_root,
            self.receipts_root,
        ) == (
            other.height,
            other.block_id,
            other.state_root,
            other.receipts_root,
        )
    }
}
pub struct Payload {
    pub bytes: Vec<u8>,
    pub id: Hash,
    pub anchor: Option<Commitment>,
}
#[derive(Clone, Copy)]
struct Branch {
    height: usize,
    parent: Hash,
}
struct Level {
    id: Hash,
    body: Arc<[u8]>,
    roots: Option<Roots>,
}
struct State {
    levels: Vec<Level>,
    branches: HashMap<Hash, Branch>,
    finalized: Vec<Hash>,
    executed: usize,
    durable: File,
    log: File,
    stalled: Option<(usize, bool)>,
    failure: Option<String>,
}
struct Inner {
    dir: PathBuf,
    domain: Hash,
    markets: u64,
    expected: Vec<Hash>,
    gated: bool,
    state: Mutex<State>,
    changed: Condvar,
}
#[derive(Clone)]
pub struct Provider {
    inner: Arc<Inner>,
    jobs: SyncSender<(usize, Arc<[u8]>)>,
}

#[derive(Debug, Serialize, Deserialize)]
enum Record {
    Genesis {
        domain: Hash,
        protocol_id: Hash,
    },
    Admission {
        height: usize,
        protocol_id: Hash,
        parent: Hash,
        id: Hash,
        body: Option<String>,
    },
    Execution {
        height: usize,
        roots: Roots,
    },
    Finalization {
        protocol_id: Hash,
    },
}
fn hash(parts: &[&[u8]]) -> Hash {
    let mut h = Sha256::new();
    for p in parts {
        h.update(p);
    }
    h.finalize().into()
}
fn app_id(domain: Hash, h: usize, parent: Hash, body: Hash, anchor: Option<Commitment>) -> Hash {
    let mut a = vec![u8::from(anchor.is_some())];
    if let Some(c) = anchor {
        a.extend_from_slice(&c.height.to_be_bytes());
        a.extend(c.block_id);
        a.extend(c.state_root);
        a.extend(c.receipts_root);
    }
    hash(&[
        b"clob-rs/block/1\0",
        &domain,
        &(h as u64).to_be_bytes(),
        &parent,
        &body,
        &a,
    ])
}
fn mono() -> u64 {
    let mut ts = libc::timespec {
        tv_sec: 0,
        tv_nsec: 0,
    };
    assert_eq!(
        unsafe { libc::clock_gettime(libc::CLOCK_MONOTONIC, &mut ts) },
        0
    );
    ts.tv_sec as u64 * 1_000_000_000 + ts.tv_nsec as u64
}
fn emit(s: &mut State, mut v: Value) -> Result<()> {
    v["mono_ns"] = json!(mono());
    let mut bytes = serde_json::to_vec(&v)?;
    bytes.push(b'\n');
    s.log.write_all(&bytes)?;
    Ok(())
}
fn persist(s: &mut State, r: &Record) -> Result<()> {
    if let Some(e) = &s.failure {
        bail!("native store failed: {e}")
    }
    let result = write_record(s, r);
    if let Err(e) = &result {
        s.failure = Some(format!("{e:#}"));
    }
    result
}
fn write_record(s: &mut State, r: &Record) -> Result<()> {
    let value = serde_json::to_vec(r)?;
    ensure!(value.len() <= MAX_RECORD, "journal record limit");
    // Prefix framing and a checksum distinguish a torn final write from a complete
    // invalid record. Each durable notification is synced before it is observed.
    s.durable.write_all(&(value.len() as u32).to_be_bytes())?;
    s.durable.write_all(&value)?;
    s.durable.write_all(&hash(&[&value]))?;
    s.durable.sync_data()?;
    Ok(())
}
fn read_journal(file: &mut File) -> Result<Vec<Record>> {
    file.seek(SeekFrom::Start(0))?;
    let end = file.metadata()?.len();
    let mut offset = 0;
    let mut rows = Vec::new();
    while offset < end {
        if end - offset < 4 {
            break;
        }
        let mut size = [0u8; 4];
        file.read_exact(&mut size)?;
        let len = u32::from_be_bytes(size) as usize;
        ensure!(len <= MAX_RECORD, "invalid durable frame at {offset}");
        if end - offset < 4 + len as u64 + 32 {
            break;
        }
        let mut data = vec![0; len];
        let mut digest = [0; 32];
        file.read_exact(&mut data)?;
        file.read_exact(&mut digest)?;
        ensure!(
            hash(&[&data]) == digest,
            "journal checksum mismatch at {offset}"
        );
        rows.push(serde_json::from_slice(&data)?);
        offset += 4 + len as u64 + 32;
    }
    if offset < end {
        file.set_len(offset)?;
        file.sync_data()?;
    }
    file.seek(SeekFrom::End(0))?;
    Ok(rows)
}
fn commit_at(s: &State, h: usize) -> Option<Commitment> {
    let item = s.levels.get(h)?;
    let r = item.roots?;
    Some(Commitment {
        height: h as u64,
        block_id: item.id,
        state_root: r.state,
        receipts_root: r.receipts,
        fills: r.fills,
    })
}
fn valid_body(markets: u64, expected: &[Hash], h: usize, bytes: &[u8]) -> Result<Hash> {
    ensure!(
        h > 0 && h <= expected.len() + HEARTBEATS && bytes.len() <= MAX_BODY,
        "payload bounds"
    );
    let digest = hash(&[bytes]);
    ensure!(
        if h <= expected.len() {
            digest == expected[h - 1]
        } else {
            bytes == b"[]"
        },
        "application body mismatch"
    );
    ensure!(
        unsafe { clob_eval_validate(markets, bytes.as_ptr(), bytes.len()) } == 0,
        "invalid application body"
    );
    Ok(digest)
}
fn add_branch(
    s: &mut State,
    domain: Hash,
    markets: u64,
    expected: &[Hash],
    h: usize,
    up: Hash,
    parent: Hash,
    id: Hash,
    bytes: Option<&str>,
) -> Result<()> {
    ensure!(
        !s.branches.contains_key(&up),
        "duplicate consensus admission record"
    );
    ensure!(
        h > 0 && s.branches.get(&parent).is_some_and(|p| p.height + 1 == h),
        "unavailable consensus parent"
    );
    let anchor = if h >= DELAY {
        Some(commit_at(s, h - DELAY).context("delayed result unavailable")?)
    } else {
        None
    };
    if let Some(body) = bytes {
        ensure!(h == s.levels.len(), "non-contiguous admitted application");
        let digest = valid_body(markets, expected, h, body.as_bytes())?;
        ensure!(
            id == app_id(domain, h, s.levels[h - 1].id, digest, anchor),
            "wrong normalized ID"
        );
        s.levels.push(Level {
            id,
            body: Arc::from(body.as_bytes()),
            roots: None,
        });
    } else {
        ensure!(
            s.levels.get(h).is_some_and(|l| l.id == id),
            "unknown application branch"
        );
    }
    s.branches.insert(up, Branch { height: h, parent });
    Ok(())
}
fn finalized_path(s: &State, tip: Hash) -> Result<Vec<Hash>> {
    let mut id = tip;
    let mut suffix = vec![];
    loop {
        let b = s
            .branches
            .get(&id)
            .context("unknown finalized protocol block")?;
        if b.height < s.finalized.len() {
            ensure!(s.finalized[b.height] == id, "conflicting finalized branch");
            break;
        }
        suffix.push(id);
        id = b.parent;
    }
    suffix.reverse();
    Ok(suffix)
}
fn record_result(s: &mut State, h: usize, r: Roots) -> Result<()> {
    ensure!(
        h == s.executed + 1 && h < s.levels.len(),
        "out-of-order execution"
    );
    s.levels[h].roots = Some(r);
    s.executed = h;
    Ok(())
}
impl Provider {
    pub fn open(dir: &Path, genesis_protocol: Hash) -> Result<Self> {
        let manifest = fs::read(dir.join("manifest.json"))?;
        ensure!(
            manifest.len() <= MAX_MANIFEST,
            "manifest exceeds resource bounds"
        );
        let parsed: Value = serde_json::from_slice(&manifest)?;
        let markets = parsed["markets"].as_u64().context("missing market count")?;
        let expected: Vec<Hash> = parsed["payload_sha256"]
            .as_array()
            .context("missing hashes")?
            .iter()
            .map(|v| {
                let mut x = [0; 32];
                hex::decode_to_slice(v.as_str().context("invalid digest")?, &mut x)?;
                Ok(x)
            })
            .collect::<Result<_>>()?;
        let domain = hash(&[&manifest]);
        let genesis = hash(&[b"clob-rs/genesis/1\0", &domain]);
        let (mut evaluator, roots) = Eval::open(&manifest)?;
        let mut durable = OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .truncate(false)
            .open(dir.join("native.wal"))?;
        ensure!(
            unsafe { libc::flock(durable.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } == 0,
            "native journal already owned or locking unavailable"
        );
        let rows = read_journal(&mut durable)?;
        let log = OpenOptions::new()
            .append(true)
            .create(true)
            .open(dir.join("events.jsonl"))?;
        File::open(dir)?.sync_all()?;
        let mut state = State {
            levels: vec![Level {
                id: genesis,
                body: Arc::from(&b""[..]),
                roots: Some(roots),
            }],
            branches: HashMap::from([(
                genesis_protocol,
                Branch {
                    height: 0,
                    parent: genesis_protocol,
                },
            )]),
            finalized: vec![genesis_protocol],
            executed: 0,
            durable,
            log,
            stalled: None,
            failure: None,
        };
        if rows.is_empty() {
            persist(
                &mut state,
                &Record::Genesis {
                    domain,
                    protocol_id: genesis_protocol,
                },
            )?;
        }
        for (n, row) in rows.into_iter().enumerate() {
            ensure!(
                n != 0 || matches!(row, Record::Genesis { .. }),
                "missing journal genesis"
            );
            match row {
                Record::Genesis {
                    domain: m,
                    protocol_id,
                } => ensure!(
                    n == 0 && m == domain && protocol_id == genesis_protocol,
                    "durable genesis mismatch"
                ),
                Record::Admission {
                    height,
                    protocol_id,
                    parent,
                    id,
                    body,
                } => add_branch(
                    &mut state,
                    domain,
                    markets,
                    &expected,
                    height,
                    protocol_id,
                    parent,
                    id,
                    body.as_deref(),
                )?,
                Record::Execution { height, roots } => {
                    let item = state
                        .levels
                        .get(height)
                        .context("execution missing admission")?;
                    ensure!(
                        evaluator.execute(&item.body)? == roots,
                        "restart replay mismatch at {height}"
                    );
                    record_result(&mut state, height, roots)?;
                }
                Record::Finalization { protocol_id } => {
                    let path = finalized_path(&state, protocol_id)?;
                    state.finalized.extend(path);
                }
            }
        }
        let gated = match std::env::var("CLOB_APP_MODE")
            .unwrap_or_else(|_| "overlap".into())
            .as_str()
        {
            "gated" => true,
            "overlap" => false,
            _ => bail!("unknown CLOB_APP_MODE"),
        };
        let delay: u64 = std::env::var("CLOB_EXEC_DELAY_US")
            .unwrap_or_else(|_| "0".into())
            .parse()?;
        ensure!(delay <= 1_000_000, "execution delay out of range");
        let pending: Vec<_> = state
            .levels
            .iter()
            .enumerate()
            .skip(state.executed + 1)
            .map(|(h, l)| (h, l.body.clone()))
            .collect();
        ensure!(pending.len() <= DELAY, "restart queue exceeded bound");
        let resumed_jobs = pending.len();
        let replayed_executions = state.executed;
        let inner = Arc::new(Inner {
            dir: dir.to_owned(),
            domain,
            markets,
            expected,
            gated,
            state: Mutex::new(state),
            changed: Condvar::new(),
        });
        let (jobs, rx) = sync_channel::<(usize, Arc<[u8]>)>(DELAY);
        let worker = Arc::clone(&inner);
        thread::Builder::new().name("clob-native-c".into()).spawn(move ||{
            let result=(||->Result<()>{
                for (h,body) in rx {
                    if delay>0 {thread::sleep(Duration::from_micros(delay));}
                    let roots=evaluator.execute(&body)?;
                    let mut s=worker.state.lock().expect("native ledger lock");
                    persist(&mut s,&Record::Execution{height:h,roots})?;
                    record_result(&mut s,h,roots)?;
                    let id=hex::encode(s.levels[h].id);
                    emit(&mut s,json!({"kind":"executed","height":h,"block_id":id,"state_root":hex::encode(roots.state),
                                      "receipts_root":hex::encode(roots.receipts),"fills":roots.fills}))?;
                    worker.changed.notify_all();
                } Ok(())
            })();
            if let Err(e)=result {
                let mut s=worker.state.lock().expect("native ledger lock");
                s.failure=Some(format!("{e:#}"));worker.changed.notify_all();
            }
        })?;
        for item in pending {
            jobs.send(item)
                .map_err(|_| anyhow!("worker stopped during recovery"))?;
        }
        let app = Self { inner, jobs };
        let mut s = app.inner.state.lock().expect("native ledger lock");
        let finalized = s.finalized.len() - 1;
        let executed = s.executed;
        emit(
            &mut s,
            json!({"kind":"native_ready","height":finalized,"executed_height":executed,
                          "resumed_jobs":resumed_jobs,"replayed_executions":replayed_executions}),
        )?;
        drop(s);
        Ok(app)
    }
    fn candidate(&self, s: &mut State, h: usize, parent: Hash) -> Result<Option<Payload>> {
        if let Some(e) = &s.failure {
            bail!("native worker failed: {e}");
        }
        if h == 0 || h > self.inner.expected.len() + HEARTBEATS {
            return Ok(None);
        }
        let Some(p) = s.branches.get(&parent) else {
            return Ok(None);
        };
        ensure!(p.height + 1 == h, "proposal height/parent mismatch");
        if h > s.executed + DELAY {
            return Ok(None);
        }
        let bytes = if let Some(level) = s.levels.get(h) {
            level.body.to_vec()
        } else if h > self.inner.expected.len() {
            b"[]".to_vec()
        } else {
            let path = self.inner.dir.join("inbox").join(format!("{h}.json"));
            match File::open(path) {
                Ok(f) => {
                    let mut b = Vec::new();
                    f.take(MAX_BODY as u64 + 1).read_to_end(&mut b)?;
                    b
                }
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
                    if s.stalled != Some((h, true)) {
                        emit(s, json!({"kind":"body_stalled","height":h,"missing":true}))?;
                        s.stalled = Some((h, true));
                    }
                    return Ok(None);
                }
                Err(e) => return Err(e.into()),
            }
        };
        let digest = match valid_body(self.inner.markets, &self.inner.expected, h, &bytes) {
            Ok(v) => v,
            Err(e) => {
                if s.stalled != Some((h, false)) {
                    emit(s, json!({"kind":"body_stalled","height":h,"missing":false}))?;
                    s.stalled = Some((h, false));
                }
                if h < s.levels.len() {
                    return Err(e);
                }
                return Ok(None);
            }
        };
        let anchor = if h >= DELAY {
            let Some(c) = commit_at(s, h - DELAY) else {
                return Ok(None);
            };
            Some(c)
        } else {
            None
        };
        let id = app_id(self.inner.domain, h, s.levels[h - 1].id, digest, anchor);
        Ok(Some(Payload { bytes, id, anchor }))
    }
    pub fn proposal(&self, height: u64, parent: Hash) -> Result<Option<Payload>> {
        let mut s = self.inner.state.lock().expect("native ledger lock");
        self.candidate(&mut s, usize::try_from(height)?, parent)
    }
    pub fn admit(
        &self,
        height: u64,
        protocol_id: Hash,
        parent: Hash,
        carrier: &[u8],
        supplied: Option<&Commitment>,
    ) -> Result<Hash> {
        let h = usize::try_from(height)?;
        let mut s = self.inner.state.lock().expect("native ledger lock");
        let payload = self
            .candidate(&mut s, h, parent)?
            .context("application body, parent or delayed execution unavailable")?;
        ensure!(
            payload.bytes.as_slice() == carrier,
            "signed carrier differs from locally available body"
        );
        ensure!(
            match (payload.anchor, supplied) {
                (Some(a), Some(b)) => a.same_header(b),
                (None, None) => true,
                _ => false,
            },
            "incorrect delayed application header"
        );
        if let Some(branch) = s.branches.get(&protocol_id) {
            ensure!(
                branch.height == h && branch.parent == parent && s.levels[h].id == payload.id,
                "inconsistent upstream identity"
            );
        } else {
            let fresh = h == s.levels.len();
            let record = Record::Admission {
                height: h,
                protocol_id,
                parent,
                id: payload.id,
                body: if fresh {
                    Some(std::str::from_utf8(carrier)?.to_owned())
                } else {
                    None
                },
            };
            persist(&mut s, &record)?;
            add_branch(
                &mut s,
                self.inner.domain,
                self.inner.markets,
                &self.inner.expected,
                h,
                protocol_id,
                parent,
                payload.id,
                if fresh {
                    Some(std::str::from_utf8(carrier)?)
                } else {
                    None
                },
            )?;
            let pending = h.saturating_sub(s.executed);
            emit(
                &mut s,
                json!({"kind":if fresh {"admitted"} else {"branch_admitted"},"height":h,
                              "block_id":hex::encode(payload.id),"upstream_id":hex::encode(protocol_id),"outstanding":pending}),
            )?;
            if fresh {
                self.jobs
                    .send((h, s.levels[h].body.clone()))
                    .map_err(|_| anyhow!("native worker unavailable"))?;
            }
        }
        if self.inner.gated {
            let deadline = Instant::now() + Duration::from_secs(5);
            while h > s.executed {
                if let Some(e) = &s.failure {
                    bail!("native worker failed: {e}");
                }
                let budget = deadline.saturating_duration_since(Instant::now());
                ensure!(!budget.is_zero(), "current native execution unavailable");
                s = self
                    .inner
                    .changed
                    .wait_timeout(s, budget)
                    .expect("native ledger lock")
                    .0;
            }
        }
        Ok(payload.id)
    }
    pub fn result(&self, id: Hash, height: u64, finalized: bool) -> Option<Commitment> {
        let h = usize::try_from(height).ok()?;
        let s = self.inner.state.lock().ok()?;
        let b = s.branches.get(&id)?;
        if b.height != h || (finalized && s.finalized.get(h) != Some(&id)) || s.failure.is_some() {
            return None;
        }
        commit_at(&s, h)
    }
    pub fn has_block(&self, id: Hash, height: u64, finalized: bool) -> bool {
        self.result(id, height, finalized).is_some()
    }
    pub fn consensus_ready(&self) -> Result<()> {
        let mut s = self.inner.state.lock().expect("native ledger lock");
        let height = s.finalized.len() - 1;
        let executed = s.executed;
        emit(
            &mut s,
            json!({"kind":"ready","height":height,"executed_height":executed}),
        )
    }
    pub fn finalized_height(&self) -> u64 {
        self.inner
            .state
            .lock()
            .expect("native ledger lock")
            .finalized
            .len() as u64
            - 1
    }
    pub fn executed_finalized_height(&self) -> u64 {
        let s = self.inner.state.lock().expect("native ledger lock");
        s.executed.min(s.finalized.len() - 1) as u64
    }
    pub fn vote_dispatch(&self, id: Hash) -> Result<()> {
        let mut s = self.inner.state.lock().expect("native ledger lock");
        let h = s
            .branches
            .get(&id)
            .context("vote for unknown upstream identity")?
            .height;
        ensure!(
            !self.inner.gated || s.executed >= h,
            "vote before gated execution"
        );
        let app = s.levels[h].id;
        let executed = s.executed;
        emit(
            &mut s,
            json!({"kind":"vote_dispatch","height":h,"block_id":hex::encode(app),
                          "upstream_id":hex::encode(id),"executed_height":executed}),
        )
    }
    pub fn finalize(&self, id: Hash) -> Result<()> {
        let mut s = self.inner.state.lock().expect("native ledger lock");
        let path = finalized_path(&s, id)?;
        if path.is_empty() {
            return Ok(());
        }
        persist(&mut s, &Record::Finalization { protocol_id: id })?;
        for up in path {
            let h = s.finalized.len();
            s.finalized.push(up);
            let app = s.levels[h].id;
            emit(
                &mut s,
                json!({"kind":"ordered","height":h,"block_id":hex::encode(app),"upstream_id":hex::encode(up)}),
            )?;
            if h > DELAY {
                let target = h - DELAY;
                let c = commit_at(&s, target).context("ordered anchor without execution")?;
                let origin = s.finalized[target];
                emit(
                    &mut s,
                    json!({"kind":"verified","height":target,"block_id":hex::encode(c.block_id),
                    "upstream_id":hex::encode(origin),"state_root":hex::encode(c.state_root),"receipts_root":hex::encode(c.receipts_root),
                    "fills":c.fills,"anchor_height":h,"anchor_id":hex::encode(app),"anchor_upstream_id":hex::encode(up)}),
                )?;
            }
        }
        Ok(())
    }
}
