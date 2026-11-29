"""Recompute fixed-chain D=3 header IDs and CLOB roots using the independent model."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "independent"))
from oracle import Model, digest

DELAY = 3
MAX_DRAIN = 12


def u64(value):
    return struct.pack(">Q", value)


def checked(condition, message):
    if not condition:
        raise ValueError(message)


def expected_chain(app, tip, body_directory="inbox"):
    raw_manifest = (app / "manifest.json").read_bytes()
    manifest_hash = sha256(raw_manifest).digest()
    manifest = json.loads(raw_manifest)
    bodies = manifest["payload_sha256"]
    checked(manifest["version"] == 1 and 0 < manifest["markets"] <= 64, "unexpected manifest")
    checked(0 <= tip <= len(bodies) + MAX_DRAIN, "tip outside finite testnet schedule")

    model = Model(manifest["funding"], manifest["markets"])
    for entry in manifest["initial"]:
        command = entry["command"]
        outcome = model.execute(entry["market"], command)
        checked("Placed" in outcome and "Place" in command, "invalid genesis placement")
    genesis = sha256(b"clob-rs/genesis/1\0" + manifest_hash).hexdigest()
    chain = [{
        "height": 0, "block_id": genesis, "state_root": digest(model.snapshot(2)),
        "receipts_root": digest([]), "fills": 0, "commands": 0,
    }]
    position = 0
    for height in range(1, tip + 1):
        if height <= len(bodies):
            body = (app / body_directory / f"{height}.json").read_bytes()
            checked(sha256(body).hexdigest() == bodies[height - 1], f"body digest at {height}")
        else:
            body = b"[]"
        batch = json.loads(body)
        checked(isinstance(batch, list), f"body {height} is not an array")
        target = height - DELAY
        anchor = b"\0"
        if target >= 0:
            older = chain[target]
            anchor = b"\x01" + u64(target) + b"".join(
                bytes.fromhex(older[field]) for field in ("block_id", "state_root", "receipts_root")
            )
        parent = bytes.fromhex(chain[-1]["block_id"])
        preimage = b"clob-rs/block/1\0" + manifest_hash + u64(height) + parent + sha256(body).digest() + anchor
        receipts = []
        fills = 0
        for entry in sorted(batch, key=lambda entry: "Cancel" not in entry["command"]):
            market, command = entry["market"], entry["command"]
            order_id = next(iter(command.values()))["id"]
            outcome = model.execute(market, command)
            if isinstance(outcome, dict) and "Placed" in outcome:
                fills += len(outcome["Placed"]["fills"])
            receipts.append({"market": market, "receipt": {"position": position, "id": order_id, "outcome": outcome}})
            position += 1
        chain.append({
            "height": height, "block_id": sha256(preimage).hexdigest(),
            "state_root": digest(model.snapshot(2)), "receipts_root": digest(receipts),
            "commands": len(receipts), "fills": fills,
        })
    return chain


def check_events(events, chain, require_through):
    first = {}
    for event in events:
        kind = event["kind"]
        if kind not in ("ordered", "executed", "verified"):
            continue
        height = event["height"]
        checked(type(height) is int and 0 <= height < len(chain), "event out of range")
        expected = chain[height]
        checked(event["block_id"] == expected["block_id"], f"{kind} block ID at {height}")
        timestamp = event["mono_ns"]
        checked(type(timestamp) is int and timestamp >= 0, "invalid monotonic timestamp")
        if kind in ("executed", "verified"):
            for field in ("state_root", "receipts_root", "fills"):
                checked(event[field] == expected[field], f"{kind} {field} at {height}")
        if kind == "verified":
            checked(event["anchor_height"] == height + DELAY, f"verified anchor height at {height}")
            checked(event["anchor_id"] == chain[height + DELAY]["block_id"], f"verified anchor ID at {height}")
            for dependency in (("ordered", height), ("executed", height), ("ordered", height + DELAY)):
                checked(dependency in first and first[dependency] <= timestamp, f"premature verification at {height}: {dependency}")
        key = (kind, height)
        first[key] = min(first.get(key, timestamp), timestamp)
    for height in range(1, require_through + 1):
        for kind in ("executed", "ordered", "verified"):
            checked((kind, height) in first, f"missing {kind} at {height}")
    return {kind: len([key for key in first if key[0] == kind]) for kind in ("ordered", "executed", "verified")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path, help="validator input directory containing manifest.json and inbox/")
    parser.add_argument("--through", type=int, required=True, help="last data height required to be fully confirmed")
    parser.add_argument("--tip", type=int, help="maximum derived height, including drain")
    parser.add_argument("--events", nargs="*", type=Path, default=[])
    args = parser.parse_args()
    logs = [[json.loads(line) for line in path.read_text().splitlines() if line] for path in args.events]
    tip = args.tip if args.tip is not None else args.through + DELAY
    checked(args.through >= 0, "negative data height")
    for rows in logs:
        tip = max(tip, max((e["height"] for e in rows if e["kind"] in ("ordered", "executed", "verified")), default=0))
    chain = expected_chain(args.app, tip)
    summaries = [check_events(rows, chain, args.through) for rows in logs]
    print(json.dumps({"headers": chain, "verified_event_logs": summaries}, indent=2))


if __name__ == "__main__":
    main()
