#[cfg(feature = "allocation-profile")]
mod allocations;
mod arrival;
mod schedule;
use clob_rs_core::market::{MarketCommand, MarketReceipt, MultiMarket};
use clob_rs_core::{Command, Funding, Outcome, canonical_bytes, digest_bytes};
use rayon::{ThreadPool, ThreadPoolBuilder};
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::error::Error;
use std::time::Instant;

#[derive(Deserialize, Serialize)]
struct Trace {
    version: u8,
    markets: usize,
    seed: u64,
    funding: Vec<Funding>,
    #[serde(default)]
    initial: Vec<MarketCommand>,
    batches: Vec<Vec<MarketCommand>>,
}

impl Trace {
    fn check(&self) -> Result<(), &'static str> {
        if self.version != 2 || self.markets == 0 || self.batches.is_empty() {
            return Err("expected v2 with markets and measured batches");
        }
        if self.batches.iter().any(Vec::is_empty)
            || self
                .batches
                .iter()
                .flatten()
                .chain(self.initial.iter())
                .any(|c| c.market >= self.markets)
        {
            return Err("empty batch or invalid market");
        }
        Ok(())
    }

    fn prepare(&self) -> Result<MultiMarket, &'static str> {
        let mut state = MultiMarket::new(self.markets, &self.funding)?;
        for (i, &c) in self.initial.iter().enumerate() {
            if matches!(
                state.execute(i as u64, c).receipt.outcome,
                Outcome::Rejected(_)
            ) {
                return Err("rejected genesis command");
            }
        }
        state.snapshot().verify()?;
        Ok(state)
    }

    fn ordered(&self) -> Vec<Vec<schedule::Entry>> {
        let mut pos = 0u64;
        self.batches
            .iter()
            .map(|batch| {
                let mut b = batch.clone();
                b.sort_by_key(|c| matches!(c.command, Command::Place(_)));
                b.into_iter()
                    .map(|c| {
                        let p = pos;
                        pos += 1;
                        (p, c)
                    })
                    .collect()
            })
            .collect()
    }
}

#[derive(Default, Serialize)]
struct Counts {
    commands: usize,
    placements: usize,
    cancels: usize,
    rejected: usize,
    fills: usize,
    lots: u128,
}
fn counts(receipts: &[MarketReceipt]) -> Counts {
    let mut counts = Counts {
        commands: receipts.len(),
        ..Counts::default()
    };
    for r in receipts {
        match &r.receipt.outcome {
            Outcome::Placed { fills, .. } => {
                counts.placements += 1;
                counts.fills += fills.len();
                counts.lots += fills.iter().map(|f| u128::from(f.quantity)).sum::<u128>();
            }
            Outcome::Cancelled => counts.cancels += 1,
            Outcome::Rejected(_) => counts.rejected += 1,
        }
    }
    counts
}

fn execute_file(
    trace: &Trace,
    method: &str,
    pool: &ThreadPool,
    measure: bool,
    offered: Option<u64>,
) -> Result<serde_json::Value, Box<dyn Error>> {
    let batches = trace.ordered();
    let mut state = trace.prepare()?;
    let initial_hash = digest_bytes(&canonical_bytes(&state.snapshot()));
    if measure {
        let mut warm = trace.prepare()?;
        let mut ignored = schedule::Stats::default();
        for b in &batches {
            std::hint::black_box(schedule::block(&mut warm, b, method, pool, &mut ignored));
        }
    }
    let mut receipts = Vec::with_capacity(batches.iter().map(Vec::len).sum());
    let mut stats = schedule::Stats::default();
    let mut block_ns = Vec::with_capacity(batches.len());
    #[cfg(feature = "allocation-profile")]
    let prior = allocations::sample();
    let window = if let Some(rate) = offered {
        Some(arrival::run(
            &mut state,
            &batches,
            method,
            pool,
            rate,
            &mut stats,
            &mut receipts,
        )?)
    } else {
        None
    };
    let elapsed_ns = if let Some(w) = &window {
        for event in &w.events {
            block_ns.push(event.completed_ns - event.service_start_ns);
        }
        w.events.last().expect("nonempty trace").completed_ns
    } else {
        let start = Instant::now();
        for b in &batches {
            let t = Instant::now();
            receipts.extend(schedule::block(&mut state, b, method, pool, &mut stats));
            block_ns.push(t.elapsed().as_nanos());
        }
        start.elapsed().as_nanos()
    };
    #[cfg(feature = "allocation-profile")]
    let delta = allocations::sample().difference(prior);
    let snapshot = state.snapshot();
    snapshot.verify()?;
    if !receipts
        .iter()
        .zip(batches.iter().flatten())
        .all(|(r, &(p, c))| {
            r.market == c.market && r.receipt.position == p && r.receipt.id == c.id()
        })
        || receipts.len() != batches.iter().map(Vec::len).sum::<usize>()
    {
        return Err("receipt identity mismatch".into());
    }
    let mut result = json!({
        "seed":trace.seed,"method":method,"workers":pool.current_num_threads(),"initial_state_sha256":initial_hash,
        "state_sha256":digest_bytes(&canonical_bytes(&snapshot)),"receipts_sha256":digest_bytes(&canonical_bytes(&receipts)),
        "elapsed_ns":elapsed_ns,"block_ns":block_ns,"stats":stats,"counts":counts(&receipts)
    });
    #[cfg(feature = "allocation-profile")]
    {
        result["allocation_profile"] = serde_json::to_value(delta)?;
    }
    if let Some(w) = window {
        result["window"] = serde_json::to_value(w)?;
    }
    if !measure {
        result["state"] = serde_json::to_value(snapshot)?;
        result["receipts"] = serde_json::to_value(receipts)?;
    }
    Ok(result)
}

fn main() -> Result<(), Box<dyn Error>> {
    let args: Vec<_> = std::env::args().collect();
    let load = args.get(1).is_some_and(|arg| arg == "load");
    if (load && args.len() != 6)
        || (!load && (args.len() != 5 || !["replay", "measure"].contains(&args[1].as_str())))
    {
        return Err(
            "usage: clob-schedule replay|measure|load TRACE METHOD WORKERS [OFFERED_COMMANDS_PER_SECOND]"
                .into(),
        );
    }
    if args[1] != "replay" && cfg!(debug_assertions) {
        return Err("measure requires a release build".into());
    }
    let workers: usize = args[4].parse()?;
    if workers == 0
        || ![
            "seq",
            "static",
            "occ",
            "dag",
            "dag-empty-hints",
            "static-coarse",
            "static-move",
            "occ-sparse",
            "dag-sparse",
            "dag-inline",
            "adaptive",
        ]
        .contains(&args[3].as_str())
    {
        return Err("unknown method or invalid worker count".into());
    }
    let raw = std::fs::read(&args[2])?;
    let trace: Trace = serde_json::from_slice(&raw)?;
    trace.check()?;
    let pool = ThreadPoolBuilder::new().num_threads(workers).build()?;
    let offered = if load { Some(args[5].parse()?) } else { None };
    let mut result = execute_file(&trace, &args[3], &pool, args[1] != "replay", offered)?;
    result["trace_sha256"] = digest_bytes(&raw).into();
    println!("{}", serde_json::to_string(&result)?);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use clob_rs_core::{Engine, Place};

    #[test]
    fn one_book_projects_to_v1_edge_fixture_after_every_command() {
        #[derive(Deserialize)]
        struct Fixture {
            funding: Vec<Funding>,
            initial_orders: Vec<Place>,
            batches: Vec<Vec<Command>>,
        }
        let f: Fixture = serde_json::from_str(include_str!(
            "../../../crates/clob-rs-workload/tests/fixtures/edge-v1.json"
        ))
        .unwrap();
        let mut old = Engine::new(&f.funding).unwrap();
        let mut new = MultiMarket::new(1, &f.funding).unwrap();
        for (i, c) in f
            .initial_orders
            .into_iter()
            .map(Command::Place)
            .chain(f.batches.into_iter().flatten())
            .enumerate()
        {
            let r = old.execute(i as u64, c);
            assert_eq!(
                new.execute(
                    i as u64,
                    MarketCommand {
                        market: 0,
                        command: c
                    }
                )
                .receipt,
                r
            );
            let a = old.snapshot();
            let b = new.snapshot();
            assert_eq!(a.accounts, b.accounts);
            assert_eq!(a.supply, b.supply);
            assert_eq!(a.used_ids, b.used_ids);
            assert_eq!(a.orders, b.books[0].orders);
            assert_eq!(a.next_sequence, b.books[0].next_sequence);
            b.verify().unwrap();
        }
    }

    #[test]
    fn cancel_first_is_stable_across_books() {
        let trace = Trace {
            version: 2,
            markets: 2,
            seed: 1,
            initial: vec![],
            funding: vec![Funding {
                owner: 1,
                base: 1,
                quote: 1,
            }],
            batches: vec![vec![
                MarketCommand {
                    market: 0,
                    command: Command::Place(Place {
                        id: 4,
                        owner: 1,
                        side: clob_rs_core::Side::Sell,
                        price: 1,
                        quantity: 1,
                        tif: clob_rs_core::Tif::Gtc,
                    }),
                },
                MarketCommand {
                    market: 1,
                    command: Command::Cancel { id: 5, owner: 1 },
                },
                MarketCommand {
                    market: 0,
                    command: Command::Cancel { id: 4, owner: 1 },
                },
            ]],
        };
        let order = trace.ordered();
        assert_eq!(
            order[0]
                .iter()
                .map(|(p, c)| (*p, c.market, c.id()))
                .collect::<Vec<_>>(),
            [(0, 1, 5), (1, 0, 4), (2, 0, 4)]
        );
    }
}
