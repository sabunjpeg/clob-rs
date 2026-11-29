#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
scratch=target/evm-tools
mkdir -p "$scratch"
archive="$scratch/solar.tar.gz"
asset=solar-x86_64-unknown-linux-gnu
if [[ ! -f "$archive" ]]; then
    curl --fail --location --retry 2 --output "$archive" \
        "https://github.com/paradigmxyz/solar/releases/download/v0.3.1/$asset.tar.gz"
fi
echo "0a620c9da5918c773a8630a8a25da83ee2b6101dcf53b7eea304af96b41e8b4a  $archive" | sha256sum -c -
tar -xzf "$archive" -C "$scratch" "$asset/solar"
"$scratch/$asset/solar" --version
"$scratch/$asset/solar" -j 1 --evm-version cancun -O gas --emit abi,bin,bin-runtime,hashes \
    experiments/evm/Exchange.sol > "$scratch/compiled.json"
CARGO_TARGET_DIR=target/evm-build cargo build -j 1 --release --locked --manifest-path experiments/evm/Cargo.toml
