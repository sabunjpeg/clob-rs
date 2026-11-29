"""Qualify CLOB validity, delayed verification and ordinary restart on four real local validators."""
import argparse
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

sys.dont_write_bytecode = True


def check(condition, message):
    if not condition:
        raise ValueError(message)


def qualify(args, root, out, report, controller):
    inputs = args.inputs
    manifest = (inputs / "manifest.json").read_bytes()
    expected = json.loads((inputs / "oracle.json").read_bytes())
    bodies = [(inputs / "bodies" / f"{i}.json").read_bytes() for i in range(1, 19)]
    check([sha256(b).hexdigest() for b in bodies] == json.loads(manifest)["payload_sha256"],
          "The qualification trace must have exactly 18 released heights")
    nodes = controller.Nodes(root, args.binary.resolve(), args.mode, manifest, "150ms")
    nodes.env["CLOB_EXEC_DELAY_US"] = "75000"
    obs = controller.Observer(nodes, expected)
    phases = report["phases"] = []
    arrivals = report["arrivals"] = []

    def mark(name):
        phases.append(dict(name=name, mono_ns=time.monotonic_ns()))

    def wait_until(name, pred, down=()):
        deadline = time.monotonic() + args.timeout
        while True:
            obs.poll()
            for i, proc in nodes.processes.items():
                if i not in down and proc.poll() is not None:
                    raise RuntimeError(f"validator {i} exited at {name}: {proc.returncode}")
            if pred():
                mark(name)
                return
            if time.monotonic() > deadline:
                raise TimeoutError(f"failed phase {name}; observed {list(obs.seen)[-8:]}")
            time.sleep(.003)

    def stall(missing):
        return any(x["event"]["kind"] == "body_stalled" and x["event"]["height"] == 1
                   and x["event"]["missing"] == missing for x in obs.rows)

    def verified(h, names):
        return all(i in obs.seen.get(("verified",h), {}) for i in names)

    def release(lo, hi):
        for h in range(lo,hi + 1):
            arrivals.append(controller.body_release(nodes,bodies,h,time.monotonic_ns()))

    try:
        for i in range(4):
            nodes.start(i)
        wait_until("missing_body_observed", lambda: stall(True))
        for i in range(4):
            (nodes.app(i) / "inbox" / "1.json").write_bytes(b"[]")
        wait_until("wrong_digest_observed", lambda: stall(False))
        check(not any(r["event"]["kind"] in {"executed","ordered","vote_dispatch"} for r in obs.rows),
              "an unreleased/wrong body entered the protocol")
        release(1,7)
        wait_until("four_verified_2", lambda: verified(2,range(4)))
        nodes.processes[3].kill()
        nodes.processes[3].wait(timeout=3)
        mark("validator_3_killed")
        release(8,16)
        wait_until("three_verified_8_while_down", lambda: verified(8,range(3)), down={3})
        check(3 not in obs.seen.get(("verified",8),{}), "offline node observed an unreleased body")
        nodes.start(3)
        mark("validator_3_restarted")
        wait_until("four_verified_8_after_recovery", lambda: verified(8,range(4)))
        release(17,18)
        wait_until("four_verified_18", lambda: verified(18,range(4)))
        for h in range(1,19):
            check(verified(h,range(4)),f"incomplete result at height {h}")
        admitted = [row["event"]["outstanding"] for row in obs.rows if row["event"]["kind"] == "admitted"]
        votes = [row["event"] for row in obs.rows if row["event"]["kind"] == "vote_dispatch"]
        ahead = sum(v["height"] > v["executed_height"] for v in votes)
        check(admitted and 1 <= max(admitted) <= 3, "application queue bound violated")
        check(votes and (ahead == 0 if args.mode == "gated" else ahead > 0),
              "no witness of requested vote/execute policy")
        report.update(status="passed",max_outstanding=max(admitted),votes=len(votes),
                      votes_before_local_execution=ahead,
                      final_block=expected[18]["block_id"],final_anchor=expected[21]["block_id"])
    finally:
        nodes.stop()
        report["launches"] = nodes.launches
        controller.archive_certificates(nodes, out / "certificates")
        for i in range(4):
            p = nodes.app(i) / "events.jsonl"
            if p.exists():
                with p.open("rb") as source, gzip.open(out / f"node{i}.jsonl.gz","wb") as dest:
                    shutil.copyfileobj(source,dest)
            if report["status"] != "passed":
                p = root / f"node{i}.log"
                if p.exists():
                    (out / f"node{i}-tail.log").write_text("\n".join(p.read_text(errors="replace").splitlines()[-15:])+"\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("binary", "library", "controller", "inputs", "output"):
        ap.add_argument(name, type=Path)
    ap.add_argument("mode", choices=["gated","overlap"])
    ap.add_argument("--timeout",type=float,default=45)
    args = ap.parse_args()
    sys.path.insert(0,str(args.controller.resolve()))
    import cluster
    os.environ["LD_LIBRARY_PATH"] = str(args.library.resolve().parent)
    args.output.mkdir(parents=True,exist_ok=False)
    report = dict(status="incomplete", mode=args.mode, argv=sys.argv, delay_us=75000,
                  binary_sha256=sha256(args.binary.read_bytes()).hexdigest(),
                  library_sha256=sha256(args.library.read_bytes()).hexdigest(),
                  controller_sha256=sha256((args.controller / "cluster.py").read_bytes()).hexdigest(),
                  manifest_sha256=sha256((args.inputs / "manifest.json").read_bytes()).hexdigest())
    try:
        with tempfile.TemporaryDirectory() as tmp:
            qualify(args,Path(tmp),args.output,report,cluster)
    except Exception as exc:
        report.update(status="failed",error=repr(exc))
        raise
    finally:
        (args.output / "qualification.json").write_text(json.dumps(report,indent=2)+"\n")


if __name__ == "__main__":
    main()
