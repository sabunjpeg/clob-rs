#!/usr/bin/env bash
set -euo pipefail
# Supply a new destination to keep other worktrees and existing edits intact.
out=${1:?usage: build.sh NEW_DIRECTORY}
mkdir "$out"
out=$(cd "$out" && pwd)
files=$(cd "$(dirname "$0")" && pwd)
upstream=e94b0e3df9c0c1b983ed3e4d78b3aefb0b5b7cc0
git -C "$out" init -q
git -C "$out" fetch --depth 1 https://github.com/risechain/pevm "$upstream"
git -C "$out" checkout -q --detach FETCH_HEAD
git -C "$out" apply "$files/observe-output.patch" "$files/benchmark-access.patch"
mkdir -p "$out/crates/pevm/src/bin"
cp "$files/clob_probe.rs" "$files/pevm_measure.rs" "$out/crates/pevm/src/bin/"
cp "$files/../../crates/clob-rs-core/src/types.rs" "$out/crates/pevm/src/clob_types.rs"
(cd "$out" && CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-1} CARGO_PROFILE_RELEASE_LTO=false \
  CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 cargo +1.100.1 build --locked --release -p pevm --bin clob_probe --bin pevm_measure)
