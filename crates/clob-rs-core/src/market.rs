//! Multi-book experimental state. Each book runs the existing spot transition.
use crate::{Account, Command, Engine, Funding, Order, Outcome, Receipt, Reject, Side};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

#[derive(Clone, Copy, Debug, Serialize, Deserialize)]
pub struct MarketCommand {
    pub market: usize,
    pub command: Command,
}

impl MarketCommand {
    pub fn owner(self) -> u64 {
        match self.command {
            Command::Place(p) => p.owner,
            Command::Cancel { owner, .. } => owner,
        }
    }

    pub fn id(self) -> u64 {
        match self.command {
            Command::Place(p) => p.id,
            Command::Cancel { id, .. } => id,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct MarketReceipt {
    pub market: usize,
    pub receipt: Receipt,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct BookSnapshot {
    pub next_sequence: u64,
    pub orders: Vec<Order>,
}

#[derive(Debug, PartialEq, Eq, Serialize)]
pub struct MultiSnapshot {
    pub version: u8,
    pub supply: [u64; 2],
    pub accounts: BTreeMap<u64, Account>,
    pub books: Vec<BookSnapshot>,
    pub used_ids: Vec<u64>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Resource {
    Book(usize),
    Account(u64),
    Id(u64),
}

/// One world owns every book and all collateral. A projection can only commit to its origin.
pub struct MultiMarket {
    identity: Arc<()>,
    books: Vec<Engine>,
    accounts: BTreeMap<u64, Account>,
    used: BTreeSet<u64>,
    supply: [u64; 2],
    revision: u64,
    changed: BTreeMap<Resource, u64>,
}

/// Instrumented-build observations for one private projection. Timings are
/// elapsed worker time and can overlap other workers' samples.
#[cfg(feature = "projection-profile")]
#[derive(Default, Serialize)]
pub struct ProjectionProfile {
    pub clone_ns: u128,
    pub ledger_preparation_ns: u128,
    pub execution_and_reads_ns: u128,
    pub delta_extraction_ns: u128,
    pub live_orders_cloned: usize,
    pub consumed_ids_cloned: usize,
    pub projected_accounts: usize,
}

pub struct Projection {
    changed_orders: Option<Vec<u64>>,
    #[cfg(feature = "projection-profile")]
    pub profile: ProjectionProfile,
    origin: Arc<()>,
    revision: u64,
    market: usize,
    book: Engine,
    reads: BTreeSet<Resource>,
    accounts: BTreeMap<u64, Account>,
    consumed: Vec<u64>,
    receipts: Vec<MarketReceipt>,
}

fn execute(
    engine: &mut Engine,
    accounts: &mut BTreeMap<u64, Account>,
    used: &mut BTreeSet<u64>,
    position: u64,
    input: MarketCommand,
) -> MarketReceipt {
    let receipt = if matches!(input.command, Command::Place(_))
        && accounts.contains_key(&input.owner())
        && used.contains(&input.id())
    {
        Receipt {
            position,
            id: input.id(),
            outcome: Outcome::Rejected(Reject::DuplicateId),
        }
    } else {
        std::mem::swap(&mut engine.accounts, accounts);
        let r = engine.execute(position, input.command);
        std::mem::swap(&mut engine.accounts, accounts);
        if matches!(r.outcome, Outcome::Placed { .. }) {
            used.insert(input.id());
        }
        r
    };
    MarketReceipt {
        market: input.market,
        receipt,
    }
}

impl MultiMarket {
    pub fn new(markets: usize, funding: &[Funding]) -> Result<Self, &'static str> {
        if markets == 0 {
            return Err("at least one book is required");
        }
        let genesis = Engine::new(funding)?;
        Ok(Self {
            identity: Arc::new(()),
            books: vec![Engine::default(); markets],
            accounts: genesis.accounts,
            supply: genesis.supply,
            used: BTreeSet::new(),
            revision: 0,
            changed: BTreeMap::new(),
        })
    }

    pub fn orders(&self, market: usize) -> impl Iterator<Item = &Order> {
        self.books[market].orders()
    }

    pub fn snapshot(&self) -> MultiSnapshot {
        MultiSnapshot {
            version: 2,
            supply: self.supply,
            accounts: self.accounts.clone(),
            used_ids: self.used.iter().copied().collect(),
            books: self
                .books
                .iter()
                .map(|b| BookSnapshot {
                    next_sequence: b.next_sequence,
                    orders: b.orders().copied().collect(),
                })
                .collect(),
        }
    }

    /// Direct execution invalidates outstanding projections, including rejected commands.
    pub fn execute(&mut self, position: u64, input: MarketCommand) -> MarketReceipt {
        let r = execute(
            &mut self.books[input.market],
            &mut self.accounts,
            &mut self.used,
            position,
            input,
        );
        // A direct transition is a serialization barrier for any outstanding projections.
        // The fast reference path therefore needs no speculative version bookkeeping.
        if Arc::strong_count(&self.identity) > 1 {
            self.identity = Arc::new(());
        }
        r
    }

    /// Execute one book queue privately. Callers choose positions, never balances or read sets.
    pub fn project(&self, market: usize, commands: &[(u64, MarketCommand)]) -> Projection {
        #[cfg(feature = "projection-profile")]
        let clone_start = std::time::Instant::now();
        let mut book = self.books[market].clone();
        #[cfg(feature = "projection-profile")]
        let mut profile = ProjectionProfile {
            clone_ns: clone_start.elapsed().as_nanos(),
            live_orders_cloned: book.orders.len(),
            consumed_ids_cloned: book.used.len(),
            ..ProjectionProfile::default()
        };
        #[cfg(feature = "projection-profile")]
        let ledger_start = std::time::Instant::now();
        let mut owners: BTreeMap<_, _> = book.orders().map(|o| (o.id, o.owner)).collect();
        let mut accounts = BTreeMap::new();
        let mut reads = BTreeSet::from([Resource::Book(market)]);
        let mut used = BTreeSet::new();
        for owner in owners
            .values()
            .copied()
            .chain(commands.iter().map(|(_, c)| c.owner()))
        {
            if let Some(&balance) = self.accounts.get(&owner) {
                accounts.insert(owner, balance);
            }
        }
        #[cfg(feature = "projection-profile")]
        {
            profile.ledger_preparation_ns = ledger_start.elapsed().as_nanos();
            profile.projected_accounts = accounts.len();
        }
        #[cfg(feature = "projection-profile")]
        let execution_start = std::time::Instant::now();
        let mut consumed = Vec::new();
        let mut receipts = Vec::with_capacity(commands.len());
        for &(position, input) in commands {
            assert_eq!(input.market, market);
            reads.insert(Resource::Account(input.owner()));
            reads.insert(Resource::Id(input.id()));
            if self.used.contains(&input.id()) {
                used.insert(input.id());
            }
            let r = execute(&mut book, &mut accounts, &mut used, position, input);
            if let Outcome::Placed { fills, .. } = &r.receipt.outcome {
                for fill in fills {
                    reads.insert(Resource::Account(owners[&fill.maker]));
                }
                owners.insert(input.id(), input.owner());
                consumed.push(input.id());
            }
            receipts.push(r);
        }
        #[cfg(feature = "projection-profile")]
        {
            profile.execution_and_reads_ns = execution_start.elapsed().as_nanos();
        }
        #[cfg(feature = "projection-profile")]
        let extraction_start = std::time::Instant::now();
        accounts.retain(|k, v| self.accounts.get(k) != Some(v));
        #[cfg(feature = "projection-profile")]
        {
            profile.delta_extraction_ns = extraction_start.elapsed().as_nanos();
        }
        Projection {
            changed_orders: None,
            #[cfg(feature = "projection-profile")]
            profile,
            origin: Arc::clone(&self.identity),
            revision: self.revision,
            market,
            book,
            reads,
            accounts,
            consumed,
            receipts,
        }
    }

    /// Execute one optimistic command using a partial read view. The book
    /// version covers both scanned makers and the absence of earlier makers.
    pub fn project_one(&self, position: u64, input: MarketCommand) -> Projection {
        let original = &self.books[input.market];
        let mut book = original.command_view(input.command);
        let mut reads = BTreeSet::from([
            Resource::Book(input.market),
            Resource::Account(input.owner()),
            Resource::Id(input.id()),
        ]);
        let mut accounts = BTreeMap::new();
        for owner in std::iter::once(input.owner()).chain(book.orders().map(|o| o.owner)) {
            if let Some(&balance) = self.accounts.get(&owner) {
                accounts.insert(owner, balance);
            }
        }
        let mut used = BTreeSet::new();
        if self.used.contains(&input.id()) {
            used.insert(input.id());
        }
        let receipt = execute(&mut book, &mut accounts, &mut used, position, input);
        let mut changed_orders = Vec::new();
        let mut consumed = Vec::new();
        match &receipt.receipt.outcome {
            Outcome::Placed { fills, rested, .. } => {
                for f in fills {
                    reads.insert(Resource::Account(original.orders[&f.maker].owner));
                    changed_orders.push(f.maker);
                }
                if *rested > 0 {
                    changed_orders.push(input.id());
                }
                consumed.push(input.id());
            }
            Outcome::Cancelled => changed_orders.push(input.id()),
            Outcome::Rejected(_) => {}
        }
        accounts.retain(|k, v| self.accounts.get(k) != Some(v));
        Projection {
            changed_orders: Some(changed_orders),
            market: input.market,
            origin: Arc::clone(&self.identity),
            revision: self.revision,
            book,
            reads,
            accounts,
            consumed,
            receipts: vec![receipt],
            #[cfg(feature = "projection-profile")]
            profile: ProjectionProfile::default(),
        }
    }

    /// Return None on stale state. Validation completes before any write is published.
    pub fn commit(&mut self, tx: Projection) -> Option<Vec<MarketReceipt>> {
        if !Arc::ptr_eq(&self.identity, &tx.origin)
            || tx
                .reads
                .iter()
                .any(|key| self.changed.get(key).is_some_and(|r| *r > tx.revision))
        {
            return None;
        }
        if tx
            .receipts
            .iter()
            .any(|r| !matches!(r.receipt.outcome, Outcome::Rejected(_)))
        {
            self.revision = self.revision.checked_add(1).expect("revision overflow");
            if let Some(changed) = tx.changed_orders {
                let target = &mut self.books[tx.market];
                for id in changed {
                    target.write_order(id, tx.book.orders.get(&id).copied());
                }
                target.next_sequence = tx.book.next_sequence;
                target.used.extend(tx.consumed.iter().copied());
            } else {
                self.books[tx.market] = tx.book;
            }
            self.changed
                .insert(Resource::Book(tx.market), self.revision);
            for (id, account) in tx.accounts {
                self.accounts.insert(id, account);
                self.changed.insert(Resource::Account(id), self.revision);
            }
            for id in tx.consumed {
                self.used.insert(id);
                self.changed.insert(Resource::Id(id), self.revision);
            }
        }
        Some(tx.receipts)
    }
}

impl MultiSnapshot {
    pub fn verify(&self) -> Result<(), &'static str> {
        let mut held = BTreeMap::<u64, [u128; 2]>::new();
        let ids: BTreeSet<_> = self.used_ids.iter().copied().collect();
        let mut live = BTreeSet::new();
        for book in &self.books {
            let mut sequences = BTreeSet::new();
            let mut bid = None;
            let mut ask = None;
            for o in &book.orders {
                if !ids.contains(&o.id)
                    || !live.insert(o.id)
                    || !self.accounts.contains_key(&o.owner)
                    || !sequences.insert(o.sequence)
                    || o.sequence >= book.next_sequence
                    || o.price == 0
                    || o.remaining == 0
                {
                    return Err("invalid live order or sequence");
                }
                let h = held.entry(o.owner).or_default();
                match o.side {
                    Side::Sell => {
                        h[0] += u128::from(o.remaining);
                        ask = Some(ask.map_or(o.price, |p: u64| p.min(o.price)));
                    }
                    Side::Buy => {
                        h[1] += u128::from(o.price) * u128::from(o.remaining);
                        bid = Some(bid.map_or(o.price, |p: u64| p.max(o.price)));
                    }
                }
            }
            if bid.zip(ask).is_some_and(|(b, a)| b >= a) {
                return Err("crossed book");
            }
        }
        let mut totals = [0u128; 2];
        for (&id, a) in &self.accounts {
            let expected = held.get(&id).copied().unwrap_or_default();
            for (i, b) in [a.base, a.quote].iter().enumerate() {
                if u128::from(b.reserved) != expected[i] {
                    return Err("reservation mismatch");
                }
                totals[i] += u128::from(b.available) + u128::from(b.reserved);
            }
        }
        if self.supply.map(u128::from) != totals {
            return Err("asset supply mismatch");
        }
        Ok(())
    }
}

#[cfg(feature = "partition-experiment")]
mod partition;
