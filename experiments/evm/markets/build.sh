#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
# Reuse the verified Solar toolchain as installed by the original build.
experiments/evm/build.sh
mkdir -p target/evm-tools/v2
patch --silent --output=target/evm-tools/v2/ExchangeV2.sol experiments/evm/Exchange.sol \
    < experiments/evm/markets/ExchangeV2.patch
target/evm-tools/solar-x86_64-unknown-linux-gnu/solar -j 1 --evm-version cancun -O gas \
    --emit abi,bin,bin-runtime,hashes target/evm-tools/v2/ExchangeV2.sol >target/evm-tools/v2/compiled.json
CARGO_TARGET_DIR=target/evm-build cargo build --example market_replay -j1 --release --locked \
    --manifest-path experiments/evm/Cargo.toml
cargo build --release --locked -j1 --manifest-path experiments/scheduling/Cargo.toml
