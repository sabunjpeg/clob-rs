//! Portable input to both this reference and future implementations.
mod generate;
pub use generate::{Mix, Profile, generate};

use clob_rs_core::{
    Command, Engine, Funding, Outcome, Place, Receipt, canonical_bytes, digest_bytes,
};
use serde::{Deserialize, Serialize};

const POLICY: &str = "stable-cancels-first/v1";

#[derive(Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Trace {
    pub version: u32,
    pub policy: String,
    pub seed: u64,
    pub funding: Vec<Funding>,
    pub initial_orders: Vec<Place>,
    pub initial_state_sha256: String,
    pub batches: Vec<Vec<Command>>,
}

fn build_initial(funding: &[Funding], initial_orders: &[Place]) -> Result<Engine, String> {
    let mut engine = Engine::new(funding)?;
    for (position, &order) in initial_orders.iter().enumerate() {
        match engine
            .execute(position as u64, Command::Place(order))
            .outcome
        {
            Outcome::Placed { rested, .. } if rested == order.quantity => (),
            outcome => return Err(format!("invalid initial order {position}: {outcome:?}")),
        }
    }
    engine.verify()?;
    Ok(engine)
}

impl Trace {
    /// Check the external fixture format before exposing an engine for replay.
    pub fn initial_engine(&self) -> Result<Engine, String> {
        if self.version != 1 || self.policy != POLICY {
            return Err("unsupported trace version or batch policy".into());
        }
        for batch in &self.batches {
            let mut saw_place = false;
            for command in batch {
                match command {
                    Command::Place(_) => saw_place = true,
                    Command::Cancel { .. } if saw_place => return Err("noncanonical batch".into()),
                    _ => (),
                }
            }
        }
        let engine = build_initial(&self.funding, &self.initial_orders)?;
        if digest_bytes(&canonical_bytes(&engine.snapshot())) != self.initial_state_sha256 {
            return Err("initial state digest mismatch".into());
        }
        Ok(engine)
    }

    pub fn commands(&self) -> impl Iterator<Item = Command> + '_ {
        self.batches.iter().flatten().copied()
    }

    pub fn replay(&self) -> Result<(Engine, Vec<Receipt>), String> {
        let mut engine = self.initial_engine()?;
        let receipts = self
            .commands()
            .enumerate()
            .map(|(i, c)| engine.execute(i as u64, c))
            .collect();
        engine.verify()?;
        Ok((engine, receipts))
    }
}
