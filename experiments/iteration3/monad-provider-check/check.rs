//! Independent of network/QC operation. Checks the real native provider and durable restart.
#[path = "../monad/provider.rs"]
mod provider;
use anyhow::{ensure, Context, Result};
use provider::{Commitment, Provider};
use serde_json::{json, Value};
use std::{
    env,
    fs::{self, File, OpenOptions},
    io::Write,
    path::Path,
    process::Command,
    thread,
    time::{Duration, Instant},
};

fn h(text: &Value) -> [u8; 32] {
    let mut b = [0; 32];
    hex::decode_to_slice(text.as_str().unwrap(), &mut b).unwrap();
    b
}
fn key(n: u8) -> [u8; 32] {
    [n; 32]
}
fn wait_result(p: &Provider, id: [u8; 32], height: u64) -> Result<Commitment> {
    let limit = Instant::now() + Duration::from_secs(5);
    loop {
        if let Some(v) = p.result(id, height, false) {
            return Ok(v);
        }
        ensure!(
            Instant::now() < limit,
            "worker did not materialize H{height}"
        );
        thread::sleep(Duration::from_millis(2));
    }
}
fn phase(dir: &Path, fixtures: &Path, part: &str) -> Result<()> {
    let oracle: Vec<Value> = serde_json::from_slice(&fs::read(fixtures.join("oracle.json"))?)?;
    let p = Provider::open(dir, key(0))?;
    // This direct component probe supplies the explicit post-host-restore callback.
    // Integrated measurements supply it only after the genuine consensus WAL has replayed.
    p.consensus_ready()?;
    ensure!(
        Provider::open(dir, key(0)).is_err(),
        "concurrent access admitted"
    );
    if part == "first" {
        ensure!(p.proposal(1, key(0))?.is_none(), "withheld body admitted");
        fs::write(dir.join("inbox/1.json"), b"[]")?;
        ensure!(p.proposal(1, key(0))?.is_none(), "corrupted body admitted");
        for n in 1..=6 {
            fs::copy(
                fixtures.join(format!("bodies/{n}.json")),
                dir.join("inbox").join(format!("{n}.json")),
            )?;
        }
        let body = p.proposal(1, key(0))?.context("missing first body")?;
        ensure!(
            p.admit(1, key(1), key(0), b"[]", None).is_err(),
            "wrong signed carrier accepted"
        );
        for n in 1..=3u8 {
            let b = p
                .proposal(n as u64, key(n - 1))?
                .context("proposal unavailable")?;
            if n == 3 {
                let mut bad = b.anchor.unwrap();
                bad.state_root = [1; 32];
                ensure!(
                    p.admit(3, key(3), key(2), &b.bytes, Some(&bad)).is_err(),
                    "wrong deferred root accepted"
                );
            }
            ensure!(
                p.admit(n as u64, key(n), key(n - 1), &b.bytes, b.anchor.as_ref())?
                    == h(&oracle[n as usize]["block_id"]),
                "normalized ID"
            );
            p.vote_dispatch(key(n))?;
        }
        p.admit(1, key(99), key(0), &body.bytes, None)?;
        ensure!(p.proposal(4, key(155))?.is_none(), "unknown parent");
        ensure!(
            p.proposal(4, key(3))?.is_none(),
            "exceeded three outstanding executions"
        );
        // Exit after one committed handoff while later admissions remain durable.
        let c = wait_result(&p, key(1), 1)?;
        ensure!(
            c.state_root == h(&oracle[1]["state_root"]) && p.result(key(99), 1, false) == Some(c),
            "directed state"
        );
        p.finalize(key(1))?;
        ensure!(
            p.finalize(key(99)).is_err() && p.result(key(99), 1, true).is_none(),
            "finalized competing branch"
        );
        ensure!(
            p.has_block(key(1), 1, true) && p.finalized_height() == 1,
            "missing durable order"
        );
        return Ok(());
    }
    ensure!(
        p.finalized_height() == 1 && p.executed_finalized_height() == 1,
        "lost finalized height"
    );
    for n in 1..=6u8 {
        let b = p
            .proposal(n as u64, key(n - 1))?
            .context("recovery proposal unavailable")?;
        ensure!(
            b.id == h(&oracle[n as usize]["block_id"]),
            "normalized recovery ID"
        );
        p.admit(n as u64, key(n), key(n - 1), &b.bytes, b.anchor.as_ref())?;
        let c = wait_result(&p, key(n), n as u64)?;
        ensure!(
            c.state_root == h(&oracle[n as usize]["state_root"])
                && c.receipts_root == h(&oracle[n as usize]["receipts_root"]),
            "per-prefix oracle mismatch"
        );
        p.finalize(key(n))?;
    }
    ensure!(
        p.result(key(99), 1, true).is_none() && p.result(key(99), 1, false).is_some(),
        "lost branch discrimination"
    );
    Ok(())
}
fn main() -> Result<()> {
    let args: Vec<_> = env::args_os().collect();
    ensure!(
        args.len() == 4,
        "check FIXTURE NEW_OUTPUT parent|first|restore"
    );
    let fixture = Path::new(&args[1]);
    let dir = Path::new(&args[2]);
    let action = args[3].to_str().unwrap();
    if action != "parent" {
        return phase(dir, fixture, action);
    }
    fs::create_dir(dir)?;
    fs::create_dir(dir.join("inbox"))?;
    fs::copy(fixture.join("manifest.json"), dir.join("manifest.json"))?;
    let exe = env::current_exe()?;
    ensure!(
        Command::new(&exe)
            .arg(fixture)
            .arg(dir)
            .arg("first")
            .env("CLOB_APP_MODE", "overlap")
            .env("CLOB_EXEC_DELAY_US", "250000")
            .status()?
            .success(),
        "initial child failed"
    );
    // Offline reconstruction from already admitted payloads, even if input files are unavailable.
    for n in 1..=3 {
        fs::remove_file(dir.join("inbox").join(format!("{n}.json")))?;
    }
    let mut journal = OpenOptions::new()
        .append(true)
        .open(dir.join("native.wal"))?;
    journal.write_all(&[0, 0])?;
    journal.sync_data()?;
    drop(journal);
    ensure!(
        Command::new(&exe)
            .arg(fixture)
            .arg(dir)
            .arg("restore")
            .env("CLOB_APP_MODE", "gated")
            .env("CLOB_EXEC_DELAY_US", "0")
            .status()?
            .success(),
        "restart failed"
    );
    let control = dir.join("corrupt-check");
    fs::create_dir(&control)?;
    fs::copy(dir.join("manifest.json"), control.join("manifest.json"))?;
    let mut damaged = fs::read(dir.join("native.wal"))?;
    *damaged.last_mut().context("empty journal")? ^= 1;
    fs::write(control.join("native.wal"), damaged)?;
    let error = Provider::open(&control, key(0))
        .err()
        .context("corrupt complete journal admitted")?;
    ensure!(
        error.to_string().contains("checksum mismatch"),
        "unexpected corruption error: {error}"
    );
    let lines = fs::read_to_string(dir.join("events.jsonl"))?;
    let events = lines
        .lines()
        .map(serde_json::from_str::<Value>)
        .collect::<std::result::Result<Vec<_>, _>>()?;
    let verified = events.iter().filter(|v| v["kind"] == "verified").count();
    ensure!(
        events.iter().any(|e| e["kind"] == "native_ready"
            && e["resumed_jobs"] == 2
            && e["replayed_executions"] == 1),
        "missing pending-work restart"
    );
    ensure!(
        verified == 3
            && events.iter().any(|v| v["kind"] == "vote_dispatch"
                && v["executed_height"].as_u64() < v["height"].as_u64()),
        "event checks"
    );
    let ready: Vec<_> = events
        .iter()
        .filter(|v| v["kind"] == "ready" || v["kind"] == "native_ready")
        .collect();
    ensure!(
        ready.len() == 4
            && ready[0]["kind"] == "native_ready"
            && ready[1]["kind"] == "ready"
            && ready[2]["kind"] == "native_ready"
            && ready[3]["kind"] == "ready",
        "incorrect readiness boundaries"
    );
    let summary = json!({"fixture":fixture,"bounded_outstanding":3,"verified_heights":verified,
    "oracle_prefixes":6,"independent_process_restart":true,"torn_tail_truncated":true,"complete_frame_corruption_rejected":true,
    "branch_finality_gate":true,"bad_anchor_rejected":true,"wrong_signed_body_rejected":true,
    "concurrent_open_rejected":true,"pending_replay":true,"genesis_manifest_sha256":hex::encode({
        use sha2::{Sha256,Digest}; Sha256::digest(fs::read(dir.join("manifest.json"))?)
    })});
    serde_json::to_writer_pretty(File::create(dir.join("checks.json"))?, &summary)?;
    println!("{summary}");
    Ok(())
}
