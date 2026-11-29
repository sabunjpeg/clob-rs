//! A plan borrows its originating world until discarded or executed. Only the
//! core can construct plans or remove a book from the world.
use super::*;
use rayon::ThreadPool;
use rayon::prelude::*;
use std::time::Instant;

type Entry = (u64, MarketCommand);

#[derive(Default)]
struct Queue {
    entries: Vec<Entry>,
    owners: BTreeSet<u64>,
    ids: BTreeSet<u64>,
}

pub struct DisjointPlan<'a> {
    world: &'a mut MultiMarket,
    queues: BTreeMap<usize, Queue>,
}

pub struct PartitionResult {
    pub receipts: Vec<MarketReceipt>,
    pub worker_ns: Vec<u128>,
}

impl MultiMarket {
    /// Every submitter, potentially resting maker and addressed ID is assigned
    /// to at most one active market. Extra conflicts safely cause serial fallback.
    pub fn disjoint_plan(&mut self, batch: &[Entry]) -> Option<DisjointPlan<'_>> {
        let mut owners = BTreeMap::new();
        let mut ids = BTreeMap::new();
        let mut queues = BTreeMap::<usize, Queue>::new();
        for &entry in batch {
            let c = entry.1;
            if owners
                .insert(c.owner(), c.market)
                .is_some_and(|m| m != c.market)
                || ids.insert(c.id(), c.market).is_some_and(|m| m != c.market)
            {
                return None;
            }
            let q = queues.entry(c.market).or_default();
            q.entries.push(entry);
            q.owners.insert(c.owner());
            q.ids.insert(c.id());
        }
        for (&market, q) in queues.iter_mut() {
            for o in self.books[market].orders() {
                if owners.insert(o.owner, market).is_some_and(|m| m != market) {
                    return None;
                }
                q.owners.insert(o.owner);
            }
        }
        Some(DisjointPlan {
            world: self,
            queues,
        })
    }
}

impl DisjointPlan<'_> {
    pub fn into_queues(self) -> Vec<Vec<Entry>> {
        self.queues.into_values().map(|q| q.entries).collect()
    }

    /// Move existing tree nodes as part of their owning book; shared collateral
    /// is partitioned only after the conservative owner check above succeeds.
    pub fn execute(self, pool: &ThreadPool) -> PartitionResult {
        let world = self.world;
        if Arc::strong_count(&world.identity) > 1 {
            world.identity = Arc::new(());
        }
        let mut jobs = Vec::with_capacity(self.queues.len());
        for (market, q) in self.queues {
            let accounts: BTreeMap<_, _> = q
                .owners
                .iter()
                .filter_map(|id| world.accounts.remove(id).map(|a| (*id, a)))
                .collect();
            let used: BTreeSet<_> = q
                .ids
                .iter()
                .copied()
                .filter(|id| world.used.contains(id))
                .collect();
            let book = std::mem::take(&mut world.books[market]);
            jobs.push((market, book, accounts, used, q.entries));
        }
        let results = pool.install(|| {
            jobs.into_par_iter()
                .map(|(market, mut book, mut accounts, mut used, entries)| {
                    let start = Instant::now();
                    let receipts = entries
                        .into_iter()
                        .map(|(pos, c)| execute(&mut book, &mut accounts, &mut used, pos, c))
                        .collect::<Vec<_>>();
                    (
                        market,
                        book,
                        accounts,
                        used,
                        receipts,
                        rayon::current_thread_index().expect("pool worker"),
                        start.elapsed().as_nanos(),
                    )
                })
                .collect::<Vec<_>>()
        });
        let mut receipts = Vec::new();
        let mut worker_ns = vec![0; pool.current_num_threads()];
        for (market, book, accounts, used, rows, worker, ns) in results {
            world.books[market] = book;
            world.accounts.extend(accounts);
            world.used.extend(used);
            receipts.extend(rows);
            worker_ns[worker] += ns;
        }
        receipts.sort_unstable_by_key(|r| r.receipt.position);
        PartitionResult {
            receipts,
            worker_ns,
        }
    }
}
