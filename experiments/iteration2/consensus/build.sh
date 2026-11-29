#!/usr/bin/env bash
# Build the real QUIC validator at the locked upstream source in a fresh directory.
set -euo pipefail
if [[ $# != 2 ]]; then
    echo "usage: build.sh FRESH_SCRATCH_DIR LIBCLOB_PIPELINE_EVAL_SO" >&2
    exit 2
fi
source_dir="$(cd "$(dirname "$0")" && pwd)"
stage="$1"
library="$(realpath "$2")"
test -f "$library"
test "$(basename "$library")" = libclob_pipeline_eval.so
mkdir "$stage"
stage="$(cd "$stage" && pwd)"
pin=9c0694bae302c062609e425436fad4cf710b7fd7
git clone --quiet "${HOTSTUFF_REPO:-https://github.com/dshulyak/hotstuff2}" "$stage/source"
git -C "$stage/source" checkout -q --detach "$pin"
test "$(git -C "$stage/source" rev-parse HEAD)" = "$pin"
git -C "$stage/source" apply "$source_dir/validator.patch"
cp "$source_dir/application.rs" "$stage/source/src/application.rs"
cd "$stage/source"
export LIBRARY_PATH="$(dirname "$library")${LIBRARY_PATH:+:$LIBRARY_PATH}"
export LD_LIBRARY_PATH="$(dirname "$library")${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$stage/target}"
profile="${CLOB_BUILD_PROFILE:-release}"
case "$profile" in
    dev) output=debug ;;
    release) output=release ;;
    *) echo "CLOB_BUILD_PROFILE must be dev or release" >&2; exit 2 ;;
esac
cargo +1.79.0 build --locked --jobs "${CLOB_BUILD_JOBS:-1}" -p example --profile "$profile"
cp "$CARGO_TARGET_DIR/$output/example" "$stage/clob-quic-validator"
cargo +1.79.0 test --locked -j1 -p hotstuff2 --lib application::tests::reject_bad_application_inputs_and_bound_delayed_work -- --exact
sha256sum "$stage/clob-quic-validator" "$library" "$source_dir/application.rs" "$source_dir/validator.patch" | tee "$stage/SHA256SUMS"
