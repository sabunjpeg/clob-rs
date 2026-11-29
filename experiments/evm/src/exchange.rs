use clob_rs_core::{
    Account, Balance, Command, Fill, Order, Outcome, Receipt, Reject, Side, Snapshot, Tif,
};
use clob_rs_workload::Trace;
use revm::{
    Evm, InMemoryDB,
    primitives::{Address, B256, Bytes, ExecutionResult, Output, SpecId, TxKind, hex, keccak256},
};
use std::collections::{BTreeMap, BTreeSet};

type Result<T> = std::result::Result<T, String>;

pub struct Exchange {
    vm: Evm<'static, (), InMemoryDB>,
    address: Address,
    rejected: [u8; 4],
    trade: B256,
}

fn calldata(selector: u32, args: &[u64]) -> Bytes {
    let mut data = Vec::with_capacity(4 + args.len() * 32);
    data.extend_from_slice(&selector.to_be_bytes());
    for x in args {
        data.extend_from_slice(&[0; 24]);
        data.extend_from_slice(&x.to_be_bytes());
    }
    data.into()
}

fn words<const N: usize>(data: &[u8]) -> Result<[u64; N]> {
    if data.len() != 32 * N {
        return Err(format!("unexpected ABI size {} for {N} words", data.len()));
    }
    let mut out = [0_u64; N];
    for (i, word) in data.as_chunks::<32>().0.iter().enumerate() {
        if word[..24] != [0; 24] {
            return Err("ABI value exceeds u64".into());
        }
        out[i] = u64::from_be_bytes(word[24..].try_into().unwrap());
    }
    Ok(out)
}

pub(crate) fn id(command: Command) -> u64 {
    match command {
        Command::Place(p) => p.id,
        Command::Cancel { id, .. } => id,
    }
}

impl Exchange {
    pub fn deploy(init: &[u8]) -> Result<Self> {
        let mut vm = Evm::builder()
            .with_db(InMemoryDB::default())
            .with_spec_id(SpecId::CANCUN)
            .modify_tx_env(|tx| {
                tx.caller = Address::repeat_byte(1);
                tx.transact_to = TxKind::Create;
                tx.gas_limit = 30_000_000;
                tx.data = init.to_vec().into();
            })
            .build();
        let result = vm.transact_commit().map_err(|e| e.to_string())?;
        let ExecutionResult::Success {
            output: Output::Create(code, Some(address)),
            ..
        } = result
        else {
            return Err(format!("deployment failed: {result:?}"));
        };
        if code.is_empty() {
            return Err("deployment produced empty runtime".into());
        }
        vm.context.evm.env.tx.transact_to = TxKind::Call(address);
        Ok(Self {
            vm,
            address,
            rejected: keccak256("Rejected(uint8)")[..4].try_into().unwrap(),
            trade: keccak256("Trade(uint64,uint64,uint64)"),
        })
    }

    fn commit(&mut self, data: Bytes) -> Result<ExecutionResult> {
        self.vm.context.evm.env.tx.data = data;
        self.vm.transact_commit().map_err(|e| e.to_string())
    }

    fn view<const N: usize>(&mut self, selector: u32, args: &[u64]) -> Result<[u64; N]> {
        self.vm.context.evm.env.tx.data = calldata(selector, args);
        let result = self.vm.transact().map_err(|e| e.to_string())?.result;
        match result {
            ExecutionResult::Success {
                output: Output::Call(data),
                ..
            } => words(&data),
            _ => Err(format!("getter failed: {result:?}")),
        }
    }

    pub fn initialize(&mut self, trace: &Trace) -> Result<()> {
        for f in &trace.funding {
            let result = self.commit(calldata(0x348abe46, &[f.owner, f.base, f.quote]))?;
            if !result.is_success() {
                return Err(format!("genesis funding failed: {result:?}"));
            }
        }
        for (i, &p) in trace.initial_orders.iter().enumerate() {
            let (receipt, _) = self.execute(i as u64, Command::Place(p))?;
            if !matches!(receipt.outcome, Outcome::Placed { rested, .. } if rested == p.quantity) {
                return Err(format!("invalid genesis placement: {receipt:?}"));
            }
        }
        Ok(())
    }

    pub fn execute(&mut self, position: u64, cmd: Command) -> Result<(Receipt, u64)> {
        let data = match cmd {
            Command::Cancel { id, owner } => calldata(0x4c3d0cf5, &[id, owner]),
            Command::Place(p) => calldata(
                0x16373717,
                &[
                    p.id,
                    p.owner,
                    (p.side == Side::Buy) as u64,
                    p.price,
                    p.quantity,
                    (p.tif == Tif::Gtc) as u64,
                ],
            ),
        };
        let res = self.commit(data)?;
        let gas = res.gas_used();
        let order_id = id(cmd);
        let outcome = match res {
            ExecutionResult::Revert { output, .. } if output.starts_with(&self.rejected) => {
                let [code] = words(&output[4..])?;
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
                Outcome::Rejected(
                    *reasons
                        .get(code as usize)
                        .ok_or("invalid business rejection")?,
                )
            }
            ExecutionResult::Success {
                output: Output::Call(bytes),
                logs,
                ..
            } => match cmd {
                Command::Cancel { .. } => {
                    if words(&bytes)? != [order_id] || !logs.is_empty() {
                        return Err("wrong cancellation id or unexpected event".into());
                    }
                    Outcome::Cancelled
                }
                Command::Place(_) => {
                    let [echo, rested, expired] = words(&bytes)?;
                    if echo != order_id {
                        return Err("wrong placement id".into());
                    }
                    let mut fills = Vec::with_capacity(logs.len());
                    for log in logs {
                        if log.address != self.address || log.data.topics() != [self.trade] {
                            return Err("invalid trade log".into());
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
            },
            _ => return Err(format!("unexpected VM outcome: {res:?}")),
        };
        Ok((
            Receipt {
                position,
                id: order_id,
                outcome,
            },
            gas,
        ))
    }

    pub fn snapshot(&mut self, trace: &Trace, ids: &BTreeSet<u64>) -> Result<Snapshot> {
        let mut accounts = BTreeMap::new();
        for f in &trace.funding {
            let [ba, br, qa, qr, exists] = self.view(0xdd9efb15, &[f.owner])?;
            if exists != 1 {
                return Err("missing genesis owner".into());
            }
            accounts.insert(
                f.owner,
                Account {
                    base: Balance {
                        available: ba,
                        reserved: br,
                    },
                    quote: Balance {
                        available: qa,
                        reserved: qr,
                    },
                },
            );
        }
        let mut orders = Vec::new();
        let mut used_ids = Vec::new();
        for &id in ids {
            let [used] = self.view(0x9eed0a4f, &[id])?;
            if used == 1 {
                used_ids.push(id);
            } else if used != 0 {
                return Err("invalid used flag".into());
            }
            let [owner, price, remaining, sequence, buy] = self.view(0xa469dffa, &[id])?;
            if remaining != 0 {
                let side = match buy {
                    0 => Side::Sell,
                    1 => Side::Buy,
                    _ => return Err("invalid side".into()),
                };
                orders.push(Order {
                    id,
                    owner,
                    side,
                    price,
                    remaining,
                    sequence,
                });
            }
        }
        let [base] = self.view(0x860f5048, &[])?;
        let [quote] = self.view(0xa3c3aec2, &[])?;
        let [next_sequence] = self.view(0xb9a51a8e, &[])?;
        Ok(Snapshot {
            version: 1,
            market: 1,
            base_asset: 1,
            quote_asset: 2,
            base_units_per_lot: 1,
            quote_units_per_tick_lot: 1,
            supply: [base, quote],
            next_sequence,
            accounts,
            orders,
            used_ids,
        })
    }
}

pub fn creation_code(compiled: &serde_json::Value) -> Result<Vec<u8>> {
    let obj = compiled["contracts"]
        .as_object()
        .ok_or("missing Solar contracts")?;
    let artifact = obj
        .iter()
        .find(|(name, _)| name.ends_with(":Exchange"))
        .ok_or("missing Exchange")?
        .1;
    hex::decode(
        artifact["bin"]
            .as_str()
            .ok_or("missing creation bytecode")?,
    )
    .map_err(|e| e.to_string())
}
