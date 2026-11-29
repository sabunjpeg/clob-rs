"""Run paired vote-pace and timeout controls on fresh four-validator networks."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import re
import resource
import subprocess
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "experiments/iteration3/comparison"))
from cluster_c import MonadNodes, archive_public, common
from panel import B_SOURCE, NATIVE, prepare

C_UPSTREAM = "4d03eac861510cb0c09f80221e55b5ac430d09d0"
C_FROZEN = "f59d69a515b368265ddd6948495d2fea7fc72a0d"
B_UPSTREAM = "9c0694bae302c062609e425436fad4cf710b7fd7"
FROZEN_HASHES = {
    "hotstuff": "61a24dd69ec5734892312d263b10c670f9d85533257bd8987a2a627bd272c0f2",
    "monad": "13a435a09f4f6c9de4d94510447fb01c7bb62e55377460d7551c6cb3ca4516ba",
    "library": "d2b914c4fa1eadccec859a27524b59e9882cb0ce26618959cf82924bd5065548",
}

CONDITIONS = {
    "B-stock": ("B", None, 50), "C-stock": ("C", 300, 50),
    "C100-d50": ("C", 100, 50), "C100-d100": ("C", 100, 100),
    "C200-d50": ("C", 200, 50), "C300-d50": ("C", 300, 50),
    "C300-d100": ("C", 300, 100), "C400-d50": ("C", 400, 50),
}


def plan(panel):
    seeds, rates, height, conditions, order = {
        "primary": ([911,929],4.92,68,list(CONDITIONS),1709),
        "repeat": ([1451],4.92,68,list(CONDITIONS),1721),
        "capacity": ([1499],24,48,["C100-d50","C200-d50","C300-d50","C400-d50"],1723),
        "profile": ([911],4.92,68,["C100-d50","C300-d50"],1733),
    }[panel]
    trials = []
    for seed in seeds:
        for name in conditions:
            arm, pace, delta = CONDITIONS[name]
            trials.append(dict(key=f"{seed}-{name}", arm=arm, condition=name, seed=seed, rate=rates,
                               heights=height, pace_ms=pace, delta_ms=delta, input=f"{seed}-{height}-32",
                               restart=False))
    random.Random(order).shuffle(trials)
    return dict(panel=panel, order_seed=order, trials=trials)


def get_sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def git(*args):
    return subprocess.check_output(["git","-C",ROOT,*args],text=True).strip()


def children_cpu():
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return (r.ru_utime, r.ru_stime)


def run(t, args, dest, hashes, revision):
    dest.mkdir(exist_ok=False)
    b, shadow = t["arm"] == "B", not t["condition"].endswith("-stock")
    binary = args.hotstuff if b else args.shadow if shadow else args.monad
    is_profile = args.panel == "profile"
    profiles = (args.profiles / t["key"]).resolve()
    if is_profile:
        profiles.mkdir(parents=True, exist_ok=False)

    def factory(root,binary,mode,manifest,delay,worker_delay):
        if b:
            return common.Nodes(root,binary,mode,manifest,delay,worker_delay)
        # Key generation and local endpoint allocation use the original C launcher.
        # Set the actual research delta before any validator process is spawned.
        nodes = MonadNodes(root,binary,mode,manifest,"50ms",worker_delay)
        nodes.env["CLOB_MONAD_DELTA_MS"] = str(t["delta_ms"])
        nodes.env.pop("MONAD_CLOB_PROFILE_DIR", None)
        if shadow:
            nodes.env["CLOB_RESEARCH_VOTE_PACE_MS"] = str(t["pace_ms"])
        if is_profile:
            nodes.env["MONAD_CLOB_PROFILE_DIR"] = str(profiles)
        return nodes

    parameters = SimpleNamespace(inputs=args.inputs/t["input"], mode="overlap", binary=binary,
                                 network_delay=f'{t["delta_ms"]}ms', worker_delay_us=0, rate=t["rate"],
                                 prelude=8, restart=False, outage=1, timeout=60)
    report = dict(status="incomplete",issue=95,panel=args.panel,implementation=t["arm"],
                  condition=t["condition"],reference_fingerprints="locally-rebuilt" if args.reference_hashes else "archived",
                  vote_pace_ms=t["pace_ms"],delta_ms=t["delta_ms"],
                  profiled=is_profile,platform=platform.platform(),affinity=sorted(os.sched_getaffinity(0)),
                  cpu_max=common.limit("cpu.max"),memory_max=common.limit("memory.max"),
                  driver_sha=git("rev-parse","HEAD"),driver_dirty=git("status","--porcelain"),
                  binary_sha256=hashes["hotstuff" if b else "shadow" if shadow else "monad"],
                  library_sha256=hashes["library"],native_revision=NATIVE,
                  protocol_revision=B_SOURCE if b else revision if shadow else C_FROZEN,
                  upstream_revision=B_UPSTREAM if b else C_UPSTREAM,argv=sys.argv)
    def archive(nodes, path):
        (common.archive_certificates if b else archive_public)(nodes, path)
        if shadow and report["status"] == "complete":
            observed = []
            for i in range(4):
                output = (nodes.root / f"node{i}.log").read_text(errors="replace")
                pace = re.findall(r"research_vote_pace_ms=(\d+)", output)
                if pace != [str(t["pace_ms"])]:
                    raise ValueError(f"Validator {i} vote-pace readback: {pace}")
                observed.append(int(pace[0]))
            report["configured_vote_pace_ms_by_replica"] = observed
    start = children_cpu()
    try:
        with tempfile.TemporaryDirectory() as root:
            common.run(parameters,Path(root),dest,report,node_factory=factory,archive=archive)
    except Exception as exc:
        report.update(status="failed",error=repr(exc))
        raise
    finally:
        end = children_cpu()
        report["child_cpu_seconds_including_keygen"] = dict(user=end[0]-start[0],system=end[1]-start[1])
        common.write(dest/"run.json",report)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("panel",choices=["primary","repeat","capacity","profile"])
    for name in ("out","inputs","profiles","hotstuff","monad","shadow","library"):
        p.add_argument("--"+name, required=True, type=Path)
    p.add_argument("--shadow-revision", required=True)
    p.add_argument("--reference-hashes",type=Path,
                   help="JSON of the local hotstuff, monad and library digests for a new source-built replication")
    p.add_argument("--prepare",action="store_true")
    a=p.parse_args()
    group=a.out/a.panel
    group.mkdir(parents=True,exist_ok=True)
    a.inputs.mkdir(parents=True,exist_ok=True)
    frozen=plan(a.panel)
    path=group/"plan.json"
    if a.prepare:
        for t in frozen["trials"]:
            fixture=a.inputs/t["input"]
            if not fixture.exists():
                prepare(fixture,t["seed"],t["heights"],32)
            cfg=json.loads((fixture/"config.json").read_bytes())
            if (cfg["seed"],cfg["heights"],cfg["batch_size"]) != (t["seed"],t["heights"],32):
                raise ValueError("Input identity differs")
        if path.exists() and json.loads(path.read_bytes()) != frozen:
            raise ValueError("Conflicting plan")
        common.write(path,frozen)
        return
    if json.loads(path.read_bytes())!=frozen or len(os.sched_getaffinity(0))!=4:
        raise ValueError("A frozen plan and four logical CPUs are required")
    if any((group/t["key"]).exists() for t in frozen["trials"]):
        raise FileExistsError("Trial already exists; preserve earlier campaign")
    hashes={key:get_sha(getattr(a,key)) for key in (*FROZEN_HASHES,"shadow")}
    expected = json.loads(a.reference_hashes.read_bytes()) if a.reference_hashes else FROZEN_HASHES
    if set(expected) != set(FROZEN_HASHES) or any(hashes[k] != v for k,v in expected.items()):
        raise ValueError("Reference binaries differ from their declared build fingerprints")
    os.environ["LD_LIBRARY_PATH"]=str(a.library.resolve().parent)
    errors=[]
    for t in frozen["trials"]:
        print(t["key"],flush=True)
        try:
            run(t,a,group/t["key"],hashes,a.shadow_revision)
        except Exception as exc:
            print(repr(exc),file=sys.stderr,flush=True)
            errors.append(t["key"])
    if errors: raise SystemExit(f"Retained failed cases: {errors}")


if __name__=="__main__":
    main()
