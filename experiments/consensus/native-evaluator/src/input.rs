use clob_rs_core::{Command, Funding, Place, Side, Tif, market::MarketCommand};
use serde::Deserialize;

pub const MAX_BODY: usize = 4 * 1024 * 1024;
pub const MAX_COMMANDS: usize = 4096;
pub const MAX_MARKETS: u64 = 64;
pub const MAX_HEIGHTS: usize = 10_000;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Manifest {
    pub version: u64,
    pub markets: u64,
    pub funding: Vec<GenesisAccount>,
    pub initial: Vec<Entry>,
    pub payload_sha256: Vec<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct GenesisAccount {
    owner: u64,
    base: u64,
    quote: u64,
}

impl From<GenesisAccount> for Funding {
    fn from(value: GenesisAccount) -> Self {
        Self {
            owner: value.owner,
            base: value.base,
            quote: value.quote,
        }
    }
}

// The application wire format rejects additional fields. Preserve the wider
// historical JSON reader used by the original standalone research fixtures.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Entry {
    market: usize,
    command: WireCommand,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
enum WireCommand {
    Place(Placement),
    Cancel { id: u64, owner: u64 },
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Placement {
    id: u64,
    owner: u64,
    side: Side,
    price: u64,
    quantity: u64,
    tif: Tif,
}

impl Entry {
    pub fn admit(self, markets: u64) -> Option<MarketCommand> {
        if self.market >= markets as usize {
            return None;
        }
        let command = match self.command {
            WireCommand::Cancel { id, owner } => Command::Cancel { id, owner },
            WireCommand::Place(p) => Command::Place(Place {
                id: p.id,
                owner: p.owner,
                side: p.side,
                price: p.price,
                quantity: p.quantity,
                tif: p.tif,
            }),
        };
        Some(MarketCommand {
            market: self.market,
            command,
        })
    }
}

pub fn body(markets: u64, bytes: &[u8]) -> Option<Vec<MarketCommand>> {
    if !(1..=MAX_MARKETS).contains(&markets) || bytes.len() > MAX_BODY {
        return None;
    }
    let entries: Vec<Entry> = serde_json::from_slice(bytes).ok()?;
    if entries.len() > MAX_COMMANDS {
        return None;
    }
    entries
        .into_iter()
        .map(|entry| entry.admit(markets))
        .collect()
}

pub fn hash_bytes(hex: &str) -> Option<[u8; 32]> {
    if hex.len() != 64
        || !hex
            .bytes()
            .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
    {
        return None;
    }
    let mut bytes = [0; 32];
    for (i, byte) in bytes.iter_mut().enumerate() {
        *byte = u8::from_str_radix(&hex[i * 2..i * 2 + 2], 16).ok()?;
    }
    Some(bytes)
}
