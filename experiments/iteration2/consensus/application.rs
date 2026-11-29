//! Application admission and bounded execution for the fixed-body QUIC research network.
use crate::types::{Block, ID};
use anyhow::{anyhow, bail, ensure, Context, Result};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    env,
    ffi::c_void,
    fs::{File, OpenOptions},
    io::{Read, Write},
    path::PathBuf,
    sync::{
        mpsc::{sync_channel, SyncSender},
        Condvar, Mutex, OnceLock,
    },
    thread,
    time::{Duration, Instant},
};

type Hash = [u8; 32];
const DELAY: usize = 3;
const MAX_BODY: u64 = 4 << 20;
const G_DOMAIN: &[u8] = b"clob-rs/genesis/1\0";
const B_DOMAIN: &[u8] = b"clob-rs/block/1\0";
static APP: OnceLock<App> = OnceLock::new();

#[link(name = "clob_pipeline_eval")]
extern "C" {
    fn clob_eval_new(
        manifest: *const u8,
        len: usize,
        state: *mut u8,
        receipts: *mut u8,
    ) -> *mut c_void;
    fn clob_eval_validate(markets: u64, body: *const u8, len: usize) -> i32;
    fn clob_eval_block(
        handle: *mut c_void,
        body: *const u8,
        len: usize,
        state: *mut u8,
        receipts: *mut u8,
        fills: *mut u64,
    ) -> i32;
    fn clob_eval_free(handle: *mut c_void);
}

fn hash(parts: &[&[u8]]) -> Hash {
    let mut h = Sha256::new();
    for part in parts {
        h.update(part);
    }
    h.finalize().into()
}

#[derive(Clone, Copy, Default)]
struct Roots {
    state: Hash,
    receipts: Hash,
    fills: u64,
}
#[derive(Clone, Copy)]
struct Entry {
    id: Hash,
    roots: Option<Roots>,
}
struct Ledger {
    entries: Vec<Entry>,
    executed: usize,
    ordered: usize,
    log: File,
    last_stall: Option<(usize, bool)>,
}
struct Task {
    height: usize,
    bytes: Vec<u8>,
}
struct App {
    dir: PathBuf,
    manifest: Hash,
    markets: u64,
    bodies: Vec<Hash>,
    gated: bool,
    jobs: SyncSender<Task>,
    ledger: Mutex<Ledger>,
    advanced: Condvar,
}

fn stamp() -> u64 {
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

fn event(l: &mut Ledger, mut data: Value) {
    data["mono_ns"] = json!(stamp());
    // One append/write per record. The portably replayable state is the validated
    // consensus DB and input bytes. The append-only trace is instrumentation.
    let mut bytes = serde_json::to_vec(&data).expect("event encoding");
    bytes.push(b'\n');
    l.log.write_all(&bytes).expect("application event write");
}

fn roots_event(kind: &str, height: usize, entry: Entry, r: Roots) -> Value {
    json!({"kind":kind,"height":height,"block_id":hex::encode(entry.id),
        "state_root":hex::encode(r.state),"receipts_root":hex::encode(r.receipts),"fills":r.fills})
}

pub fn init() -> Result<ID> {
    let dir = PathBuf::from(env::var("CLOB_APP_DIR")?);
    let gated = match env::var("CLOB_APP_MODE")?.as_str() {
        "gated" => true,
        "overlap" => false,
        _ => bail!("invalid CLOB_APP_MODE"),
    };
    let manifest = std::fs::read(dir.join("manifest.json"))?;
    let config: Value = serde_json::from_slice(&manifest)?;
    let markets = config["markets"].as_u64().context("missing markets")?;
    let digests = config["payload_sha256"]
        .as_array()
        .context("missing digests")?;
    ensure!(
        digests.len() <= 10_000 && (1..=64).contains(&markets),
        "manifest limits"
    );
    let bodies: Vec<Hash> = digests
        .iter()
        .map(|v| {
            let mut out = [0; 32];
            hex::decode_to_slice(v.as_str().context("invalid body digest")?, &mut out)?;
            Ok(out)
        })
        .collect::<Result<_>>()?;
    let m = hash(&[&manifest]);
    let genesis = hash(&[G_DOMAIN, &m]);
    let log = OpenOptions::new()
        .create(true)
        .append(true)
        .open(dir.join("events.jsonl"))?;
    let (jobs, rx) = sync_channel::<Task>(DELAY);
    let (ready, genesis_rx) = sync_channel(1);
    let pause = env::var("CLOB_EXEC_DELAY_US")
        .unwrap_or_else(|_| "0".into())
        .parse::<u64>()?;
    ensure!(pause <= 1_000_000, "execution delay out of range");
    thread::Builder::new()
        .name("clob-execution".into())
        .spawn(move || {
            let mut r = Roots::default();
            let handle = unsafe {
                clob_eval_new(
                    manifest.as_ptr(),
                    manifest.len(),
                    r.state.as_mut_ptr(),
                    r.receipts.as_mut_ptr(),
                )
            };
            if handle.is_null() {
                return;
            }
            ready.send(r).expect("genesis consumer");
            for task in rx {
                if pause > 0 {
                    thread::sleep(Duration::from_micros(pause));
                }
                let mut r = Roots::default();
                if unsafe {
                    clob_eval_block(
                        handle,
                        task.bytes.as_ptr(),
                        task.bytes.len(),
                        r.state.as_mut_ptr(),
                        r.receipts.as_mut_ptr(),
                        &mut r.fills,
                    )
                } != 0
                {
                    eprintln!(
                        "admitted application execution failed at height {}",
                        task.height
                    );
                    std::process::abort();
                }
                let app = APP.get().expect("initialized app");
                let mut l = app.ledger.lock().expect("ledger");
                assert_eq!(l.executed + 1, task.height);
                l.entries[task.height].roots = Some(r);
                l.executed = task.height;
                let entry = l.entries[task.height];
                event(&mut l, roots_event("executed", task.height, entry, r));
                app.advanced.notify_all();
            }
            unsafe { clob_eval_free(handle) };
        })?;
    let roots = genesis_rx
        .recv()
        .context("native evaluator rejected genesis")?;
    let ledger = Ledger {
        entries: vec![Entry {
            id: genesis,
            roots: Some(roots),
        }],
        executed: 0,
        ordered: 0,
        log,
        last_stall: None,
    };
    APP.set(App {
        dir,
        manifest: m,
        markets,
        bodies,
        gated,
        jobs,
        ledger: Mutex::new(ledger),
        advanced: Condvar::new(),
    })
    .map_err(|_| anyhow!("duplicate application initialization"))?;
    Ok(genesis.into())
}

fn candidate_id(
    m: &Hash,
    height: usize,
    parent: &Hash,
    body: &Hash,
    entries: &[Entry],
) -> Result<Hash> {
    let mut anchor = vec![0];
    if height >= DELAY {
        let target = height - DELAY;
        let e = entries.get(target).context("missing anchor entry")?;
        let r = e.roots.context("anchor execution incomplete")?;
        anchor[0] = 1;
        anchor.extend((target as u64).to_be_bytes());
        anchor.extend(e.id);
        anchor.extend(r.state);
        anchor.extend(r.receipts);
    }
    Ok(hash(&[
        B_DOMAIN,
        m,
        &(height as u64).to_be_bytes(),
        parent,
        body,
        &anchor,
    ]))
}

impl App {
    fn body(&self, height: usize) -> Result<(Hash, Vec<u8>)> {
        if height > self.bodies.len() {
            return Ok((hash(&[b"[]"]), b"[]".to_vec()));
        }
        let mut bytes = Vec::new();
        File::open(self.dir.join("inbox").join(format!("{height}.json")))?
            .take(MAX_BODY + 1)
            .read_to_end(&mut bytes)?;
        ensure!(bytes.len() as u64 <= MAX_BODY, "oversized application body");
        let digest = hash(&[&bytes]);
        ensure!(
            digest == self.bodies[height - 1],
            "application body digest mismatch"
        );
        ensure!(
            unsafe { clob_eval_validate(self.markets, bytes.as_ptr(), bytes.len()) } == 0,
            "invalid v2 body"
        );
        Ok((digest, bytes))
    }
    fn gate(&self, block: &Block, want: Option<Hash>) -> Result<ID> {
        let h = usize::try_from(block.height)?;
        ensure!(h <= self.bodies.len() + 12, "terminal height");
        let deadline = Instant::now() + Duration::from_secs(3);
        let mut l = self.ledger.lock().expect("ledger");
        ensure!(h <= l.entries.len(), "application parent unavailable");
        if h == 0 {
            ensure!(block.prev == ID::default(), "invalid genesis parent");
        } else {
            ensure!(
                block.prev.as_bytes() == l.entries[h - 1].id,
                "application parent mismatch"
            );
        }
        if h == l.entries.len() {
            let (digest, bytes) = match self.body(h) {
                Ok(result) => result,
                Err(error) => {
                    let missing = error
                        .downcast_ref::<std::io::Error>()
                        .map_or(false, |e| e.kind() == std::io::ErrorKind::NotFound);
                    if l.last_stall != Some((h, missing)) {
                        l.last_stall = Some((h, missing));
                        event(
                            &mut l,
                            json!({"kind":"body_stalled","height":h,"missing":missing}),
                        );
                    }
                    return Err(error);
                }
            };
            while h.saturating_sub(DELAY) > l.executed {
                let wait = deadline.saturating_duration_since(Instant::now());
                ensure!(!wait.is_zero(), "delayed result unavailable");
                l = self.advanced.wait_timeout(l, wait).expect("ledger").0;
            }
            // A simultaneous message may have admitted the identical body while waiting.
            if h == l.entries.len() {
                let id =
                    candidate_id(&self.manifest, h, &l.entries[h - 1].id, &digest, &l.entries)?;
                ensure!(
                    want.map_or(true, |expected| expected == id),
                    "application ID mismatch"
                );
                l.entries.push(Entry { id, roots: None });
                let pending = h - l.executed;
                event(
                    &mut l,
                    json!({"kind":"admitted","height":h,"block_id":hex::encode(id),"outstanding":pending}),
                );
                self.jobs
                    .send(Task { height: h, bytes })
                    .context("worker ended")?;
            }
        }
        let id = l.entries[h].id;
        ensure!(
            want.map_or(true, |expected| expected == id),
            "historical application ID mismatch"
        );
        while self.gated && h > l.executed {
            let wait = deadline.saturating_duration_since(Instant::now());
            ensure!(!wait.is_zero(), "current execution unavailable");
            l = self.advanced.wait_timeout(l, wait).expect("ledger").0;
        }
        Ok(id.into())
    }
}

pub fn build(block: &Block) -> Result<ID> {
    APP.get()
        .context("application unavailable")?
        .gate(block, None)
}
pub fn verify(block: &Block) -> Result<()> {
    let want = block.id.as_bytes().try_into()?;
    APP.get()
        .context("application unavailable")?
        .gate(block, Some(want))
        .map(|_| ())
}

/// Caller has checked the supporting certificates and persisted this prefix.
pub fn ordered(height: u64, tip_id: ID) -> Result<()> {
    let app = APP.get().context("application unavailable")?;
    let h = usize::try_from(height)?;
    let mut l = app.ledger.lock().expect("ledger");
    ensure!(
        l.entries.get(h).map(|e| e.id.as_slice()) == Some(tip_id.as_bytes()),
        "unadmitted ordered block"
    );
    while l.ordered < h {
        let n = l.ordered + 1;
        let entry = l.entries[n];
        event(
            &mut l,
            json!({"kind":"ordered","height":n,"block_id":hex::encode(entry.id)}),
        );
        l.ordered = n;
        if n > DELAY {
            let target = n - DELAY;
            let result = l.entries[target];
            let roots = result.roots.context("committed result missing")?;
            let mut record = roots_event("verified", target, result, roots);
            record["anchor_height"] = json!(n);
            record["anchor_id"] = json!(hex::encode(entry.id));
            event(&mut l, record);
        }
    }
    Ok(())
}

pub fn ready() -> Result<()> {
    let app = APP.get().context("application unavailable")?;
    let mut l = app.ledger.lock().expect("ledger");
    event(&mut l, json!({"kind":"ready","height":0}));
    Ok(())
}

pub fn vote_dispatch(block: &Block) -> Result<()> {
    let app = APP.get().context("application unavailable")?;
    let mut l = app.ledger.lock().expect("ledger");
    let h = usize::try_from(block.height)?;
    ensure!(
        l.entries.get(h).map(|entry| entry.id.as_slice()) == Some(block.id.as_bytes()),
        "vote for unknown application block"
    );
    ensure!(!app.gated || l.executed >= h, "gated vote before execution");
    let executed = l.executed;
    event(
        &mut l,
        json!({"kind":"vote_dispatch","height":h,"block_id":hex::encode(block.id.as_bytes()),"executed_height":executed}),
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reject_bad_application_inputs_and_bound_delayed_work() -> Result<()> {
        let dir = env::temp_dir().join(format!("clob-gate-{}", std::process::id()));
        std::fs::create_dir(&dir)?;
        std::fs::create_dir(dir.join("inbox"))?;
        let digests = vec![hex::encode(hash(&[b"[]"])); 4];
        std::fs::write(
            dir.join("manifest.json"),
            serde_json::to_vec(&json!({
                "version":1, "markets":1, "initial":[], "funding":[], "payload_sha256":digests
            }))?,
        )?;
        env::set_var("CLOB_APP_DIR", &dir);
        env::set_var("CLOB_APP_MODE", "overlap");
        env::set_var("CLOB_EXEC_DELAY_US", "20000");
        let genesis = init()?;
        let mk = |h, prev| Block {
            height: h,
            prev,
            id: ID::default(),
        };
        let first = mk(1, genesis);
        assert!(build(&first).is_err(), "unreleased input admitted");
        std::fs::write(dir.join("inbox/1.json"), b"[null]")?;
        assert!(build(&first).is_err(), "wrong payload bytes admitted");
        for h in 1..=4 {
            std::fs::write(dir.join("inbox").join(format!("{h}.json")), b"[]")?;
        }
        assert!(build(&mk(1, ID::default())).is_err(), "wrong parent");
        assert!(build(&mk(5, genesis)).is_err(), "uncertified height gap");
        assert!(
            build(&mk(17, genesis)).is_err(),
            "height beyond terminal schedule"
        );
        let app = APP.get().unwrap();
        let id1 = build(&first)?;
        let id2 = build(&mk(2, id1))?;
        let id3 = build(&mk(3, id2))?;
        let pending = {
            let l = app.ledger.lock().unwrap();
            l.entries.len() - 1 - l.executed
        };
        assert!((1..=3).contains(&pending), "expected deferred execution");
        let mut fourth = mk(4, id3);
        // Leave height 4 unadmitted while both alternate anchor encodings are checked.
        let l = app.ledger.lock().unwrap();
        let (l, _) = app
            .advanced
            .wait_timeout_while(l, Duration::from_secs(3), |l| l.executed < 1)
            .unwrap();
        assert!(
            l.executed >= 1,
            "delayed anchor admitted before its worker finished"
        );
        let target = l.entries[1];
        let roots = target.roots.unwrap();
        drop(l);
        for (target_h, state) in [(0, roots.state), (1, [0; 32])] {
            let mut older = vec![1];
            older.extend((target_h as u64).to_be_bytes());
            older.extend(target.id);
            older.extend(state);
            older.extend(roots.receipts);
            fourth.id = hash(&[
                B_DOMAIN,
                &app.manifest,
                &4u64.to_be_bytes(),
                id3.as_bytes(),
                &hash(&[b"[]"]),
                &older,
            ])
            .into();
            assert!(verify(&fourth).is_err(), "wrong signed delayed commitment");
            assert_eq!(app.ledger.lock().unwrap().entries.len(), 4);
        }
        fourth.id = build(&fourth)?;
        verify(&fourth)?;
        std::fs::remove_dir_all(dir)?;
        Ok(())
    }
}
