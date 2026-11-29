use crate::{Account, Engine, Order, Side};
use serde::Serialize;
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};

pub fn canonical_bytes<T: Serialize + ?Sized>(value: &T) -> Vec<u8> {
    serde_json::to_vec(value).expect("canonical types are JSON encodable")
}

pub fn digest_bytes(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}

#[derive(Debug, PartialEq, Eq, Serialize)]
pub struct Snapshot {
    pub version: u8,
    pub market: u64,
    pub base_asset: u64,
    pub quote_asset: u64,
    pub base_units_per_lot: u64,
    pub quote_units_per_tick_lot: u64,
    pub supply: [u64; 2],
    pub next_sequence: u64,
    pub accounts: BTreeMap<u64, Account>,
    pub orders: Vec<Order>,
    pub used_ids: Vec<u64>,
}

impl Engine {
    pub fn snapshot(&self) -> Snapshot {
        Snapshot {
            version: 1,
            market: 1,
            base_asset: 1,
            quote_asset: 2,
            base_units_per_lot: 1,
            quote_units_per_tick_lot: 1,
            supply: self.supply,
            next_sequence: self.next_sequence,
            accounts: self.accounts.clone(),
            orders: self.orders().copied().collect(),
            used_ids: self.used.iter().copied().collect(),
        }
    }

    pub fn verify(&self) -> Result<(), &'static str> {
        let mut reserved = BTreeMap::<u64, [u128; 2]>::new();
        let mut sequences = BTreeSet::new();
        let mut best_bid = None;
        let mut best_ask = None;
        for (&id, o) in &self.orders {
            if id != o.id
                || o.remaining == 0
                || o.price == 0
                || !self.used.contains(&id)
                || !self.accounts.contains_key(&o.owner)
                || o.sequence >= self.next_sequence
                || !sequences.insert(o.sequence)
                || !self.book(o.side).contains(&o.key())
            {
                return Err("invalid live order, priority or book index");
            }
            let hold = reserved.entry(o.owner).or_default();
            match o.side {
                Side::Buy => {
                    best_bid = Some(best_bid.map_or(o.price, |p: u64| p.max(o.price)));
                    hold[1] = hold[1]
                        .checked_add(u128::from(o.price) * u128::from(o.remaining))
                        .ok_or("reservation overflow")?;
                }
                Side::Sell => {
                    best_ask = Some(best_ask.map_or(o.price, |p: u64| p.min(o.price)));
                    hold[0] += u128::from(o.remaining);
                }
            }
        }
        if best_bid.zip(best_ask).is_some_and(|(b, a)| b >= a) {
            return Err("crossed book");
        }
        if self.book(Side::Buy).len() + self.book(Side::Sell).len() != self.orders.len() {
            return Err("stray book entry");
        }
        let mut totals = [0_u128; 2];
        for (owner, account) in &self.accounts {
            let expected = reserved.get(owner).copied().unwrap_or_default();
            for (i, balance) in [account.base, account.quote].iter().enumerate() {
                if u128::from(balance.reserved) != expected[i] {
                    return Err("incorrect reservation");
                }
                totals[i] += u128::from(balance.available) + u128::from(balance.reserved);
            }
        }
        if totals != self.supply.map(u128::from) {
            return Err("asset conservation");
        }
        Ok(())
    }
}
