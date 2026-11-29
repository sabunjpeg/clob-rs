mod exchange;
mod load;
use clob_rs_core::{
    Command, Engine, Funding, Outcome, Place, Receipt, Side, Tif, canonical_bytes, canonicalize,
    digest_bytes,
};
use clob_rs_workload::Trace;
use cpu_time::ProcessTime;
use exchange::{Exchange, creation_code, id};
use serde_json::{Value, json};
use std::{collections::BTreeSet, env, fs, time::Instant};

type Result<T> = std::result::Result<T, String>;

fn seeded_edges(seed: u64) -> Result<Trace> {
    let funding = vec![
        Funding {
            owner: 0,
            base: 20,
            quote: 100,
        },
        Funding {
            owner: 1,
            base: 25,
            quote: 100,
        },
    ];
    let init = Engine::new(&funding)?;
    let mut s = seed;
    let mut next = || {
        s = s.wrapping_mul(6364136223846793005).wrapping_add(1);
        s >> 32
    };
    let mut batches = Vec::new();
    for _ in 0..30 {
        let mut batch = Vec::new();
        for _ in 0..4 {
            let id = next() % 50;
            let owner = next() % 3;
            batch.push(if next().is_multiple_of(4) {
                Command::Cancel { id, owner }
            } else {
                let price = match next() % 11 {
                    0 => u64::MAX,
                    n => n - 1,
                };
                Command::Place(Place {
                    id,
                    owner,
                    side: if next().is_multiple_of(2) {
                        Side::Buy
                    } else {
                        Side::Sell
                    },
                    price,
                    quantity: next() % 9,
                    tif: if next().is_multiple_of(2) {
                        Tif::Gtc
                    } else {
                        Tif::Ioc
                    },
                })
            });
        }
        canonicalize(&mut batch);
        batches.push(batch);
    }
    Ok(Trace {
        version: 1,
        policy: "stable-cancels-first/v1".into(),
        seed,
        funding,
        initial_orders: vec![],
        initial_state_sha256: digest_bytes(&canonical_bytes(&init.snapshot())),
        batches,
    })
}

fn keys(trace: &Trace) -> BTreeSet<u64> {
    trace
        .initial_orders
        .iter()
        .map(|p| p.id)
        .chain(trace.commands().map(id))
        .collect()
}

fn verify(trace: &Trace, code: &[u8], stepwise: bool) -> Result<Value> {
    let mut native = trace.initial_engine()?;
    let mut evm = Exchange::deploy(code)?;
    evm.initialize(trace)?;
    let ids = keys(trace);
    if native.snapshot() != evm.snapshot(trace, &ids)? {
        return Err("initial snapshot mismatch".into());
    }
    let mut receipts = Vec::new();
    let mut gas = 0;
    let mut counts = [0_u64; 4];
    let mut rejections = std::collections::BTreeMap::new();
    for (i, cmd) in trace.commands().enumerate() {
        let r = native.execute(i as u64, cmd);
        let (other, used) = evm.execute(i as u64, cmd)?;
        if r != other {
            return Err(format!(
                "receipt mismatch at {i} for {cmd:?}: native {r:?} evm {other:?}"
            ));
        }
        gas += used;
        match &r.outcome {
            Outcome::Rejected(reason) => {
                counts[0] += 1;
                *rejections.entry(format!("{reason:?}")).or_insert(0_u64) += 1;
            }
            Outcome::Cancelled => counts[1] += 1,
            Outcome::Placed { fills, .. } => {
                counts[2] += 1;
                counts[3] += fills.len() as u64;
            }
        }
        receipts.push(r);
        if stepwise && native.snapshot() != evm.snapshot(trace, &ids)? {
            return Err(format!("snapshot mismatch at {i}"));
        }
    }
    native.verify()?;
    let final_state = evm.snapshot(trace, &ids)?;
    if native.snapshot() != final_state {
        return Err("final snapshot mismatch".into());
    }
    Ok(
        json!({"seed":trace.seed, "commands":receipts.len(), "gas_used":gas, "rejected":counts[0],
        "rejection_reasons":rejections, "successful_cancels":counts[1], "accepted_placements":counts[2], "fills":counts[3], "stepwise_states":stepwise,
        "initial_state_sha256":trace.initial_state_sha256, "final_state_sha256":digest_bytes(&canonical_bytes(&final_state)),
        "receipts_sha256":digest_bytes(&canonical_bytes(&receipts))}),
    )
}

fn timed(trace: &Trace, code: &[u8], method: &str) -> Result<Value> {
    if cfg!(debug_assertions) {
        return Err("use a release build for measurements".into());
    }
    let mut native = trace.initial_engine()?;
    let ids = keys(trace);
    let mut evm = if method == "evm" {
        let mut e = Exchange::deploy(code)?;
        e.initialize(trace)?;
        let genesis_ids = trace.initial_orders.iter().map(|p| p.id).collect();
        if e.snapshot(trace, &genesis_ids)? != native.snapshot() {
            return Err("EVM genesis mismatch".into());
        }
        Some(e)
    } else {
        None
    };
    let mut receipts: Vec<Receipt> = Vec::with_capacity(trace.commands().count());
    let mut batches_ns = Vec::with_capacity(trace.batches.len());
    let mut total_gas = 0_u64;
    let cpu_start = ProcessTime::now();
    let start = Instant::now();
    for batch in &trace.batches {
        let batch_start = Instant::now();
        // Dispatch once per declared batch. Both methods retain the same receipt type.
        match &mut evm {
            Some(e) => {
                for &command in batch {
                    let (receipt, gas) = e.execute(receipts.len() as u64, command)?;
                    total_gas += gas;
                    receipts.push(receipt);
                }
            }
            None => {
                for &command in batch {
                    receipts.push(native.execute(receipts.len() as u64, command));
                }
            }
        }
        batches_ns.push(batch_start.elapsed().as_nanos());
    }
    let elapsed_ns = start.elapsed().as_nanos();
    let cpu_ns = cpu_start.elapsed().as_nanos();
    let vm_hwm = fs::read_to_string("/proc/self/status").map_err(|e| e.to_string())?;
    let peak_rss_kib: u64 = vm_hwm
        .lines()
        .find_map(|l| l.strip_prefix("VmHWM:"))
        .and_then(|s| s.split_whitespace().next())
        .ok_or("missing VmHWM")?
        .parse()
        .map_err(|_| "invalid VmHWM")?;
    let final_state = match &mut evm {
        Some(e) => e.snapshot(trace, &ids)?,
        None => {
            native.verify()?;
            native.snapshot()
        }
    };
    let mut counts = [0_u64; 4];
    let mut filled_lots = 0_u128;
    for r in &receipts {
        match &r.outcome {
            Outcome::Rejected(_) => counts[0] += 1,
            Outcome::Cancelled => counts[1] += 1,
            Outcome::Placed { fills, .. } => {
                counts[2] += 1;
                counts[3] += fills.len() as u64;
                filled_lots += fills.iter().map(|f| u128::from(f.quantity)).sum::<u128>();
            }
        }
    }
    Ok(
        json!({"method":method, "seed":trace.seed,"commands":receipts.len(), "gas_used":evm.as_ref().map(|_| total_gas),
        "elapsed_ns":elapsed_ns,"batches_ns":batches_ns,"cpu_ns":cpu_ns,"peak_rss_kib":peak_rss_kib,
        "rejected":counts[0],"successful_cancels":counts[1],"accepted_placements":counts[2],"fills":counts[3],"filled_lots":filled_lots,
        "initial_state_sha256":trace.initial_state_sha256, "final_state_sha256":digest_bytes(&canonical_bytes(&final_state)),
        "receipts_sha256":digest_bytes(&canonical_bytes(&receipts))}),
    )
}

fn run() -> Result<Value> {
    let args: Vec<_> = env::args().skip(1).collect();
    match args.as_slice() {
        [op, compiled, file, rest @ ..] => {
            let compiled = serde_json::from_slice(&fs::read(compiled).map_err(|e| e.to_string())?)
                .map_err(|e| e.to_string())?;
            let code = creation_code(&compiled)?;
            let bytes = fs::read(file).map_err(|e| e.to_string())?;
            let trace: Trace = serde_json::from_slice(&bytes).map_err(|e| e.to_string())?;
            if canonical_bytes(&trace) != bytes {
                return Err("input differs from v1 canonical trace bytes".into());
            }
            let mut value = match (op.as_str(), rest) {
                ("verify", []) => verify(&trace, &code, trace.commands().count() <= 200)?,
                ("native" | "evm", []) => timed(&trace, &code, op)?,
                ("load", [method, rate]) => load::run(
                    &trace,
                    &code,
                    method,
                    rate.parse().map_err(|_| "invalid offered rate")?,
                )?,
                _ => return Err("unknown operation".into()),
            };
            value["trace_sha256"] = json!(digest_bytes(&bytes));
            value["init_code_sha256"] = json!(digest_bytes(&code));
            Ok(value)
        }
        _ => Err("usage: clob-evm edges SEED | {verify|native|evm} COMPILED TRACE".into()),
    }
}

fn main() -> Result<()> {
    use std::io::Write;
    let args: Vec<_> = env::args().skip(1).collect();
    if let [op, seed] = args.as_slice()
        && op == "edges"
    {
        let trace = seeded_edges(seed.parse().map_err(|_| "invalid seed")?)?;
        return std::io::stdout()
            .write_all(&canonical_bytes(&trace))
            .map_err(|e| e.to_string());
    }
    if let [op, count, seed] = args.as_slice()
        && op == "load-trace"
    {
        use clob_rs_workload::{Mix, Profile, generate};
        let profile = Profile {
            operations: count.parse().map_err(|_| "invalid count")?,
            batch_size: 64,
            initial_book_size: 4096,
            mix_percent: Mix {
                passive: 48,
                cancel: 44,
                aggressive: 8,
            },
        };
        let trace = generate(&profile, seed.parse().map_err(|_| "invalid seed")?)?;
        return std::io::stdout()
            .write_all(&canonical_bytes(&trace))
            .map_err(|e| e.to_string());
    }
    println!(
        "{}",
        serde_json::to_string(&run()?).map_err(|e| e.to_string())?
    );
    Ok(())
}
