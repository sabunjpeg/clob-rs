"""Time direct native evaluation on prepared real batches, then check every result."""
import argparse
import ctypes as ct
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from run import HEIGHTS, PRELUDE, ROOT, SEEDS
sys.path.insert(0, str(ROOT / "experiments/consensus/native-evaluator"))
from check import load, sentinels


def profile(lib, directory, output):
    config = json.loads((directory / "config.json").read_bytes())
    oracle = json.loads((directory / "oracle.json").read_bytes())
    manifest = (directory / "manifest.json").read_bytes()
    if hashlib.sha256(manifest).hexdigest() != config["manifest_sha256"]:
        raise ValueError("manifest mismatch")
    a, b = sentinels()
    count = ct.c_uint64()
    handle = lib.clob_eval_new(manifest, len(manifest), a, b)
    if not handle or bytes(a).hex() != oracle[0]["state_root"] or bytes(b).hex() != oracle[0]["receipts_root"]:
        raise ValueError("native genesis mismatch")
    try:
        for h in range(1, HEIGHTS + 1):
            raw = (directory / "bodies" / f"{h}.json").read_bytes()
            refs = (handle, raw, len(raw), a, b, ct.byref(count))
            cpu = time.thread_time_ns()
            start = time.perf_counter_ns()
            status = lib.clob_eval_block(*refs)
            wall = time.perf_counter_ns() - start
            thread = time.thread_time_ns() - cpu
            row = dict(seed=config["seed"], batch_size=config["batch_size"], height=h,
                       manifest_sha256=config["manifest_sha256"], state_root=bytes(a).hex(),
                       receipts_root=bytes(b).hex(), fills=count.value, body_bytes=len(raw),
                       native_wall_ns=wall, thread_cpu_ns=thread, warmup=h <= PRELUDE)
            ok = status == 0 and all(row[k] == oracle[h][k] for k in ("state_root", "receipts_root", "fills"))
            row["status"] = "complete" if ok else "failed"
            output.write(json.dumps(row, separators=(",", ":")) + "\n")
            if not ok:
                raise ValueError(f"native mismatch {directory} height {h}")
    finally:
        lib.clob_eval_free(handle)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("library", type=Path)
    p.add_argument("inputs", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    lib = load(args.library)
    manifest = dict(source=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                    library_sha256=hashlib.sha256(args.library.read_bytes()).hexdigest(),
                    affinity=sorted(os.sched_getaffinity(0)), elapsed_clock="perf_counter_ns",
                    cpu_clock="thread_time_ns", rows=9*HEIGHTS, status="incomplete")
    try:
        with (args.output / "observations.jsonl").open("x") as out:
            for i, seed in enumerate(SEEDS):
                sizes = [32, 256, 1024]
                for size in sizes[i:] + sizes[:i]:
                    profile(lib, args.inputs / f"{seed}-{HEIGHTS}-{size}", out)
        manifest["status"] = "complete"
    finally:
        (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
