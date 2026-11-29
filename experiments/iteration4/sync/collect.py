"""Trace fsync and fdatasync in the four original validator processes for one matched diagnostic."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "experiments/iteration3/comparison"))
from cluster_c import MonadNodes, archive_public, common

FROZEN = {"B": "61a24dd69ec5734892312d263b10c670f9d85533257bd8987a2a627bd272c0f2",
          "C": "13a435a09f4f6c9de4d94510447fb01c7bb62e55377460d7551c6cb3ca4516ba",
          "library": "d2b914c4fa1eadccec859a27524b59e9882cb0ce26618959cf82924bd5065548"}
MANIFEST = "fc992ceda814d5ae54f3c72c87270ca3be26354281cace00588e0b777207e38b"


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def anchor(phase):
    left = time.monotonic_ns()
    unix = time.time_ns()
    right = time.monotonic_ns()
    return dict(phase=phase, mono_before_ns=left, unix_ns=unix, mono_after_ns=right)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("arm", choices=("B", "C"))
    for param in ("binary", "library", "inputs", "out"):
        p.add_argument(param, type=Path)
    args = p.parse_args()
    arm, binary, library, inputs, out = args.arm, args.binary.resolve(), args.library.resolve(), args.inputs.resolve(), args.out.resolve()
    if sha(binary) != FROZEN[arm] or sha(library) != FROZEN["library"] or sha(inputs/"manifest.json") != MANIFEST:
        p.error("unexpected validator, evaluator or fixture")
    config = json.loads((inputs/"config.json").read_bytes())
    if (config["seed"], config["heights"], config["batch_size"]) != (911, 68, 32):
        p.error("unexpected fixture configuration")
    cpus = sorted(os.sched_getaffinity(0))
    if cpus != [0, 1, 2, 3]:
        p.error("four pinned CPUs required")
    out.mkdir(parents=True, exist_ok=False)
    traces = out/"trace"
    traces.mkdir()
    os.environ["LD_LIBRARY_PATH"] = str(library.parent)
    tracer = Path(shutil.which("strace") or "").resolve()
    opts = ["-D", "-ff", "-ttt", "-T", "-qq", "-e", "trace=fsync,fdatasync"]
    facts = dict(status="incomplete", issue=95, implementation=arm, panel="sync-diagnostic",
                 binary_sha256=sha(binary), library_sha256=sha(library), platform=platform.platform(),
                 affinity=cpus, cpu_max=common.limit("cpu.max"), memory_max=common.limit("memory.max"),
                 argv=sys.argv, tracer=dict(binary=str(tracer), sha256=sha(tracer), args=opts,
                          version=subprocess.check_output([tracer,"-V"],text=True).splitlines()[0]),
                 source=subprocess.check_output(["git","-C",ROOT,"rev-parse","HEAD"],text=True).strip(),
                 clock_anchors=[], validator_processes=[])
    base = common.Nodes if arm=="B" else MonadNodes

    class Traced(base):
        def start(self, node):
            super().start(node)
            if node == 3:
                facts["clock_anchors"].append(anchor("validators_launched"))

        def stop(self):
            facts["clock_anchors"].append(anchor("before_shutdown"))
            for node, proc in self.processes.items():
                pid = proc.pid
                exe = Path(f"/proc/{pid}/exe")
                trace_pid = Path(f"/proc/{pid}/status")
                if exe.exists() and trace_pid.exists():
                    status = trace_pid.read_text()
                    facts["validator_processes"].append(dict(node=node,pid=pid,exe=os.readlink(exe),
                        tracer_pid=int(next(x.split()[1] for x in status.splitlines() if x.startswith("TracerPid:")))))
            super().stop()

    common.write(out/"run.json", facts)
    try:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            wrapper = root/"validator"
            # Key generation bypasses ptrace. -D preserves the validator as the controller's direct child.
            target, prefix = map(shlex.quote, (str(binary), str(traces/"sync")))
            wrapper.write_text("#!/bin/sh\n" + 'case "$1" in\n'
                + '  run) node="$3" ;;\n  -i) node="${2#node}" ;;\n'
                + f'  *) exec {target} "$@" ;;\nesac\n'
                + f'exec {shlex.join([str(tracer),*opts])} -o {prefix}."$node" -- {target} "$@"\n')
            wrapper.chmod(0o700)
            args_run = SimpleNamespace(inputs=inputs, mode="overlap", binary=wrapper, network_delay="50ms",
                worker_delay_us=0, rate=4.92, prelude=8, restart=False, outage=1, timeout=60)
            common.run(args_run, root, out, facts, node_factory=Traced,
                       archive=common.archive_certificates if arm=="B" else archive_public)
            # A fast drain can stop all actors before the last scheduled interval expires.
            time.sleep(max(0, facts["horizon_ns"]-time.monotonic_ns())/1e9)
            facts["clock_anchors"].append(anchor("after_archive_and_offer_horizon"))
            processes = facts["validator_processes"]
            if sorted(v["node"] for v in processes)!=[0,1,2,3] or any(
                v["exe"] != str(binary) or v["tracer_pid"] <= 0
                or not (traces/f"sync.{v['node']}.{v['pid']}").is_file() for v in processes):
                raise ValueError("validator executable/PID/trace binding failed")
    except Exception as exc:
        facts.update(status="failed", error=repr(exc))
        raise
    finally:
        common.write(out/"run.json", facts)


if __name__ == "__main__":
    main()
