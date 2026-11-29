"""Measure an elected proposer's outage or research peer UDP traffic on a fresh roster."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import tempfile
import time

from cluster_c import MonadNodes, archive_public, common


def traced_binary(binary, directory, root):
    wrapper = root / "traced-validator"
    target, prefix = map(shlex.quote, map(str, (binary, directory / "udp")))
    wrapper.write_text(f"""#!/bin/sh
case "$1" in
  run) node="$3" ;;
  -i) node="${{2#node}}" ;;
  *) exec {target} "$@" ;;
esac
exec strace -D -ff -qq -ttt -T -s 0 -v -yy -e trace=sendto,sendmsg,sendmmsg -o {prefix}."$node" -- {target} "$@"
""")
    wrapper.chmod(0o700)
    return wrapper


def run(args, report, root):
    cfg = json.loads((args.inputs / "config.json").read_bytes())
    n = cfg["heights"]
    manifest = (args.inputs / "manifest.json").read_bytes()
    oracle = (args.inputs / "oracle.json").read_bytes()
    bodies = [(args.inputs / "bodies" / f"{i}.json").read_bytes() for i in range(1, n + 1)]
    if (hashlib.sha256(manifest).hexdigest() != cfg["manifest_sha256"]
            or hashlib.sha256(oracle).hexdigest() != cfg["oracle_sha256"]
            or [hashlib.sha256(b).hexdigest() for b in bodies] != json.loads(manifest)["payload_sha256"]):
        raise ValueError("Input bytes do not match the frozen fixture")
    report["input"] = cfg
    factory, archive = ((common.Nodes, common.archive_certificates) if args.arm == "B"
                        else (MonadNodes, archive_public))
    binary = args.binary.resolve()
    if args.case == "bandwidth":
        path = args.out.resolve() / "trace"
        path.mkdir()
        binary = traced_binary(binary, path, root)
    nodes = factory(root, binary, "overlap", manifest, "150ms")
    obs = common.Observer(nodes, json.loads(oracle))
    report.update(peers=nodes.address, phases=[], arrivals=[])

    def mark(name):
        report["phases"].append(dict(name=name, mono_ns=common.CLOCK(), unix_ns=time.time_ns()))

    def wait(name, predicate, offline=None):
        deadline = time.monotonic() + args.timeout
        while True:
            obs.poll()
            if any(p.poll() is not None for i, p in nodes.processes.items() if i != offline):
                raise RuntimeError(f"Validator exited before {name}")
            value = predicate()
            if value:
                mark(name)
                return value
            if time.monotonic() > deadline:
                raise TimeoutError(name)
            time.sleep(.001)

    def election():
        for row in reversed(obs.rows):
            e = row["event"]
            if e["kind"] != "body_stalled" or e.get("height") != 1 or not e.get("missing"):
                continue
            i = row["node"]
            if args.arm == "B":
                # Before H1 is released no rival can sign a valid H1 proposal.
                # A B node can first reach this gate only via its elected proposer.
                return {"node": i, "witness": e}
            path = root / f"node{i}" / "protocol.jsonl"
            if path.exists():
                attempts = [json.loads(line) for line in path.read_bytes().splitlines(keepends=True)
                            if line.endswith(b"\n")]
                seen = [x for x in attempts if x["kind"] == "CreateProposal"]
                if seen:
                    return {"node": i, "witness": seen[-1], "application": e}
        return None

    def release(lo, hi):
        for h in range(lo, hi + 1):
            report["arrivals"].append(common.body_release(nodes, bodies, h, common.CLOCK()))

    try:
        for i in range(4):
            nodes.start(i)
        elected = wait("proposal_waiting_for_h1", election)
        if any(k[1] == 1 for k in obs.seen):
            raise ValueError("H1 observed before release")
        victim = None
        if args.case == "leader":
            report["election"] = elected
            victim = elected["node"]
            nodes.processes[victim].kill()
            nodes.processes[victim].wait(timeout=3)
            mark("elected_proposer_killed")
        mark("begin_workload")
        release(1, 15)
        wait("quorum_verified_h8", lambda: ("verified", 8) in obs.quorum, victim)
        if victim is not None:
            if victim in obs.seen["verified", 8]:
                raise ValueError("Offline proposer supplied a verified response")
            nodes.start(victim)
            mark("proposer_relaunched")
        release(16, n)
        wait("all_verified_last_height", lambda: len(obs.seen.get(("verified", n), {})) == 4)
        if any(len(obs.seen.get(("verified", h), {})) != 4 for h in range(1, n + 1)):
            raise ValueError("Finalized prefix is incomplete on one or more replicas")
        report["status"] = "complete"
    finally:
        nodes.stop()
        report["launches"] = nodes.launches
        common.write(args.out / "quorum.json", [dict(kind=k, height=h, observed_ns=t)
                                                 for (k,h),t in obs.quorum.items()])
        with gzip.open(args.out / "events.jsonl.gz", "wt") as f:
            for r in obs.rows:
                f.write(json.dumps(r, separators=(",", ":"))+"\n")
        archive(nodes, args.out / "certificates")
        if report["status"] != "complete":
            for i in range(4):
                p = root / f"node{i}.log"
                if p.exists():
                    shutil.copyfile(p, args.out / p.name)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("case", choices=["leader", "bandwidth"])
    p.add_argument("arm", choices=["B", "C"])
    for name in ("binary", "library", "inputs", "out"):
        p.add_argument(name, type=Path)
    p.add_argument("--timeout", type=float, default=60)
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    os.environ["LD_LIBRARY_PATH"] = str(args.library.resolve().parent)
    report = dict(arm=args.arm, case=args.case, status="incomplete",
                  binary_sha256=hashlib.sha256(args.binary.read_bytes()).hexdigest(),
                  library_sha256=hashlib.sha256(args.library.read_bytes()).hexdigest(),
                  affinity=sorted(os.sched_getaffinity(0)), argv=sys.argv)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            run(args, report, Path(tmp))
    except Exception as exc:
        report.update(status="failed", error=repr(exc))
        raise
    finally:
        common.write(args.out / "diagnostic.json", report)
