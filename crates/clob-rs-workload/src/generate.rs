use super::{POLICY, Trace, build_initial};
use clob_rs_core::{
    Command, Funding, Outcome, Place, Side, Tif, canonical_bytes, canonicalize, digest_bytes,
};
use serde::{Deserialize, Serialize};

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Profile {
    pub operations: usize,
    pub batch_size: usize,
    pub initial_book_size: usize,
    pub mix_percent: Mix,
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Mix {
    pub passive: u8,
    pub cancel: u8,
    pub aggressive: u8,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Kind {
    Passive,
    Cancel,
    Aggressive,
}

/// SplitMix64. Wrapping is intentional only in the PRNG.
struct Random(u64);

impl Random {
    fn next(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9e3779b97f4a7c15);
        let z = (self.0 ^ (self.0 >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
        let z = (z ^ (z >> 27)).wrapping_mul(0x94d049bb133111eb);
        z ^ (z >> 31)
    }

    fn below(&mut self, n: u64) -> u64 {
        let threshold = n.wrapping_neg() % n;
        loop {
            let x = self.next();
            if x >= threshold {
                return x % n;
            }
        }
    }

    fn order(&mut self, id: u64, side: Side, aggressive: bool) -> Place {
        // Disjoint owner pools keep normal traces free of self-trades.
        let owner = 2 * self.below(16) + u64::from(side == Side::Sell);
        let (price, tif, quantity) = if aggressive {
            (if side == Side::Buy { 110 } else { 90 }, Tif::Ioc, 1)
        } else {
            (
                match side {
                    Side::Buy => 90 + self.below(10),
                    Side::Sell => 101 + self.below(10),
                },
                Tif::Gtc,
                1 + self.below(4),
            )
        };
        Place {
            id,
            owner,
            side,
            price,
            tif,
            quantity,
        }
    }
}

fn schedule(profile: &Profile, rng: &mut Random) -> Result<Vec<Kind>, String> {
    let Mix {
        passive,
        cancel,
        aggressive,
    } = profile.mix_percent;
    if u16::from(passive) + u16::from(cancel) + u16::from(aggressive) != 100 {
        return Err("mix percentages must sum to 100".into());
    }
    if profile.operations == 0 || profile.batch_size == 0 {
        return Err("operations and batch size must be positive".into());
    }
    let mut quotas = Vec::new();
    for (kind, pct) in [
        (Kind::Passive, passive),
        (Kind::Cancel, cancel),
        (Kind::Aggressive, aggressive),
    ] {
        let numerator = profile.operations as u128 * u128::from(pct);
        quotas.push((kind, (numerator / 100) as usize, numerator % 100));
    }
    let extras = profile.operations - quotas.iter().map(|q| q.1).sum::<usize>();
    quotas.sort_by_key(|q| std::cmp::Reverse(q.2));
    let mut kinds = Vec::with_capacity(profile.operations);
    for (i, (kind, count, _)) in quotas.into_iter().enumerate() {
        kinds.extend(std::iter::repeat_n(kind, count + usize::from(i < extras)));
    }
    for i in (1..kinds.len()).rev() {
        let j = rng.below(i as u64 + 1) as usize;
        kinds.swap(i, j);
    }
    Ok(kinds)
}

pub fn generate(profile: &Profile, seed: u64) -> Result<Trace, String> {
    let mut rng = Random(seed);
    let kinds = schedule(profile, &mut rng)?;
    let funding: Vec<_> = (0..32)
        .map(|owner| Funding {
            owner,
            base: 1_000_000_000,
            quote: 1_000_000_000_000,
        })
        .collect();
    let initial_orders: Vec<_> = (0..profile.initial_book_size)
        .map(|id| {
            let side = if id % 2 == 0 { Side::Buy } else { Side::Sell };
            rng.order(id as u64, side, false)
        })
        .collect();
    let mut engine = build_initial(&funding, &initial_orders)?;
    let initial_state_sha256 = digest_bytes(&canonical_bytes(&engine.snapshot()));
    let mut next_id = profile.initial_book_size as u64;
    let mut position = 0;
    let mut batches = Vec::new();

    for chunk in kinds.chunks(profile.batch_size) {
        let mut targets: Vec<_> = engine.orders().map(|o| (o.id, o.owner)).collect();
        let mut batch = Vec::with_capacity(chunk.len());
        for &kind in chunk {
            let command = if kind == Kind::Cancel {
                if targets.is_empty() {
                    return Err(format!(
                        "insufficient distinct resting targets at batch starting {position}"
                    ));
                }
                let index = rng.below(targets.len() as u64) as usize;
                let (id, owner) = targets.swap_remove(index);
                Command::Cancel { id, owner }
            } else {
                let side = if rng.below(2) == 0 {
                    Side::Buy
                } else {
                    Side::Sell
                };
                let order = rng.order(next_id, side, kind == Kind::Aggressive);
                next_id = next_id.checked_add(1).ok_or("order ID overflow")?;
                Command::Place(order)
            };
            batch.push(command);
        }
        canonicalize(&mut batch);
        for &command in &batch {
            let receipt = engine.execute(position, command);
            match receipt.outcome {
                Outcome::Rejected(reason) => {
                    return Err(format!("profile rejected command {position}: {reason:?}"));
                }
                Outcome::Placed { expired: 1.., .. } => {
                    return Err(format!(
                        "missing aggressive liquidity at command {position}"
                    ));
                }
                _ => (),
            }
            position += 1;
        }
        batches.push(batch);
    }
    engine.verify()?;
    Ok(Trace {
        version: 1,
        policy: POLICY.into(),
        seed,
        funding,
        initial_orders,
        initial_state_sha256,
        batches,
    })
}
