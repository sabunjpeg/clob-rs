//! Standalone transaction-stage BAL instrumentation for the Reth-pinned evm2.
use alloy_consensus::{TxLegacy, transaction::Recovered};
use alloy_eip7928::{BlockAccessList, compute_block_access_list_hash_with_buf};
use alloy_primitives::{Address, Bytes, TxKind, U256, hex};
use evm2::{
    BaseEvmTypes, Evm, Precompiles, SpecId,
    bytecode::Bytecode,
    env::BlockEnvExt,
    ethereum::{RecoveredTxEnvelope, TxEnvelope, ethereum_tx_registry},
    evm::{AccountInfo, InMemoryDB, TxResult},
};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{env, fs, os::raw::c_long, time::Instant};

// The experiment records the entire Linux process CPU clock in nanoseconds.
#[repr(C)]
struct Timespec {
    seconds: c_long,
    nanoseconds: c_long,
}
unsafe extern "C" {
    fn clock_gettime(clock_id: i32, result: *mut Timespec) -> i32;
}
fn process_cpu_ns() -> i64 {
    let mut value = Timespec {
        seconds: 0,
        nanoseconds: 0,
    };
    assert_eq!(unsafe { clock_gettime(2, &mut value) }, 0);
    value.seconds * 1_000_000_000 + value.nanoseconds
}

#[derive(Deserialize)]
struct Input {
    runtime: String,
    setup: Vec<String>,
    measured: Vec<String>,
    queries: Vec<String>,
    caller: Address,
    contract: Address,
}

fn transactions(input: &Input, calls: &[String], offset: usize) -> Vec<RecoveredTxEnvelope> {
    calls
        .iter()
        .enumerate()
        .map(|(i, call)| {
            Recovered::new_unchecked(
                TxEnvelope::Legacy(TxLegacy {
                    to: TxKind::Call(input.contract),
                    input: Bytes::from(hex::decode(call).unwrap()),
                    nonce: (offset + i) as u64,
                    gas_price: 2_000_000_000,
                    gas_limit: 1_000_000,
                    ..Default::default()
                }),
                input.caller,
            )
        })
        .collect()
}

fn record(result: TxResult, contract: Address) -> Value {
    let logs: Vec<_> = result
        .logs
        .iter()
        .filter(|log| log.address == contract)
        .map(|log| hex::encode(&log.data.data))
        .collect();
    json!({"ok": result.status, "output": hex::encode(&result.output), "logs": logs,
           "gas": result.tx_gas_used()})
}

fn run(input: &Input, enabled: bool) -> Value {
    let spec = SpecId::AMSTERDAM;
    let mut db = InMemoryDB::default();
    db.insert_account_info(
        &input.caller,
        AccountInfo::default().with_balance(U256::from(10u64).pow(U256::from(24))),
    );
    db.insert_account_info(
        &input.contract,
        AccountInfo::default().with_code(Bytecode::new_legacy(
            hex::decode(&input.runtime).unwrap().into(),
        )),
    );
    let env = BlockEnvExt {
        gas_limit: U256::from(500_000_000u64),
        basefee: U256::from(1_000_000_000u64),
        beneficiary: Address::repeat_byte(0x34),
        ..Default::default()
    };
    let mut evm: Evm<'static, BaseEvmTypes> = Evm::new(
        spec,
        env,
        ethereum_tx_registry(spec),
        db,
        Precompiles::base(spec),
    );
    for tx in transactions(input, &input.setup, 0) {
        assert!(evm.transact(&tx).unwrap().commit().is_success());
    }
    let measured = transactions(input, &input.measured, input.setup.len());
    let mut results = Vec::with_capacity(measured.len());
    let cpu_start = process_cpu_ns();
    let start = Instant::now();
    if enabled {
        evm.state_mut().enable_bal_builder();
        evm.state_mut().reset_bal_index();
    }
    for tx in &measured {
        if enabled {
            evm.state_mut().bump_bal_index();
        }
        results.push(evm.transact(tx).unwrap().commit());
    }
    let execution_ns = start.elapsed().as_nanos() as u64;
    let mut canonical_ns = 0;
    let mut rlp_hash_ns = 0;
    let mut bytes = Vec::new();
    let mut hash = None;
    if enabled {
        let canonical = Instant::now();
        let list = BlockAccessList::from(evm.state_mut().take_bal_builder().unwrap());
        canonical_ns = canonical.elapsed().as_nanos() as u64;
        let encoding = Instant::now();
        hash = Some(compute_block_access_list_hash_with_buf(&list, &mut bytes));
        rlp_hash_ns = encoding.elapsed().as_nanos() as u64;
    }
    let elapsed_ns = start.elapsed().as_nanos() as u64;
    let cpu_ns = process_cpu_ns() - cpu_start;
    let rows: Vec<_> = results
        .into_iter()
        .map(|v| record(v, input.contract))
        .collect();
    let query_rows: Vec<_> =
        transactions(input, &input.queries, input.setup.len() + measured.len())
            .iter()
            .map(|tx| record(evm.transact(tx).unwrap().commit(), input.contract))
            .collect();
    json!({"elapsed_ns":elapsed_ns,"cpu_ns":cpu_ns,"execution_ns":execution_ns,"canonical_ns":canonical_ns,
        "rlp_hash_ns":rlp_hash_ns,"bal_bytes":bytes.len(),"bal_hash":hash,"rows":rows,"queries":query_rows})
}

fn main() {
    let args: Vec<_> = env::args().collect();
    assert!(args.len() == 3 && ["on", "off"].contains(&args[2].as_str()));
    let input = serde_json::from_slice(&fs::read(&args[1]).unwrap()).unwrap();
    // Two identical fresh EVM states per process distinguish process first use from warmed code.
    let first = run(&input, args[2] == "on");
    let repeat = run(&input, args[2] == "on");
    println!("{}", json!([first, repeat]));
}
