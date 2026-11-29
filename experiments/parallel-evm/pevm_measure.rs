//! In-memory canonical Rust receipt construction using the pinned PEVM block API.
#[allow(dead_code)]
#[path = "../clob_types.rs"]
mod types;
use alloy_primitives::{Address, Bytes, hex, keccak256};
use pevm::{
    Bytecodes, ChainState, EvmAccount, InMemoryStorage, Pevm, PevmTxExecutionResult,
    chain::PevmEthereum, execute_revm_sequential,
};
use revm::{
    context::{BlockEnv, TransactTo, TxEnv},
    primitives::hardfork::SpecId,
    state::Bytecode,
};
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::{collections::BTreeMap, error::Error, fs, num::NonZeroUsize, sync::Arc, time::Instant};
use types::{Command, Fill, Funding, Outcome, Place, Receipt, Reject, Side, Tif};

type Result<T> = std::result::Result<T, Box<dyn Error>>;

#[derive(Deserialize)]
struct Input {
    runtime: String,
    funding: Vec<Funding>,
    #[serde(default)]
    initial_orders: Vec<Place>,
    #[serde(default)]
    initial: Vec<Admitted>,
    batches: Vec<Vec<Admitted>>,
    getters: Vec<String>,
}

fn calldata(selector: u32, args: &[u64]) -> Bytes {
    let mut buf = Vec::with_capacity(4 + 32 * args.len());
    buf.extend(selector.to_be_bytes());
    for arg in args {
        buf.extend([0; 24]);
        buf.extend(arg.to_be_bytes());
    }
    buf.into()
}

#[derive(Clone, Copy, Deserialize)]
#[serde(untagged)]
enum Admitted {
    Market { market: u64, command: Command },
    V1(Command),
}

impl Admitted {
    fn command(self) -> Command {
        match self {
            Self::Market { command, .. } | Self::V1(command) => command,
        }
    }

    fn sender(self) -> Address {
        match self {
            Self::V1(_) => Address::repeat_byte(1),
            Self::Market { command, .. } => {
                let owner = match command {
                    Command::Place(p) => p.owner,
                    Command::Cancel { owner, .. } => owner,
                };
                let mut bytes = [0x42; 20];
                bytes[12..].copy_from_slice(&owner.to_be_bytes());
                Address::new(bytes)
            }
        }
    }

    fn encode(self) -> (Address, Bytes) {
        let (market, command) = match self {
            Self::Market { market, command } => (Some(market), command),
            Self::V1(command) => (None, command),
        };
        let data = match command {
            Command::Place(p) => {
                let fields = [
                    p.id,
                    p.owner,
                    (p.side == Side::Buy) as u64,
                    p.price,
                    p.quantity,
                    (p.tif == Tif::Gtc) as u64,
                ];
                if let Some(m) = market {
                    let mut full = [0; 7];
                    full[0] = m;
                    full[1..].copy_from_slice(&fields);
                    calldata(0x60a2de92, &full)
                } else {
                    calldata(0x16373717, &fields)
                }
            }
            Command::Cancel { id, owner } => match market {
                Some(m) => calldata(0x44bedbc6, &[m, id, owner]),
                None => calldata(0x4c3d0cf5, &[id, owner]),
            },
        };
        (self.sender(), data)
    }
}

#[derive(Debug, PartialEq, Serialize)]
#[serde(untagged)]
enum CanonicalReceipt {
    Market { market: u64, receipt: Receipt },
    V1(Receipt),
}

fn words<const N: usize>(bytes: &[u8]) -> Result<[u64; N]> {
    if bytes.len() != 32 * N {
        return Err("unexpected ABI tuple size".into());
    }
    let mut out = [0; N];
    for (value, word) in out.iter_mut().zip(bytes.chunks_exact(32)) {
        if word[..24] != [0; 24] {
            return Err("ABI integer too large".into());
        }
        *value = u64::from_be_bytes(word[24..].try_into()?);
    }
    Ok(out)
}

fn receipt(
    result: &PevmTxExecutionResult,
    position: u64,
    cmd: Command,
    address: Address,
    trade: alloy_primitives::B256,
) -> Result<Receipt> {
    let bytes = result.output.as_ref().ok_or("exceptional halt")?;
    let id = match cmd {
        Command::Place(p) => p.id,
        Command::Cancel { id, .. } => id,
    };
    let outcome = if result.receipt.status.coerce_status() {
        match cmd {
            Command::Cancel { .. } => {
                if words::<1>(bytes)? != [id] || !result.receipt.logs.is_empty() {
                    return Err("wrong cancel receipt".into());
                }
                Outcome::Cancelled
            }
            Command::Place(_) => {
                let [echo, rested, expired] = words(bytes)?;
                if echo != id {
                    return Err("wrong placement receipt".into());
                }
                let mut fills = Vec::with_capacity(result.receipt.logs.len());
                for log in &result.receipt.logs {
                    if log.address != address || log.data.topics() != [trade] {
                        return Err("unexpected log".into());
                    }
                    let [maker, price, quantity] = words(&log.data.data)?;
                    fills.push(Fill {
                        maker,
                        price,
                        quantity,
                    });
                }
                Outcome::Placed {
                    fills,
                    rested,
                    expired,
                }
            }
        }
    } else {
        if !bytes.starts_with(&[0xf7, 0x3a, 0x05, 0x2c]) || !result.receipt.logs.is_empty() {
            return Err("unexpected revert".into());
        }
        let [reason] = words(&bytes[4..])?;
        let reasons = [
            Reject::UnknownAccount,
            Reject::DuplicateId,
            Reject::InvalidPrice,
            Reject::InvalidQuantity,
            Reject::Overflow,
            Reject::InsufficientFunds,
            Reject::SelfTrade,
            Reject::UnknownOrder,
            Reject::Unauthorized,
        ];
        Outcome::Rejected(*reasons.get(reason as usize).ok_or("invalid reason")?)
    };
    Ok(Receipt {
        position,
        id,
        outcome,
    })
}

struct Runner {
    storage: InMemoryStorage,
    vm: Pevm,
    workers: Option<NonZeroUsize>,
    nonces: BTreeMap<Address, u64>,
    address: Address,
}
impl Runner {
    fn block(
        &mut self,
        calls: impl Iterator<Item = (Address, Bytes)>,
    ) -> Result<Vec<PevmTxExecutionResult>> {
        let txs = calls
            .map(|(caller, data)| {
                let nonce = self.nonces.entry(caller).or_default();
                let tx = TxEnv {
                    caller,
                    kind: TransactTo::Call(self.address),
                    nonce: *nonce,
                    data,
                    gas_price: 0,
                    gas_limit: 30_000_000,
                    ..Default::default()
                };
                *nonce += 1;
                tx
            })
            .collect();
        let chain = PevmEthereum::mainnet();
        let env = BlockEnv {
            gas_limit: 30_000_000,
            basefee: 0,
            ..Default::default()
        };
        let mut results = match self.workers {
            Some(n) => {
                self.vm
                    .execute_revm_parallel(&chain, &self.storage, SpecId::CANCUN, env, txs, n)?
            }
            None => execute_revm_sequential(&chain, &self.storage, SpecId::CANCUN, env, txs)?,
        };
        for result in &mut results {
            for (addr, account) in result.state.drain() {
                let world = self.storage.accounts_mut();
                if let Some(mut delta) = account {
                    let old = world.entry(addr).or_default();
                    old.storage.extend(delta.storage.drain());
                    std::mem::swap(&mut old.storage, &mut delta.storage);
                    *old = delta;
                } else {
                    world.remove(&addr);
                }
            }
        }
        Ok(results)
    }
}

fn replay(
    mut runner: Runner,
    batches: &[Vec<Admitted>],
) -> Result<(Runner, Vec<CanonicalReceipt>, u128, Vec<u128>, u64)> {
    let mut receipts = Vec::with_capacity(batches.iter().map(Vec::len).sum());
    let mut times = Vec::with_capacity(batches.len());
    let trade = keccak256(b"Trade(uint64,uint64,uint64)");
    let mut gas = 0;
    let start = Instant::now();
    for batch in batches {
        let clock = Instant::now();
        let results = runner.block(batch.iter().copied().map(Admitted::encode))?;
        if results.len() != batch.len() {
            return Err("incomplete block".into());
        }
        gas += results.last().map_or(0, |r| r.receipt.cumulative_gas_used);
        for (result, &command) in results.iter().zip(batch) {
            let value = receipt(
                result,
                receipts.len() as u64,
                command.command(),
                runner.address,
                trade,
            )?;
            receipts.push(match command {
                Admitted::Market { market, .. } => CanonicalReceipt::Market {
                    market,
                    receipt: value,
                },
                Admitted::V1(_) => CanonicalReceipt::V1(value),
            });
        }
        times.push(clock.elapsed().as_nanos());
    }
    Ok((runner, receipts, start.elapsed().as_nanos(), times, gas))
}

fn main() -> Result<()> {
    if cfg!(debug_assertions) {
        return Err("release build required".into());
    }
    let args: Vec<_> = std::env::args().skip(1).collect();
    let [input, mode] = args.as_slice() else {
        return Err("usage: pevm_measure INPUT seq|2|4".into());
    };
    let workers = if mode == "seq" {
        None
    } else {
        Some(mode.parse::<NonZeroUsize>()?)
    };
    let input: Input = serde_json::from_slice(&fs::read(input)?)?;
    let caller = Address::repeat_byte(1);
    let address = caller.create(0);
    let runtime = Bytes::from(hex::decode(input.runtime)?);
    let code_hash = keccak256(&runtime);
    let mut codes = Bytecodes::default();
    codes.insert(code_hash, Bytecode::new_raw(runtime).into());
    let mut state = ChainState::default();
    state.insert(
        caller,
        EvmAccount {
            nonce: 1,
            ..Default::default()
        },
    );
    state.insert(
        address,
        EvmAccount {
            nonce: 1,
            code_hash: Some(code_hash),
            ..Default::default()
        },
    );
    let mut genesis = Runner {
        storage: InMemoryStorage::new(state, Arc::new(codes), Default::default()),
        vm: Pevm::default(),
        workers: None,
        nonces: BTreeMap::from([(caller, 1)]),
        address,
    };
    let funded = input
        .funding
        .iter()
        .map(|f| (caller, calldata(0x348abe46, &[f.owner, f.base, f.quote])));
    let placed = input
        .initial_orders
        .iter()
        .map(|&p| Admitted::V1(Command::Place(p)).encode())
        .chain(input.initial.iter().copied().map(Admitted::encode));
    let cells = funded.chain(placed).collect::<Vec<_>>();
    for batch in cells.chunks(128) {
        if genesis
            .block(batch.iter().cloned())?
            .iter()
            .any(|r| !r.receipt.status.coerce_status())
        {
            return Err("genesis transaction failed".into());
        }
    }
    let fresh = || Runner {
        storage: genesis.storage.clone(),
        vm: Pevm::default(),
        workers,
        nonces: genesis.nonces.clone(),
        address,
    };
    let (_, warm, _, _, _) = replay(fresh(), &input.batches)?;
    let (mut runner, receipts, elapsed_ns, block_ns, gas) = replay(fresh(), &input.batches)?;
    if receipts != warm {
        return Err("warm-up receipts differ".into());
    }
    let mut getters = Vec::new();
    runner.workers = None;
    for batch in input.getters.chunks(128) {
        let calldata = batch
            .iter()
            .map(hex::decode)
            .collect::<std::result::Result<Vec<_>, _>>()?;
        for result in runner.block(calldata.into_iter().map(|v| (caller, Bytes::from(v))))? {
            if !result.receipt.status.coerce_status() {
                return Err("state getter failed".into());
            }
            getters.push(hex::encode(result.output.ok_or("getter halted")?));
        }
    }
    println!(
        "{}",
        serde_json::to_string(
            &json!({"elapsed_ns":elapsed_ns,"block_ns":block_ns,"gas":gas,
        "receipts":receipts,"getters":getters})
        )?
    );
    Ok(())
}
