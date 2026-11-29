use clob_rs_core::market::{MarketCommand, MarketReceipt, MultiMarket, Resource};
use clob_rs_core::{Command, Side, Tif};
use rayon::ThreadPool;
use rayon::prelude::*;
use serde::Serialize;
use std::collections::{BTreeMap, BTreeSet};
use std::time::Instant;

pub type Entry = (u64, MarketCommand);
type Keys = BTreeSet<Resource>;

#[derive(Default, Serialize)]
pub struct Stats {
    pub planning_ns: u128,
    pub projections: usize,
    pub retries: usize,
    pub projection_worker_ns: Vec<u128>,
    pub projection_worker_tasks: Vec<usize>,
    pub fallback_commands: usize,
    pub graph_levels: usize,
    pub critical_path_max: usize,
    #[cfg(feature = "profile")]
    pub diagnostic: Diagnostics,
}

#[cfg(feature = "profile")]
#[derive(Default, Serialize)]
pub struct Diagnostics {
    pub clone_ns: u128,
    pub ledger_preparation_ns: u128,
    pub execution_and_reads_ns: u128,
    pub delta_extraction_ns: u128,
    pub live_orders_cloned: usize,
    pub consumed_ids_cloned: usize,
    pub projected_accounts: usize,
    pub dispatches: usize,
    pub pool_wall_ns: u128,
    pub busiest_worker_ns: u128,
    pub publication_wall_ns: u128,
}

#[cfg(feature = "profile")]
impl Diagnostics {
    fn add(&mut self, p: &clob_rs_core::market::ProjectionProfile) {
        self.clone_ns += p.clone_ns;
        self.ledger_preparation_ns += p.ledger_preparation_ns;
        self.execution_and_reads_ns += p.execution_and_reads_ns;
        self.delta_extraction_ns += p.delta_extraction_ns;
        self.live_orders_cloned += p.live_orders_cloned;
        self.consumed_ids_cloned += p.consumed_ids_cloned;
        self.projected_accounts += p.projected_accounts;
    }
}

// The input derives specs from verified local state and canonical block contents.
// Stale orders only add false dependencies. Include an earlier GTC even if it may reject.
fn specs(world: &MultiMarket, batch: &[Entry]) -> Vec<Keys> {
    let mut candidates: BTreeMap<usize, BTreeSet<(bool, u64, u64)>> = BTreeMap::new();
    batch
        .iter()
        .map(|&(_, c)| {
            let makers = candidates.entry(c.market).or_insert_with(|| {
                world
                    .orders(c.market)
                    .map(|o| (o.side == Side::Buy, o.price, o.owner))
                    .collect()
            });
            let mut keys = Keys::from([
                Resource::Book(c.market),
                Resource::Account(c.owner()),
                Resource::Id(c.id()),
            ]);
            if let Command::Place(p) = c.command {
                for &(buy, price, owner) in makers.iter() {
                    if (p.side == Side::Buy && !buy && price <= p.price)
                        || (p.side == Side::Sell && buy && price >= p.price)
                    {
                        keys.insert(Resource::Account(owner));
                    }
                }
                if p.tif == Tif::Gtc {
                    makers.insert((p.side == Side::Buy, p.price, p.owner));
                }
            }
            keys
        })
        .collect()
}

fn run_queues(
    world: &mut MultiMarket,
    queues: &[Vec<Entry>],
    pool: &ThreadPool,
    stats: &mut Stats,
) -> Vec<MarketReceipt> {
    #[cfg(feature = "profile")]
    let dispatch_start = Instant::now();
    let pending = pool.install(|| {
        queues
            .par_iter()
            .map(|q| {
                let start = Instant::now();
                let tx = world.project(q[0].1.market, q);
                (
                    tx,
                    rayon::current_thread_index().expect("pool worker"),
                    start.elapsed().as_nanos(),
                )
            })
            .collect::<Vec<_>>()
    });
    #[cfg(feature = "profile")]
    let publication_start = {
        stats.diagnostic.dispatches += 1;
        stats.diagnostic.pool_wall_ns += dispatch_start.elapsed().as_nanos();
        let mut busy = vec![0u128; pool.current_num_threads()];
        for (tx, w, ns) in &pending {
            stats.diagnostic.add(&tx.profile);
            busy[*w] += ns;
        }
        stats.diagnostic.busiest_worker_ns += busy.into_iter().max().unwrap_or(0);
        Instant::now()
    };
    stats.projections += pending.len();
    let mut output = Vec::new();
    stats
        .projection_worker_ns
        .resize(pool.current_num_threads(), 0);
    stats
        .projection_worker_tasks
        .resize(pool.current_num_threads(), 0);
    for ((projection, worker, busy_ns), queue) in pending.into_iter().zip(queues) {
        stats.projection_worker_ns[worker] += busy_ns;
        stats.projection_worker_tasks[worker] += 1;
        let receipts = world.commit(projection).unwrap_or_else(|| {
            stats.retries += queue.len();
            stats.projections += 1;
            let retry = world.project(queue[0].1.market, queue);
            #[cfg(feature = "profile")]
            stats.diagnostic.add(&retry.profile);
            world.commit(retry).expect("fresh projection")
        });
        output.extend(receipts);
    }
    #[cfg(feature = "profile")]
    {
        stats.diagnostic.publication_wall_ns += publication_start.elapsed().as_nanos();
    }
    output
}

fn direct(world: &mut MultiMarket, batch: &[Entry]) -> Vec<MarketReceipt> {
    batch.iter().map(|&(p, c)| world.execute(p, c)).collect()
}

pub fn block(
    world: &mut MultiMarket,
    batch: &[Entry],
    method: &str,
    pool: &ThreadPool,
    stats: &mut Stats,
) -> Vec<MarketReceipt> {
    match method {
        "seq" => direct(world, batch),
        "occ" => {
            let mut output = Vec::with_capacity(batch.len());
            for chunk in batch.chunks(pool.current_num_threads()) {
                let queues: Vec<_> = chunk.iter().map(|&c| vec![c]).collect();
                output.extend(run_queues(world, &queues, pool, stats));
            }
            output
        }
        "static" => {
            let start = Instant::now();
            let mut partitions = BTreeMap::<usize, Vec<Entry>>::new();
            let mut owners = BTreeMap::new();
            let mut shared = false;
            for (&entry, keys) in batch.iter().zip(specs(world, batch)) {
                let market = entry.1.market;
                partitions.entry(market).or_default().push(entry);
                for key in keys {
                    shared |= owners
                        .insert(key, market)
                        .is_some_and(|previous| previous != market);
                }
            }
            stats.planning_ns += start.elapsed().as_nanos();
            if shared {
                stats.fallback_commands += batch.len();
                direct(world, batch)
            } else {
                let queues: Vec<_> = partitions.into_values().collect();
                let mut output = run_queues(world, &queues, pool, stats);
                output.sort_unstable_by_key(|r| r.receipt.position);
                output
            }
        }
        "dag" => dependency_block(world, batch, pool, stats, None),
        "dag-empty-hints" => dependency_block(
            world,
            batch,
            pool,
            stats,
            Some(&vec![Keys::new(); batch.len()]),
        ),
        _ => unreachable!("validated method"),
    }
}

fn dependency_block(
    world: &mut MultiMarket,
    batch: &[Entry],
    pool: &ThreadPool,
    stats: &mut Stats,
    hints: Option<&[Keys]>,
) -> Vec<MarketReceipt> {
    let start = Instant::now();
    let required = specs(world, batch);
    let keys = hints.unwrap_or(&required);
    if keys.len() != required.len()
        || keys
            .iter()
            .zip(&required)
            .any(|(hint, need)| !need.is_subset(hint))
    {
        stats.planning_ns += start.elapsed().as_nanos();
        stats.fallback_commands += batch.len();
        return direct(world, batch);
    }
    let mut next = BTreeMap::<Resource, usize>::new();
    let mut levels = Vec::<Vec<Vec<Entry>>>::new();
    for (&entry, keys) in batch.iter().zip(keys) {
        let level = keys
            .iter()
            .filter_map(|k| next.get(k))
            .copied()
            .max()
            .unwrap_or(0);
        for &k in keys {
            next.insert(k, level + 1);
        }
        if levels.len() == level {
            levels.push(Vec::new());
        }
        levels[level].push(vec![entry]);
    }
    stats.planning_ns += start.elapsed().as_nanos();
    stats.graph_levels += levels.len();
    stats.critical_path_max = stats.critical_path_max.max(levels.len());
    let mut output = Vec::with_capacity(batch.len());
    for queues in levels {
        output.extend(run_queues(world, &queues, pool, stats));
    }
    output.sort_unstable_by_key(|r| r.receipt.position);
    output
}

#[cfg(test)]
mod tests {
    use super::*;
    use clob_rs_core::{Funding, Outcome, Place, Reject};
    use rayon::ThreadPoolBuilder;

    fn order(
        market: usize,
        id: u64,
        owner: u64,
        side: Side,
        price: u64,
        quantity: u64,
    ) -> MarketCommand {
        MarketCommand {
            market,
            command: Command::Place(Place {
                id,
                owner,
                side,
                price,
                quantity,
                tif: Tif::Gtc,
            }),
        }
    }

    fn world() -> MultiMarket {
        MultiMarket::new(
            2,
            &[
                Funding {
                    owner: 1,
                    base: 2,
                    quote: 10,
                },
                Funding {
                    owner: 2,
                    base: 2,
                    quote: 10,
                },
                Funding {
                    owner: 3,
                    base: 2,
                    quote: 0,
                },
            ],
        )
        .unwrap()
    }

    #[test]
    fn cross_book_spend_duplicate_precedence_and_wrong_book_cancel() {
        let pool = ThreadPoolBuilder::new().num_threads(4).build().unwrap();
        let commands = [
            order(0, 1, 1, Side::Buy, 7, 1),
            order(1, 2, 1, Side::Buy, 6, 1),
            order(1, 1, 3, Side::Sell, 1, 1),
            order(1, 1, 99, Side::Sell, 1, 1),
            MarketCommand {
                market: 1,
                command: Command::Cancel { id: 1, owner: 1 },
            },
        ];
        let batch: Vec<_> = commands
            .into_iter()
            .enumerate()
            .map(|(i, c)| (i as u64, c))
            .collect();
        let mut baseline = world();
        let expected = direct(&mut baseline, &batch);
        for (i, reason) in [
            (1, Reject::InsufficientFunds),
            (2, Reject::DuplicateId),
            (3, Reject::UnknownAccount),
            (4, Reject::UnknownOrder),
        ] {
            assert_eq!(expected[i].receipt.outcome, Outcome::Rejected(reason));
        }
        for method in ["static", "occ", "dag", "dag-empty-hints"] {
            let mut state = world();
            let mut stats = Stats::default();
            assert_eq!(
                block(&mut state, &batch, method, &pool, &mut stats),
                expected
            );
            assert_eq!(state.snapshot(), baseline.snapshot());
            state.snapshot().verify().unwrap();
            if method == "occ" {
                assert!(stats.retries > 0)
            }
        }
    }

    #[test]
    fn missing_future_maker_dependency_falls_back_before_publication() {
        let pool = ThreadPoolBuilder::new().num_threads(2).build().unwrap();
        let batch = [
            (0, order(0, 11, 3, Side::Sell, 8, 1)), // new maker provides owner 3's only quote
            (1, order(0, 12, 2, Side::Buy, 8, 1)),
            (2, order(1, 13, 3, Side::Buy, 8, 1)),
        ];
        let mut reference = world();
        let mut hints = specs(&reference, &batch);
        assert!(hints[1].remove(&Resource::Account(3)));
        let expected = direct(&mut reference, &batch);
        assert!(matches!(
            expected[2].receipt.outcome,
            Outcome::Placed { .. }
        ));
        let mut state = world();
        let mut stats = Stats::default();
        assert_eq!(
            dependency_block(&mut state, &batch, &pool, &mut stats, Some(&hints)),
            expected
        );
        assert_eq!(stats.fallback_commands, batch.len());
        assert_eq!(state.snapshot(), reference.snapshot());
    }

    #[test]
    fn projections_are_bound_to_world_and_invalidated_by_direct_transitions() {
        let mut a = world();
        let mut b = world();
        let cmd = order(0, 7, 1, Side::Sell, 5, 1);
        assert!(b.commit(a.project(0, &[(0, cmd)])).is_none());
        let pending = a.project(0, &[(0, cmd)]);
        a.execute(0, order(1, 7, 2, Side::Sell, 5, 1));
        assert!(a.commit(pending).is_none());
    }
}
