use serde::{Deserialize, Serialize};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum Side {
    Buy,
    Sell,
}

impl Side {
    pub fn opposite(self) -> Self {
        match self {
            Self::Buy => Self::Sell,
            Self::Sell => Self::Buy,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum Tif {
    Gtc,
    Ioc,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Place {
    pub id: u64,
    pub owner: u64,
    pub side: Side,
    pub price: u64,
    pub quantity: u64,
    pub tif: Tif,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum Command {
    Place(Place),
    Cancel { id: u64, owner: u64 },
}

/// Stable within each class. Apply at each individual batch boundary.
pub fn canonicalize(batch: &mut [Command]) {
    batch.sort_by_key(|c| matches!(c, Command::Place(_)));
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Funding {
    pub owner: u64,
    pub base: u64,
    pub quote: u64,
}

#[derive(Clone, Copy, Default, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Balance {
    pub available: u64,
    pub reserved: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Account {
    pub base: Balance,
    pub quote: Balance,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Order {
    pub id: u64,
    pub owner: u64,
    pub side: Side,
    pub price: u64,
    pub remaining: u64,
    pub sequence: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
pub enum Reject {
    UnknownAccount,
    DuplicateId,
    InvalidPrice,
    InvalidQuantity,
    Overflow,
    InsufficientFunds,
    SelfTrade,
    UnknownOrder,
    Unauthorized,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Fill {
    pub maker: u64,
    pub price: u64,
    pub quantity: u64,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum Outcome {
    Placed {
        fills: Vec<Fill>,
        rested: u64,
        expired: u64,
    },
    Cancelled,
    Rejected(Reject),
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Receipt {
    pub position: u64,
    pub id: u64,
    pub outcome: Outcome,
}
