"""Run the pinned production policy against exact native v2 oracle prefixes and normalized application IDs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT/"experiments/scheduling"))
from generate import make_trace


def wire(value):
    return json.dumps(value, separators=(",", ":")).encode()


def digest(value):
    return hashlib.sha256(value).digest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def canonical_receipt(row):
    # CLI pretty-prints its enclosing JSON object through a map; reassemble the
    # typed receipt fields in the same declaration order used by the wire hash.
    r = row["receipt"]
    outcome = r["outcome"]
    if isinstance(outcome, dict) and "Placed" in outcome:
        v = outcome["Placed"]
        fills = [{k: f[k] for k in ("maker","price","quantity")} for f in v["fills"]]
        outcome = {"Placed": {"fills": fills, "rested": v["rested"], "expired": v["expired"]}}
    return {"market": row["market"], "receipt": {"position": r["position"], "id":r["id"], "outcome":outcome}}


def run_case(args, label, trace, temp, manifest_bytes=None):
    bodies = [wire(batch) for batch in trace["batches"]]
    if manifest_bytes is None:
        manifest_bytes = wire({"version": 1, "markets": trace["markets"], "funding": trace["funding"],
                        "initial": trace.get("initial", []), "payload_sha256": [digest(b).hex() for b in bodies]})
    path, manifest_path = temp/"trace.json", temp/"manifest.json"
    path.write_bytes(wire(trace))
    manifest_path.write_bytes(manifest_bytes)
    env = dict(os.environ, CLOB_POLICY_TRACE=str(path), CLOB_POLICY_MANIFEST=str(manifest_path))
    lines = subprocess.check_output([args.policy, "--nocapture"], env=env, text=True).splitlines()
    [result] = [json.loads(l.removeprefix("CLOB_POLICY_OBSERVATION ")) for l in lines if l.startswith("CLOB_POLICY_OBSERVATION ")]
    m = digest(manifest_bytes)
    zero = digest(b"clob-rs/genesis/1\0" + m)
    require(result["manifest_sha256"] == "0x" + m.hex() and result["genesis_id"] == "0x"+zero.hex(), "domain mismatch")
    n = len(bodies)
    expected = json.loads(subprocess.check_output([args.oracle, "replay", path, "seq", "1"]))
    native_receipts = [canonical_receipt(r) for r in expected["receipts"]]
    require(digest(wire(native_receipts)).hex() == expected["receipts_sha256"], "canonical receipt encoding")
    genesis_state = bytes.fromhex(expected["initial_state_sha256"])
    def raw(field):
        return bytes.fromhex(field.removeprefix("0x"))
    require(raw(result["genesis_state"]) == genesis_state, "genesis state")
    require(raw(result["state"]).hex() == expected["state_sha256"] and raw(result["all_receipts"]).hex() == expected["receipts_sha256"], "full replay")
    require(len(result["blocks"]) == n+3 and result["commands"] == len(expected["receipts"]), "incomplete application")
    ids = [zero]
    states = [genesis_state]
    receipts = [digest(wire([]))]
    position = 0
    for h, (b, row) in enumerate(zip(bodies+[b"[]"]*3, result["blocks"], strict=True), 1):
        count = len(json.loads(b))
        target = h-3 if h >= 3 else None
        anchor = b"\x00" if target is None else b"\x01" + target.to_bytes(8, "big") + ids[target] + states[target] + receipts[target]
        block_id = digest(b"clob-rs/block/1\0" + m + h.to_bytes(8, "big") + ids[-1] + digest(b) + anchor)
        require(row["height"] == h and row["anchor"] == target and row["commands"] == count, "header/body size")
        require(raw(row["body_sha256"]) == digest(b) and raw(row["parent"]) == ids[-1] and raw(row["block_id"]) == block_id, "app ID")
        batch_receipts = digest(wire(native_receipts[position:position+count]))
        require(raw(row["ordered_block_receipts"]) == batch_receipts, "ordered receipts")
        # Validate each state root against a newly initialized independent CLI replay.
        if h <= n:
            path.write_bytes(wire(dict(trace, batches=trace["batches"][:h])))
            prefix = json.loads(subprocess.check_output([args.oracle, "replay", path, "seq", "1"]))
            state = bytes.fromhex(prefix["state_sha256"])
        else:
            state = states[-1]
        require(raw(row["state"]) == state, "prefix state")
        ids.append(block_id)
        states.append(state)
        receipts.append(batch_receipts)
        position += count
    require(result["committed_lookup_control"] and result["branch_lookup_control"], "branch/finalized cache")
    require(result["mismatch_controls"] == 3*(n+1) and result["unavailable_controls"] == n+1, "missing controls")
    return {"case": label, "trace_sha256": digest(wire(trace)).hex(), "observation": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--oracle", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--trace", type=Path, help="one externally matched trace")
    parser.add_argument("--manifest", type=Path, help="use exact external manifest bytes with --trace")
    args = parser.parse_args()
    if args.manifest and not args.trace:
        parser.error("--manifest requires --trace")
    cases = [(args.trace.stem, json.loads(args.trace.read_bytes()))] if args.trace else [
        ("shared-collateral", json.loads((ROOT/"experiments/evm/markets/shared-collateral.json").read_bytes())),
        *[(s + "-41", make_trace(s, 41)) for s in ("uniform", "hot", "shared")]]
    with tempfile.TemporaryDirectory() as name, args.out.open("x") as out:
        for label, trace in cases:
            row = run_case(args, label, trace, Path(name), args.manifest.read_bytes() if args.manifest else None)
            out.write(json.dumps(row, separators=(",", ":")) + "\n")
            out.flush()


if __name__ == "__main__":
    main()
