//! Installed into the pinned PEVM checkout by build.sh.
use alloy_primitives::{Address, Bytes, hex, keccak256};
use pevm::{
    Bytecodes, ChainState, EvmAccount, InMemoryStorage, Pevm, chain::PevmEthereum,
    execute_revm_sequential,
};
use revm::{
    context::{BlockEnv, TransactTo, TxEnv},
    primitives::hardfork::SpecId,
    state::Bytecode,
};
use std::{collections::BTreeMap, error::Error, fs, num::NonZeroUsize, sync::Arc};

fn main() -> Result<(), Box<dyn Error>> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let [input, workers] = args.as_slice() else {
        return Err("usage: clob_probe INPUT WORKERS".into());
    };
    let workers: NonZeroUsize = workers.parse()?;
    let stream = fs::read_to_string(input)?;
    let (runtime, blocks) = stream.split_once('\n').ok_or("missing bytecode")?;
    let runtime = Bytes::from(hex::decode(runtime)?);
    let code_hash = keccak256(&runtime);
    let mut codes = Bytecodes::default();
    codes.insert(code_hash, Bytecode::new_raw(runtime).into());
    let codes = Arc::new(codes);
    let caller = Address::repeat_byte(1);
    // Same deployed address and post-deployment caller nonce as the sequential adapter.
    let exchange = caller.create(0);
    let mut state = ChainState::default();
    state.insert(
        exchange,
        EvmAccount {
            nonce: 1,
            code_hash: Some(code_hash),
            ..Default::default()
        },
    );
    state.insert(
        caller,
        EvmAccount {
            nonce: 1,
            ..Default::default()
        },
    );
    let mut nonces = BTreeMap::from([(caller, 1u64)]);
    let chain = PevmEthereum::mainnet();
    let mut pevm = Pevm::default();
    for (block_index, encoded) in blocks.trim().split("\n\n").enumerate() {
        let mut txs = Vec::new();
        for line in encoded.lines() {
            let (sender, encoded) = if let Some((sender, data)) = line.split_once(' ') {
                (sender.parse::<Address>()?, data)
            } else {
                (caller, line)
            };
            let nonce = nonces.entry(sender).or_default();
            let data = hex::decode(encoded)?;
            txs.push(TxEnv {
                caller: sender,
                kind: TransactTo::Call(exchange),
                nonce: *nonce,
                data: Bytes::from(data),
                gas_limit: 30_000_000,
                gas_price: 0,
                ..Default::default()
            });
            *nonce += 1;
        }
        let storage = InMemoryStorage::new(state.clone(), codes.clone(), Default::default());
        let env = BlockEnv {
            basefee: 0,
            gas_limit: 30_000_000,
            ..Default::default()
        };
        let sequential =
            execute_revm_sequential(&chain, &storage, SpecId::CANCUN, env.clone(), txs.clone())?;
        let parallel =
            pevm.execute_revm_parallel(&chain, &storage, SpecId::CANCUN, env, txs, workers)?;
        if sequential != parallel {
            let first = sequential.iter().zip(&parallel).position(|(a, b)| a != b);
            return Err(format!(
                "sequential/parallel divergence: block {block_index}, transaction {first:?}"
            )
            .into());
        }
        for result in parallel {
            for (addr, account) in result.state {
                if let Some(mut delta) = account {
                    let prev = state.entry(addr).or_default();
                    prev.storage.extend(delta.storage.drain());
                    std::mem::swap(&mut prev.storage, &mut delta.storage);
                    *prev = delta;
                } else {
                    state.remove(&addr);
                }
            }
            let output = result.output.ok_or("exceptional EVM halt")?;
            print!(
                "{} {} {}",
                u8::from(result.receipt.status.coerce_status()),
                hex::encode(output),
                result.receipt.cumulative_gas_used
            );
            for log in result.receipt.logs {
                let trade = keccak256(b"Trade(uint64,uint64,uint64)");
                if log.address != exchange || log.data.topics() != [trade] {
                    return Err("unexpected log".into());
                }
                print!(" {}", hex::encode(log.data.data));
            }
            println!();
        }
        println!();
    }
    Ok(())
}
