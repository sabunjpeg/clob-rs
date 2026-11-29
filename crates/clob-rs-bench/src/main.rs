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
    path::{Path, PathBuf},
    time::{Instant, SystemTime, UNIX_EPOCH},
};

type Result<T> = std::result::Result<T, Box<dyn Error>>;

#[derive(Serialize, Deserialize)]
struct Config {
    warmups: usize,
    repetitions: usize,
    #[serde(flatten)]
    input: Input,
}

#[derive(Serialize, Deserialize)]
#[serde(untagged, deny_unknown_fields)]
enum Input {
    Generated { seeds: Vec<u64>, profile: Profile },
    Supplied { trace: PathBuf },
}

#[derive(Serialize)]
struct Observation {
    repetition: usize,
    elapsed_ns: u128,
    verification_ns: u128,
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

#[derive(Serialize)]
struct ArchivedInput {
    trace: String,
    trace_sha256: String,
}

fn archive_input(dir: &Path, trace: String, bytes: &[u8]) -> Result<ArchivedInput> {
    fs::write(dir.join(&trace), bytes)?;
    Ok(ArchivedInput {
        trace,
        trace_sha256: digest_bytes(bytes),
    })
}

fn measure_trace(config: &Config, trace: &Trace, input: &ArchivedInput) -> Result<Value> {
    let setup = Instant::now();
    let initial = trace.initial_engine()?;
    let commands: Vec<_> = trace.commands().collect();
    let setup_ns = setup.elapsed().as_nanos();
    if commands.is_empty() {
        return Err("cannot time a trace without commands".into());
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
        let verification = Instant::now();
        engine.verify()?;
        let digests = fingerprints(&engine, &receipts);
        if Some(&digests) != expected.as_ref() {
            return Err("measured replay differs from warm-up".into());
        }
        let counts = Counts::from_receipts(&commands, &receipts)?;
        runs.push(Observation {
            repetition,
            elapsed_ns: elapsed.as_nanos(),
            verification_ns: verification.elapsed().as_nanos(),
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
        "seed": trace.seed, "trace": input.trace, "trace_sha256": input.trace_sha256,
        "initialization_ns": setup_ns,
        "initial_state_sha256": trace.initial_state_sha256, "policy": trace.policy,
        "untimed_warmups": config.warmups, "runs": runs,
        "summary": {"measured_repetitions": runs.len(), "total_elapsed_ns": total_ns,
            "pooled_attempted_commands_per_second": total_attempted as f64 * 1e9 / total_ns as f64,
            "pooled_accepted_commands_per_second": total_successful as f64 * 1e9 / total_ns as f64}
    }))
}

#[derive(Default)]
struct Progress {
    observations: Vec<Value>,
    active_seed: Option<u64>,
    supplied: Option<ArchivedInput>,
}

fn run_config(
    config: &Config,
    config_path: &Path,
    dir: &Path,
    progress: &mut Progress,
) -> Result<()> {
    if config.warmups == 0 || config.repetitions == 0 {
        return Err("at least one warm-up and measured repetition required".into());
    }
    match &config.input {
        Input::Generated { seeds, profile } => {
            if seeds.is_empty() {
                return Err("at least one seed required".into());
            }
            if seeds
                .iter()
                .collect::<std::collections::BTreeSet<_>>()
                .len()
                != seeds.len()
            {
                return Err("duplicate seeds".into());
            }
            for &seed in seeds {
                progress.active_seed = Some(seed);
                let trace = generate(profile, seed).map_err(|err| format!("seed {seed}: {err}"))?;
                if trace.commands().count() != profile.operations {
                    return Err(format!("incomplete generated trace at seed {seed}").into());
                }
                let input =
                    archive_input(dir, format!("trace-{seed}.json"), &canonical_bytes(&trace))?;
                progress
                    .observations
                    .push(measure_trace(config, &trace, &input)?);
            }
        }
        Input::Supplied { trace: path } => {
            let path = config_path.parent().unwrap_or(Path::new(".")).join(path);
            let bytes = fs::read(&path).map_err(|err| format!("{}: {err}", path.display()))?;
            let input =
                progress
                    .supplied
                    .insert(archive_input(dir, "supplied-input.json".into(), &bytes)?);
            let trace: Trace = serde_json::from_slice(&bytes)?;
            progress.active_seed = Some(trace.seed);
            if bytes != canonical_bytes(&trace) {
                return Err("input differs from v1 canonical trace bytes".into());
            }
            progress
                .observations
                .push(measure_trace(config, &trace, input)?);
        }
    }
    Ok(())
}

fn benchmark(config_path: &str) -> Result<()> {
    if cfg!(debug_assertions) {
        return Err("use cargo run --release for benchmarks".into());
    }
    let stamp = SystemTime::now().duration_since(UNIX_EPOCH)?.as_nanos();
    let run_id = format!("{stamp}-{}", std::process::id());
    let root = Path::new("results/runs");
    fs::create_dir_all(root)?;
    let dir = root.join(&run_id);
    fs::create_dir(&dir)?;
    let status_path = dir.join("status.json");
    fs::write(&status_path, r#"{"status":"incomplete"}"#)?;
    eprintln!("Run directory: {}", dir.display());
    let mut report = json!({
        "format_version":2, "run_id":run_id, "panel":"native-sequential-component",
        "environment":environment::metadata(), "config_path":config_path,
        "argv":env::args().collect::<Vec<_>>(),
        "command":["cargo","run","--release","--locked","-p","clob-rs-bench","--","--config",config_path],
        "measurement":"sequential in-memory execute + ordered receipt collection; preallocated outer receipt vector; includes engine/fill allocations; no per-operation clock",
        "latency_samples":0
    });
    let mut progress = Progress::default();
    let outcome: Result<()> = (|| {
        let config_bytes = fs::read(config_path)?;
        report["config_sha256"] = digest_bytes(&config_bytes).into();
        let config: Config = serde_json::from_slice(&config_bytes)?;
        report["config"] = serde_json::to_value(&config)?;
        run_config(&config, Path::new(config_path), &dir, &mut progress)
    })();
    let mut status = match &outcome {
        Ok(()) => json!({"status":"complete"}),
        Err(error) => json!({"status":"failed", "error":error.to_string()}),
    };
    if outcome.is_err()
        && let Some(seed) = progress.active_seed
    {
        status["seed"] = seed.into();
        report["failed_seed"] = seed.into();
    }
    report["status"] = status["status"].clone();
    if let Some(error) = status.get("error") {
        report["error"] = error.clone();
    }
    if let Some(input) = progress.supplied {
        report["supplied_input"] = serde_json::to_value(input)?;
    }
    report["seeds"] = Value::Array(progress.observations);
    fs::write(dir.join("run.json"), serde_json::to_vec_pretty(&report)?)?;
    let status_tmp = dir.join("status.tmp");
    fs::write(&status_tmp, serde_json::to_vec(&status)?)?;
    fs::rename(status_tmp, status_path)?;
    println!("Saved {}", dir.join("run.json").display());
    outcome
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn config_requires_one_input_and_rejects_unknown_fields() {
        let generated: Value =
            serde_json::from_str(include_str!("../../../experiments/native-smoke.json")).unwrap();
        let supplied: Value =
            serde_json::from_str(include_str!("../../../experiments/edge-replay.json")).unwrap();
        for input in [&generated, &supplied] {
            let parsed: Config = serde_json::from_value(input.clone()).unwrap();
            assert_eq!(serde_json::to_value(parsed).unwrap(), *input);
            let mut unknown = input.clone();
            unknown["misspelled"] = true.into();
            assert!(serde_json::from_value::<Config>(unknown).is_err());
        }
        let mut both = generated;
        both["trace"] = supplied["trace"].clone();
        assert!(serde_json::from_value::<Config>(both).is_err());
    }
}
