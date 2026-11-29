//! One producer with absolute deadlines, one ordered execution worker, a lossless queue.
use super::{Exchange, Result, Trace, keys};
use clob_rs_core::{Outcome, Receipt, canonical_bytes, digest_bytes};
use serde_json::{Value, json};
use std::{
    sync::mpsc,
    thread,
    time::{Duration, Instant},
};

fn elapsed(origin: Instant) -> u64 {
    u64::try_from(origin.elapsed().as_nanos()).expect("elapsed exceeds u64 nanoseconds")
}

fn wait_for(deadline: Instant) {
    // Leave a short final interval for scheduler jitter. This thread never waits for a receipt.
    while let Some(left) = deadline.checked_duration_since(Instant::now()) {
        if left > Duration::from_micros(100) {
            thread::sleep(left - Duration::from_micros(50));
        } else {
            std::hint::spin_loop();
        }
    }
}

struct Service {
    scheduled: u64,
    submitted: u64,
    started: u64,
    finished: u64,
    commands: usize,
}

pub fn run(trace: &Trace, code: &[u8], method: &str, rate: u64) -> Result<Value> {
    if cfg!(debug_assertions) || rate == 0 {
        return Err("load requires a release build and positive commands/s".into());
    }
    if trace.batches.is_empty() || trace.batches.iter().any(Vec::is_empty) {
        return Err("load requires nonempty batches".into());
    }
    let mut native = trace.initial_engine()?;
    let mut evm = match method {
        "native" => None,
        "evm" => {
            let mut exchange = Exchange::deploy(code)?;
            exchange.initialize(trace)?;
            let genesis_ids = trace.initial_orders.iter().map(|p| p.id).collect();
            if exchange.snapshot(trace, &genesis_ids)? != native.snapshot() {
                return Err("EVM load genesis mismatch".into());
            }
            Some(exchange)
        }
        _ => return Err("load method must be native or evm".into()),
    };
    let mut schedule = Vec::with_capacity(trace.batches.len());
    let mut command_count = 0_u64;
    let offset = |n: u64| {
        u64::try_from(u128::from(n) * 1_000_000_000 / u128::from(rate))
            .map_err(|_| "arrival duration exceeds timestamp range")
    };
    for batch in &trace.batches {
        schedule.push(offset(command_count)?);
        command_count += batch.len() as u64;
    }
    let horizon = offset(command_count)?;
    let mut samples = Vec::with_capacity(schedule.len());
    let mut receipts: Vec<Receipt> = Vec::with_capacity(command_count as usize);
    let mut total_gas = 0;
    thread::scope(|scope| -> Result<()> {
        let (send, recv) = mpsc::channel();
        let (barrier_send, barrier_recv) = mpsc::sync_channel(0);
        let producer = scope.spawn(move || -> Result<()> {
            let origin: Instant = barrier_recv.recv().map_err(|_| "worker disconnected")?;
            for (i, scheduled) in schedule.into_iter().enumerate() {
                wait_for(origin + Duration::from_nanos(scheduled));
                let submitted = elapsed(origin);
                send.send((i, scheduled, submitted))
                    .map_err(|_| "worker disconnected")?;
            }
            Ok(())
        });
        let origin = Instant::now() + Duration::from_millis(20);
        barrier_send
            .send(origin)
            .map_err(|_| "producer disconnected")?;
        for (i, scheduled, submitted) in recv.iter() {
            let started = elapsed(origin);
            let batch = &trace.batches[i];
            match &mut evm {
                Some(e) => {
                    for &cmd in batch {
                        let (r, gas) = e.execute(receipts.len() as u64, cmd)?;
                        total_gas += gas;
                        receipts.push(r);
                    }
                }
                None => {
                    for &cmd in batch {
                        receipts.push(native.execute(receipts.len() as u64, cmd));
                    }
                }
            }
            samples.push(Service {
                scheduled,
                submitted,
                started,
                finished: elapsed(origin),
                commands: batch.len(),
            });
        }
        producer.join().map_err(|_| "producer panicked")?
    })?;
    if receipts.len() != command_count as usize {
        return Err("incomplete drain".into());
    }
    // All projections and independent native replay occur after the last completion.
    let final_state = if let Some(e) = &mut evm {
        e.snapshot(trace, &keys(trace))?
    } else {
        native.verify()?;
        native.snapshot()
    };
    let (oracle, expected_receipts) = trace.replay()?;
    if expected_receipts != receipts || oracle.snapshot() != final_state {
        return Err("load replay differs from native reference".into());
    }
    let mut prefix = Vec::with_capacity(samples.len() + 1);
    prefix.push(0);
    for b in &samples {
        prefix.push(prefix.last().unwrap() + b.commands);
    }
    let mut observations = Vec::with_capacity(samples.len());
    for s in &samples {
        // Timestamps can coincide. At each instant count all events with timestamp <= instant.
        let waiting = |ns| {
            let admitted = samples.partition_point(|b| b.submitted <= ns);
            let started = samples.partition_point(|b| b.started <= ns);
            prefix[admitted] - prefix[started]
        };
        let scheduled = samples.partition_point(|b| b.scheduled <= s.finished);
        let completed = samples.partition_point(|b| b.finished <= s.finished);
        observations.push([
            s.commands as u64,
            s.scheduled,
            s.submitted,
            s.started,
            s.finished,
            waiting(s.submitted) as u64,
            waiting(s.started) as u64,
            waiting(s.finished) as u64,
            (prefix[scheduled] - prefix[completed]) as u64,
        ]);
    }
    let by_horizon = samples.partition_point(|s| s.finished <= horizon);
    let admitted_by_horizon = samples.partition_point(|s| s.submitted <= horizon);
    let last = samples.last().ok_or("missing samples")?;
    let rejects = receipts
        .iter()
        .filter(|r| matches!(r.outcome, Outcome::Rejected(_)))
        .count();
    let cancels = receipts
        .iter()
        .filter(|r| matches!(r.outcome, Outcome::Cancelled))
        .count();
    let fills: usize = receipts
        .iter()
        .filter_map(|r| match &r.outcome {
            Outcome::Placed { fills, .. } => Some(fills.len()),
            _ => None,
        })
        .sum();
    Ok(json!({
        "status":"complete","method":method,"offered_commands_per_s":rate,"seed":trace.seed,
        "commands":command_count,"rejected":rejects,"successful_cancels":cancels,
        "accepted_placements":receipts.len()-rejects-cancels,"fills":fills,
        "gas_used":evm.map(|_|total_gas),"arrival_horizon_ns":horizon,
        "admitted_by_horizon":prefix[admitted_by_horizon],"completed_by_horizon":prefix[by_horizon],
        "completed_after_horizon":receipts.len()-prefix[by_horizon],
        "last_completed_ns":last.finished,"drain_ns":last.finished.saturating_sub(horizon),
        "samples_columns":["commands","scheduled_ns","submitted_ns","started_ns","finished_ns",
            "waiting_at_submission_commands","waiting_at_start_commands","waiting_at_completion_commands",
            "scheduled_unfinished_at_completion_commands"],
        "samples":observations,"initial_state_sha256":trace.initial_state_sha256,
        "final_state_sha256":digest_bytes(&canonical_bytes(&final_state)),
        "receipts_sha256":digest_bytes(&canonical_bytes(&receipts))
    }))
}
