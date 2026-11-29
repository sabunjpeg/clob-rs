mod environment;
mod metrics;

use clob_rs_core::{Command, Engine, Receipt, canonical_bytes, digest_bytes};
use clob_rs_workload::{Profile, Trace, generate};
use metrics::Counts;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    env,
    error::Error,
    fs,
    path::Path,
    time::{Instant, SystemTime, UNIX_EPOCH},
};

type Result<T> = std::result::Result<T, Box<dyn Error>>;

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Config {
    seeds: Vec<u64>,
    warmups: usize,
    repetitions: usize,
    profile: Profile,
}

#[derive(Serialize)]
struct Observation {
    repetition: usize,
    elapsed_ns: u128,
    attempted_commands_per_second: f64,
    accepted_commands_per_second: f64,
    counts: Counts,
    initial_resting_orders: usize,
    final_resting_orders: usize,
    final_state_sha256: String,
    receipts_sha256: String,
    post_run_invariants_passed: bool,
}

fn execute(engine: &mut Engine, commands: &[Command], receipts: &mut Vec<Receipt>) {
    for (position, &command) in commands.iter().enumerate() {
        receipts.push(engine.execute(position as u64, command));
    }
}

fn fingerprints(engine: &Engine, receipts: &[Receipt]) -> (String, String) {
    (
        digest_bytes(&canonical_bytes(&engine.snapshot())),
        digest_bytes(&canonical_bytes(receipts)),
    )
}

fn run_seed(config: &Config, seed: u64, dir: &Path) -> Result<Value> {
    let trace = generate(&config.profile, seed)?;
    let trace_bytes = canonical_bytes(&trace);
    let trace_name = format!("trace-{seed}.json");
    fs::write(dir.join(&trace_name), &trace_bytes)?;
    let initial = trace.initial_engine()?;
    let commands: Vec<_> = trace.commands().collect();
    if commands.len() != config.profile.operations {
        return Err("incomplete generated trace".into());
    }

    let mut expected = None;
    for _ in 0..config.warmups {
        let mut engine = initial.clone();
        let mut receipts = Vec::with_capacity(commands.len());
        execute(&mut engine, &commands, &mut receipts);
        engine.verify()?;
        let digests = fingerprints(&engine, &receipts);
        if expected.as_ref().is_some_and(|old| old != &digests) {
            return Err("warm-up replay disagreement".into());
        }
        expected = Some(digests);
    }

    let mut runs = Vec::new();
    for repetition in 1..=config.repetitions {
        let mut engine = initial.clone();
        let mut receipts = Vec::with_capacity(commands.len());
        let start = Instant::now();
        execute(&mut engine, &commands, &mut receipts);
        let elapsed = start.elapsed();
        if elapsed.is_zero() {
            return Err("elapsed interval below clock resolution".into());
        }
        engine.verify()?;
        let digests = fingerprints(&engine, &receipts);
        if Some(&digests) != expected.as_ref() {
            return Err("measured replay differs from warm-up".into());
        }
        let counts = Counts::from_receipts(&commands, &receipts)?;
        runs.push(Observation {
            repetition,
            elapsed_ns: elapsed.as_nanos(),
            attempted_commands_per_second: counts.attempted_commands as f64 / elapsed.as_secs_f64(),
            accepted_commands_per_second: counts.successful_commands as f64 / elapsed.as_secs_f64(),
            counts,
            initial_resting_orders: initial.orders().len(),
            final_resting_orders: engine.orders().len(),
            final_state_sha256: digests.0,
            receipts_sha256: digests.1,
            post_run_invariants_passed: true,
        });
    }
    let total_ns: u128 = runs.iter().map(|r| r.elapsed_ns).sum();
    let total_attempted: u128 = runs
        .iter()
        .map(|r| r.counts.attempted_commands as u128)
        .sum();
    let total_successful: u128 = runs
        .iter()
        .map(|r| r.counts.successful_commands as u128)
        .sum();
    Ok(json!({
        "seed": seed, "trace": trace_name, "trace_sha256": digest_bytes(&trace_bytes),
        "initial_state_sha256": trace.initial_state_sha256, "policy": trace.policy,
        "untimed_warmups": config.warmups, "runs": runs,
        "summary": {"measured_repetitions": runs.len(), "total_elapsed_ns": total_ns,
            "pooled_attempted_commands_per_second": total_attempted as f64 * 1e9 / total_ns as f64,
            "pooled_accepted_commands_per_second": total_successful as f64 * 1e9 / total_ns as f64}
    }))
}

fn benchmark(config_path: &str) -> Result<()> {
    if cfg!(debug_assertions) {
        return Err("use cargo run --release for benchmarks".into());
    }
    let config: Config = serde_json::from_slice(&fs::read(config_path)?)?;
    if config.warmups == 0 || config.repetitions == 0 || config.seeds.is_empty() {
        return Err("at least one seed, warm-up and measured repetition required".into());
    }
    if config
        .seeds
        .iter()
        .collect::<std::collections::BTreeSet<_>>()
        .len()
        != config.seeds.len()
    {
        return Err("duplicate seeds".into());
    }
    let stamp = SystemTime::now().duration_since(UNIX_EPOCH)?.as_nanos();
    let dir = Path::new("results/runs").join(format!("{stamp}-{}", std::process::id()));
    fs::create_dir_all(&dir)?;
    let status = dir.join("status.json");
    fs::write(&status, r#"{"status":"incomplete"}"#)?;
    eprintln!("Run directory: {}", dir.display());
    let environment = environment::metadata();
    let mut observations = Vec::new();
    for &seed in &config.seeds {
        match run_seed(&config, seed, &dir) {
            Ok(data) => observations.push(data),
            Err(error) => {
                fs::write(
                    status,
                    serde_json::to_vec(
                        &json!({"status":"failed","seed":seed,"error":error.to_string()}),
                    )?,
                )?;
                return Err(error);
            }
        }
    }
    let report = json!({"format_version":1, "status":"complete", "config":config, "environment":environment,
        "command":["cargo","run","--release","--locked","-p","clob-rs-bench","--","--config",config_path],
        "measurement":"sequential in-memory execute + ordered receipt collection; preallocated outer receipt vector; includes engine/fill allocations; no per-operation clock",
        "latency_samples":0, "seeds":observations});
    fs::write(dir.join("run.json"), serde_json::to_vec_pretty(&report)?)?;
    fs::write(status, r#"{"status":"complete"}"#)?;
    println!("Saved {}", dir.join("run.json").display());
    Ok(())
}

fn main() -> Result<()> {
    let args = env::args().skip(1).collect::<Vec<_>>();
    match args.as_slice() {
        [flag, path] if flag == "--config" => benchmark(path),
        [flag, path] if flag == "--replay" => {
            let bytes = fs::read(path)?;
            let trace: Trace = serde_json::from_slice(&bytes)?;
            let (engine, receipts) = trace.replay()?;
            let (state, ordered_receipts) = fingerprints(&engine, &receipts);
            let counts = Counts::from_receipts(&trace.commands().collect::<Vec<_>>(), &receipts)?;
            println!(
                "{}",
                json!({"trace_sha256":digest_bytes(&bytes), "initial_state_sha256":trace.initial_state_sha256,
                "final_state_sha256":state, "receipts_sha256":ordered_receipts, "counts":counts, "final_resting_orders":engine.orders().len(), "invariants_passed":true})
            );
            Ok(())
        }
        _ => Err("usage: clob-rs-bench --config CONFIG.json | --replay TRACE.json".into()),
    }
}
