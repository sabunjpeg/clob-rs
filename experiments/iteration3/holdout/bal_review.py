"""Reconstruct the independent native receipt projection and recover each distinct signed input."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from eth_account import Account

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "experiments/scheduling"))
from generate import make_trace


def require(condition, message):
    if not condition:
        raise ValueError(message)


def canonical(obj):
    return json.dumps(obj, separators=(",", ":"), sort_keys=True).encode()


def digest(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def native_result(executable, seed, size, trace_digest):
    trace = make_trace("uniform", seed)
    remaining = size
    batches = []
    for batch in trace["batches"]:
        chunk = batch[:remaining]
        remaining -= len(chunk)
        batches.append(chunk)
        if not remaining:
            break
    trace["batches"] = batches
    require(remaining == 0 and digest(trace) == trace_digest, "incorrect native input")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "trace.json"
        path.write_bytes(canonical(trace))
        return json.loads(subprocess.check_output([executable, "replay", path, "seq", "1"]))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("evidence", type=Path, help="published BAL collection")
    p.add_argument("native", type=Path, help="pinned native scheduler executable")
    args = p.parse_args()
    manifest = json.loads((args.evidence / "manifest.json").read_bytes())
    require(hashlib.sha256(args.native.read_bytes()).hexdigest() == manifest["binary_sha256"]["native"], "native identity")
    raw = (args.evidence / "observations.jsonl").read_bytes().splitlines()
    rows = [json.loads(line) for line in raw]
    seeds, sizes = (1009, 1013, 1019), (32, 128)
    require(len(rows) == 6 and {(r["seed"], r["size"]) for r in rows} == {(s,n) for s in seeds for n in sizes}, "grid")
    signed = {}
    metrics = {n: {key: [] for key in ("recording", "receiver", "bytes", "total")} for n in sizes}
    for row in rows:
        seed, size = row["seed"], row["size"]
        truth = native_result(args.native, seed, size, row["trace_sha256"])
        require(truth["state_sha256"] == row["native_state_sha256"]
                and truth["receipts_sha256"] == row["native_receipts_sha256"], "native outputs")
        statuses = []
        for receipt in truth["receipts"]:
            outcome = receipt["receipt"]["outcome"]
            ok = isinstance(outcome, str) or "Rejected" not in outcome
            fills = outcome.get("Placed", {}).get("fills", []) if isinstance(outcome, dict) else []
            statuses.append([ok, fills])
        forks = {}
        for node in row["nodes"]:
            fork = node["fork"]
            path = args.evidence / f"{seed}-{size}-{fork}.json.gz"
            encoded = path.read_bytes()
            require(hashlib.sha256(encoded).hexdigest() == node["archive_sha256"], "wire archive")
            archive = json.loads(gzip.decompress(encoded))
            payloads = [archive["setup"], *archive["siblings"]]
            for payload in payloads:
                for tx in payload["executionPayload"]["transactions"]:
                    if tx not in signed:
                        signed[tx] = Account.recover_transaction(tx).lower()
            forks[fork] = {n["cache"]: n for n in node["rows"]}
            require(set(forks[fork]) == {"first","repeat"}, "sibling arms")
            for n in node["rows"]:
                receivers = n["receivers"]
                modes = {"serial"} if fork == "osaka" else {"serial", "default"}
                require(set(receivers) == modes, "receiver arms")
                for rec in receivers.values():
                    result = rec["verified"]
                    require(result["state_sha256"] == truth["state_sha256"] and
                            result["ordered_status_fills_sha256"] == digest(statuses), "economic projection")
                    require(result["receipt_gas_sum"] == receivers["serial"]["verified"]["receipt_gas_sum"], "receiver gas")
                    if fork == "osaka":
                        require(result["gas_used"] == result["receipt_gas_sum"], "Osaka receipt gas")
        require(set(forks) == {"amsterdam", "osaka"}, "fork arms")
        first = forks["amsterdam"]["first"]
        core = {arm: next(r for r in values if r["cache"] == "first") for arm,values in row["core"].items()}
        metrics[size]["recording"].append(core["on"]["elapsed_ns"] / core["off"]["elapsed_ns"])
        metrics[size]["receiver"].append(first["receivers"]["default"]["validation"]["wall_ns"] /
                                         first["receivers"]["serial"]["validation"]["wall_ns"])
        metrics[size]["bytes"].append(first["bal"]["bytes"])
        metrics[size]["total"].append(forks["amsterdam"]["repeat"]["receivers"]["default"]["builder_plus_receiver_ns"] /
                                      forks["osaka"]["repeat"]["receivers"]["serial"]["builder_plus_receiver_ns"])
    for measures in metrics.values():
        for values in measures.values():
            values.sort()
    expected_signer = "0x7a10a391027593f3c58d66484ceb8d010b0275a9"
    require(set(signed.values()) == {expected_signer}, "unexpected EIP-155 signer")
    print(json.dumps(dict(native_inputs=len(rows), transaction_signer=expected_signer,
                          unique_signed_transactions=len(signed), metrics_sorted_by_seed_ratio=metrics), indent=2))


if __name__ == "__main__":
    main()
