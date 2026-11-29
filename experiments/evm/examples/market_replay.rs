//! Execute prepared market ABI calls on a freshly deployed Cancun contract.
use revm::{
    Evm, InMemoryDB,
    primitives::{Address, Bytes, ExecutionResult, Output, SpecId, TxKind, hex, keccak256},
};
use serde_json::{Value, json};
use std::{error::Error, fs};

type Result<T> = std::result::Result<T, Box<dyn Error>>;

fn bytecode(v: &Value) -> Result<Bytes> {
    Ok(hex::decode(v.as_str().ok_or("expected ABI hex string")?)?.into())
}

fn main() -> Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let [path] = args.as_slice() else {
        return Err("usage: market_replay ENVELOPE.json".into());
    };
    let input: Value = serde_json::from_slice(&fs::read(path)?)?;
    let mut evm = Evm::builder()
        .with_db(InMemoryDB::default())
        .with_spec_id(SpecId::CANCUN)
        .modify_tx_env(|tx| {
            tx.caller = Address::repeat_byte(1);
            tx.transact_to = TxKind::Create;
            tx.gas_limit = 30_000_000;
        })
        .build();
    evm.context.evm.env.tx.data = bytecode(&input["creation"])?;
    let deploy = evm.transact_commit()?;
    let ExecutionResult::Success {
        output: Output::Create(runtime, Some(address)),
        ..
    } = deploy
    else {
        return Err(format!("deployment failed: {deploy:?}").into());
    };
    if runtime != bytecode(&input["runtime"])? || runtime.is_empty() {
        return Err("deployed runtime differs from Solar output".into());
    }
    evm.context.evm.env.tx.transact_to = TxKind::Call(address);
    let trade = keccak256("Trade(uint64,uint64,uint64)");
    for group in input["groups"].as_array().ok_or("missing call groups")? {
        let query = group["query"].as_bool().ok_or("missing query flag")?;
        let mut rows = Vec::new();
        for encoded in group["calls"].as_array().ok_or("missing call data")? {
            evm.context.evm.env.tx.data = bytecode(encoded)?;
            let result = if query {
                evm.transact()?.result
            } else {
                evm.transact_commit()?
            };
            let gas = result.gas_used();
            let row = match result {
                ExecutionResult::Success {
                    output: Output::Call(data),
                    logs,
                    ..
                } => {
                    let mut fills = Vec::new();
                    for log in logs {
                        if log.address != address || log.data.topics() != [trade] {
                            return Err("unexpected receipt event".into());
                        }
                        fills.push(hex::encode(log.data.data));
                    }
                    json!({"ok":true, "output":hex::encode(data), "logs":fills, "gas":gas})
                }
                ExecutionResult::Revert { output, .. } if !query => {
                    json!({"ok":false, "output":hex::encode(output),"logs":[],"gas":gas})
                }
                _ => return Err(format!("unexpected execution result: {result:?}").into()),
            };
            rows.push(row);
        }
        println!("{}", serde_json::to_string(&rows)?);
    }
    Ok(())
}
