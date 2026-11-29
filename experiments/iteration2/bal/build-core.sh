#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
checkout=${1:?provide evm2 checkout directory}
pin=66687c18b34d3bdbb899f5eb7605070615c03475
if ! git -C "$checkout" rev-parse --git-dir >/dev/null 2>&1; then
    git clone https://github.com/DaniPopes/evm2.git "$checkout"
fi
git -C "$checkout" checkout --detach "$pin"
cp "$here/generation.rs" "$checkout/crates/evm2/examples/clob_bal.rs"
cd "$checkout"
export CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-1} CARGO_PROFILE_RELEASE_LTO=false
cargo +1.100.1 build --release --locked -p evm2 --no-default-features --features std,block,serde --example clob_bal
