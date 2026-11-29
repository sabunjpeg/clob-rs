//! An independent publisher supplies blocks to one in-memory execution consumer.
use super::schedule::{self, Entry, Stats};
use clob_rs_core::market::{MarketReceipt, MultiMarket};
use rayon::ThreadPool;
use serde::Serialize;
use std::sync::mpsc;
use std::time::{Duration, Instant};

#[derive(Serialize)]
pub struct Event {
    pub commands: usize,
    pub scheduled_ns: u64,
    pub submitted_ns: u128,
    pub service_start_ns: u128,
    pub completed_ns: u128,
}

#[derive(Serialize)]
pub struct Window {
    pub offered_commands_per_s: u64,
    pub horizon_ns: u64,
    pub events: Vec<Event>,
}

fn deadline(commands: u64, rate: u64) -> Result<u64, &'static str> {
    if rate == 0 {
        return Err("offered rate must be positive");
    }
    (u128::from(commands) * 1_000_000_000 / u128::from(rate))
        .try_into()
        .map_err(|_| "trace horizon exceeds u64 ns")
}

pub fn run(
    world: &mut MultiMarket,
    batches: &[Vec<Entry>],
    method: &str,
    pool: &ThreadPool,
    rate: u64,
    stats: &mut Stats,
    receipts: &mut Vec<MarketReceipt>,
) -> Result<Window, &'static str> {
    let mut prefix = 0u64;
    let mut offsets = Vec::with_capacity(batches.len());
    for batch in batches {
        offsets.push(deadline(prefix, rate)?);
        prefix = prefix
            .checked_add(batch.len() as u64)
            .ok_or("trace length overflow")?;
    }
    let horizon_ns = deadline(prefix, rate)?;
    if horizon_ns < 4 {
        return Err("offered horizon too short");
    }
    let (sender, receiver) = mpsc::channel();
    let t0 = Instant::now() + Duration::from_millis(10);
    let mut events = Vec::with_capacity(batches.len());
    std::thread::scope(|scope| {
        scope.spawn(move || {
            for (i, scheduled_ns) in offsets.into_iter().enumerate() {
                let target = t0 + Duration::from_nanos(scheduled_ns);
                std::thread::sleep(target.saturating_duration_since(Instant::now()));
                let submitted_ns = t0.elapsed().as_nanos();
                sender
                    .send((i, scheduled_ns, submitted_ns))
                    .expect("consumer available");
            }
        });
        for (index, scheduled_ns, submitted_ns) in receiver {
            let b = &batches[index];
            let service_start_ns = t0.elapsed().as_nanos();
            receipts.extend(schedule::block(world, b, method, pool, stats));
            let completed_ns = t0.elapsed().as_nanos();
            events.push(Event {
                commands: b.len(),
                scheduled_ns,
                submitted_ns,
                service_start_ns,
                completed_ns,
            });
        }
    });
    Ok(Window {
        offered_commands_per_s: rate,
        horizon_ns,
        events,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn deadlines_follow_prefix_instead_of_service_time() {
        assert_eq!(deadline(64, 4000), Ok(16_000_000));
        assert_eq!(deadline(96, 4000), Ok(24_000_000));
        assert!(deadline(0, 0).is_err());
        assert!(deadline(u64::MAX, 1).is_err());
    }
}
