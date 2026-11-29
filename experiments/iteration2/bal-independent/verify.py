"""Independently reconstruct wire inputs, paired boundaries, BAL sizes and the preregistered grid."""
import argparse
import csv
import gzip
import hashlib
import itertools
import json
from pathlib import Path
import statistics
import sys
from eth_utils import keccak
import rlp

ROOT = Path(__file__).resolve().parents[3]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "experiments/scheduling"))
from generate import make_trace

GRID = set(itertools.product((41, 43, 47, 53, 59, 61), (32, 128)))
CACHES = {"first", "repeat"}
FORKS = {"osaka", "amsterdam"}


def require(check, message):
    if not check:
        raise ValueError(message)


def compact(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def number(value):
    return int.from_bytes(value, "big")


def calldata(signature, fields):
    return keccak(text=signature)[:4] + b"".join(int(v).to_bytes(32, "big") for v in fields)


def command(entry):
    market = entry["market"]
    op, value = next(iter(entry["command"].items()))
    prefix = [market, value["id"], value["owner"]]
    if op == "Cancel":
        return calldata("cancel(uint64,uint64,uint64)", prefix)
    return calldata("place(uint64,uint64,uint64,bool,uint64,uint64,bool)",
                    prefix + [value["side"] == "Buy", value["price"], value["quantity"], value["tif"] == "Gtc"])


def verify_input(seed, size, setup, measured):
    trace = make_trace("uniform", seed)
    expected = [calldata("fund(uint64,uint64,uint64)", [row["owner"], row["base"], row["quote"]]) for row in trace["funding"]]
    expected += [command(e) for e in trace["initial"]]
    require(len(setup) == len(expected) == 132 and len(measured) == size, "transaction count")
    remaining = size
    for batch in trace["batches"]:
        prefix = batch[:remaining]
        expected.extend(command(e) for e in sorted(prefix, key=lambda e: "Place" in e["command"]))
        remaining -= len(prefix)
        if not remaining:
            break
    for i, (raw, data) in enumerate(zip(setup+measured, expected, strict=True)):
        fields = rlp.decode(bytes.fromhex(raw[2:]))
        nonce, price, limit, to, value, payload, v, r, s = fields
        require(number(nonce) == i and number(price) == 2_000_000_000 and number(limit) == 1_000_000, "signed parameters")
        require(to == bytes([0x12])*20 and number(value) == 0 and payload == data, "signed calldata")
        require((number(v)-35)//2 == 733177 and number(r)>0 and number(s)>0, "signed chain id")


def verify_panel(directory, order):
    m = json.loads((directory/"manifest.json").read_bytes())
    require(m["status"] == "complete" and m["order"] == order and m["source_status"] == "", "incomplete or modified collection")
    require(len(m["matrix"]) == len(GRID) and {tuple(k) for k in m["matrix"]} == GRID, "manifest matrix")
    require(m["affinity"] == [0,1,2,3] and m["cpu_quota"] == "400000 100000", "resource budget")
    rows = [json.loads(line) for line in (directory/"observations.jsonl").read_bytes().splitlines()]
    require([(r["seed"], r["size"]) for r in rows] == [tuple(k) for k in m["matrix"]], "row order / complete grid")
    invariants = {}
    ratios = {}
    for row in rows:
        seed,size = row["seed"],row["size"]
        core = {k: {r["cache"]:r for r in v} for k,v in row["core"].items()}
        require(set(core) == {"on","off"} and all(len(l) == 2 for l in row["core"].values()), "core grid")
        identity = [row[k] for k in ("trace_sha256","setup_signed_sha256","measured_signed_sha256","native_state_sha256","native_receipts_sha256","native_counts")]
        require(identity[-1]["commands"] == size, "native count")
        forks = {}
        authenticated = None
        require(len(row["nodes"]) == 2 and {n["fork"] for n in row["nodes"]} == FORKS, "fork grid")
        for n in sorted(row["nodes"], key=lambda n:n["fork"]):
            fork = n["fork"]
            blob = (directory/f"{seed}-{size}-{fork}.json.gz").read_bytes()
            require(sha(blob) == n["archive_sha256"], "archive checksum")
            archive = json.loads(gzip.decompress(blob))
            require(("amsterdamTime" in archive["genesis"]["config"]) == (fork == "amsterdam"), "fork config")
            setup = archive["setup"]["executionPayload"]
            require(setup["parentHash"] == n["genesis"] and setup["blockHash"] == n["parent"], "setup parent")
            siblings = [e["executionPayload"] for e in archive["siblings"]]
            require(len(siblings) == 2 and [p["extraData"] for p in siblings] == ["0x01","0x02"], "sibling choice")
            require({k for k in siblings[0] if siblings[0][k] != siblings[1][k]} == {"extraData","blockHash"}, "sibling contents")
            tx_groups = (setup["transactions"],siblings[0]["transactions"])
            if authenticated is None:
                verify_input(seed, size, *tx_groups)
                authenticated = tx_groups
            require(authenticated == tx_groups and [sha(compact(g)) for g in tx_groups] == identity[1:3], "cross-fork signed identity")
            require(len(n["rows"]) == 2 and [r["cache"] for r in n["rows"]] == ["first","repeat"], "node cache grid")
            identity.append(n["archive_sha256"])
            forks[fork] = {}
            for payload, node in zip(siblings,n["rows"],strict=True):
                cache = node["cache"]
                require(payload["parentHash"] == setup["blockHash"] and payload["blockHash"] == node["payload_hash"], "parent and block hash")
                require(len(compact(payload)) == node["payload_json_bytes"], "payload bytes")
                expected_modes = {"serial","default"} if fork == "amsterdam" else {"serial"}
                require(set(node["receivers"]) == expected_modes, "receiver arm set")
                if fork == "amsterdam":
                    raw = bytes.fromhex(payload["blockAccessList"][2:])
                    accounts = rlp.decode(raw)
                    require(node["bal"] == {"bytes":len(raw),"keccak":"0x"+keccak(raw).hex(),"accounts":len(accounts),
                        "storage_changesets":sum(len(a[1]) for a in accounts), "storage_reads":sum(len(a[2]) for a in accounts)}, "encoded BAL")
                else:
                    require("blockAccessList" not in payload and node["bal"]["bytes"] == 0, "pre-activation payload")
                for mode, receiver in sorted(node["receivers"].items()):
                    r = receiver["validation"]
                    v = receiver["verified"]
                    require(r["wall_ns"]+node["builder"]["wall_ns"] == receiver["builder_plus_receiver_ns"], "wall boundary")
                    require(r["node_cpu_ns"]+node["builder"]["node_cpu_ns"] == receiver["builder_plus_receiver_cpu_ns"], "CPU boundary")
                    require(all(r["reth_metric_deltas"][k] == 1 for k in ["reth_sync_execution_execution_histogram_count",
                        "reth_sync_block_validation_total_duration_count"]), "fresh validation")
                    require(v["state_root"] == payload["stateRoot"] and v["receipts_root"] == payload["receiptsRoot"] and
                       v["state_sha256"] == row["native_state_sha256"] and v["gas_used"] == int(payload["gasUsed"],16), "state/receipt roots")
                    identity.append(v)
                forks[fork][cache] = node
        for cache in sorted(CACHES):
            on,off = core["on"][cache],core["off"][cache]
            require(on["gas_sum"] == off["gas_sum"] and on["bal_bytes"] > 0 and off["bal_bytes"] == 0, "core toggle")
            require(all(r["state_sha256"] == identity[3] and r["receipts_sha256"] == identity[4] for r in (on,off)), "core complete outputs")
            identity.extend([on["bal_hash"],on["bal_bytes"],on["gas_sum"]])
            am,osaka = forks["amsterdam"][cache],forks["osaka"][cache]
            ar,sr,osr = am["receivers"]["default"],am["receivers"]["serial"],osaka["receivers"]["serial"]
            data = {"generation-on/off":on["elapsed_ns"]/off["elapsed_ns"],
                    "builder-Amsterdam/Osaka":am["builder"]["wall_ns"]/osaka["builder"]["wall_ns"],
                    "receive-Amsterdam-default/serial":ar["validation"]["wall_ns"]/sr["validation"]["wall_ns"],
                    "receive-Amsterdam-default/Osaka-serial":ar["validation"]["wall_ns"]/osr["validation"]["wall_ns"],
                    "sum-Amsterdam-default/Osaka-serial":ar["builder_plus_receiver_ns"]/osr["builder_plus_receiver_ns"]}
            for key, value in data.items():
                ratios[seed,size,cache,key] = value
        invariants[seed,size] = compact(identity)
    return m,invariants,ratios


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("original", type=Path)
    p.add_argument("independent", type=Path)
    p.add_argument("summary", type=Path)
    args = p.parse_args()
    m,a,x = verify_panel(args.original,7928)
    n,b,y = verify_panel(args.independent,8862)
    for key in ("commit","binary_sha256","reth","runtime_sha256","evm2_commit","cpu_model","affinity","cpu_quota","memory_limit"):
        require(m[key] == n[key], "collection mismatch "+key)
    require(a == b and x.keys() == y.keys(), "cross-run payload/projection mismatch")
    with args.summary.open("w") as f:
        w = csv.writer(f)
        w.writerow(["commands","cache","measure","collection","seeds","median_ratio","min_ratio","max_ratio"])
        for size,cache,key in sorted({(s,c,k) for _,s,c,k in x}):
            for label,run in (("primary",x),("independent",y)):
                values = [v for (_,s,c,k),v in run.items() if (s,c,k)==(size,cache,key)]
                require(len(values) == 6, "unit count")
                w.writerow([size,cache,key,label,6,*[f"{z:.6f}" for z in (statistics.median(values),min(values),max(values))]])
    print(f"Verified {len(a)} paired inputs, {len(x)} per-seed ratios per run and 24 identical wire archives.")


if __name__ == "__main__":
    main()
