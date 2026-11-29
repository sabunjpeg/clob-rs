"""Pack and restore the frozen vote-pacing trial archives, profile streams and signed reports."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile

from campaign import plan as frozen_plan

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "experiments/iteration3/comparison"))
from archive import pack as pack_bundle
from restore import restore_bundle

PANELS = ("primary", "repeat", "capacity", "profile")
PROFILE = re.compile(r"node([0-3])-([1-9]\d*)\.jsonl")


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def plan_rows(path, panel):
    declared = read(path)
    if declared != frozen_plan(panel):
        raise ValueError(f"{path} differs from the frozen {panel} plan")
    return declared["trials"]


def check_run(root, group, row, fixtures):
    key = row["key"]
    run = read(root / group / key / "run.json")
    cfg = read(fixtures / row["input"] / "config.json")
    if (run["input"] != cfg or cfg["manifest_sha256"] != digest(fixtures / row["input"] / "manifest.json")
            or cfg["oracle_sha256"] != digest(fixtures / row["input"] / "oracle.json")
            or (cfg["seed"], cfg["heights"], cfg["batch_size"]) != (row["seed"], row["heights"], 32)):
        raise ValueError(f"{group}/{key}: input identity differs")
    if (run["issue"] != 95 or run["panel"] != group or run["condition"] != row["condition"]
            or run["implementation"] != row["arm"] or run["vote_pace_ms"] != row["pace_ms"]
            or run["delta_ms"] != row["delta_ms"] or run["profiled"] != (group == "profile")
            or run["offered_blocks_s"] != row["rate"] or run["restart"] != row["restart"]
            or run["prelude"] != 8 or run["worker_delay_us"] != 0 or len(run["affinity"]) != 4):
        raise ValueError(f"{group}/{key}: wrong run conditions")
    if run["status"] == "complete" and not row["condition"].endswith("-stock"):
        if run["configured_vote_pace_ms_by_replica"] != [row["pace_ms"]] * 4:
            raise ValueError(f"{group}/{key}: per-validator startup pace differs")
    return run


def profile_streams(root):
    records = {}
    for path in sorted(root.iterdir()):
        match = PROFILE.fullmatch(path.name)
        if not match or not path.is_file() or path.is_symlink():
            raise ValueError(f"unexpected profile sidecar {path.name}")
        node, pid = map(int, match.groups())
        if node in records:
            raise ValueError(f"duplicate profile stream for node {node}")
        before = None
        duration = cpu = samples = partial = 0
        operations = set()
        timers = set()
        with path.open("rb") as lines:
            for line in lines:
                if not line.endswith(b"\n"):
                    partial = len(line)
                    break
                r = json.loads(line)
                if ((r["schema"], r["node"], r["pid"]) != (1, node, pid)
                        or (before is not None and r["start_ns"] != before)
                        or r["end_ns"] - r["start_ns"] < 100_000_000 or r["process_cpu_ns"] < 0):
                    raise ValueError(f"{path}: invalid interval or process identity")
                for name in ("operations", "timer_scheduled_delay", "timer_fire_lateness"):
                    for label, stats in r[name].items():
                        if (stats["count"] <= 0 or not 0 <= stats["max_ns"] <= stats["total_ns"]):
                            raise ValueError(f"{path}: invalid {name} counters for {label}")
                operations.update(k for k, v in r["operations"].items() if v["total_ns"] > 0)
                timers.update(k for k, v in r["timer_scheduled_delay"].items() if v["total_ns"] > 0)
                duration += r["end_ns"] - r["start_ns"]
                before = r["end_ns"]
                cpu += r["process_cpu_ns"]
                samples += 1
        if (not samples or cpu <= 0 or "wal_input" not in operations or "send_vote" not in timers
                or not any(k.startswith("update_") for k in operations)
                or not any(k.startswith("idle_") for k in operations)):
            raise ValueError(f"{path}: no complete wall/CPU, WAL, update, idle or vote timer coverage")
        records[node] = dict(name=path.name, samples=samples, interval_ns=duration,
                             process_cpu_ns=cpu, trailing_bytes=partial)
    if set(records) != {0,1,2,3}:
        raise ValueError("profile needs one archived stream per validator")
    return [records[n] for n in range(4)]


def copy_signed(source, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)
    return dict(bytes=dest.stat().st_size, sha256=digest(dest))


def collect(data, inputs, profiles, audits, out):
    out.mkdir(parents=True, exist_ok=True)
    if (out/"raw").exists() or (out/"audits").exists():
        raise FileExistsError("raw/ or audits/ already exists at destination")
    with tempfile.TemporaryDirectory(dir=out) as temp:
        stage = Path(temp)
        raw = stage/"raw"
        bundles, documents, streams = [], {}, {}
        inputs_saved = set()

        def bundle(group, source, *, inputs=False, pattern=None):
            dest = raw / group / (source.name+".tar.zst")
            record = pack_bundle(source, dest, inputs=inputs, member_pattern=pattern)
            bundles.append(dict(group=group, **record))

        for group in PANELS:
            source_plan = data/group/"plan.json"
            rows = plan_rows(source_plan, group)
            rel = f"raw/{group}/plan.json"
            documents[rel] = copy_signed(source_plan, stage/rel)
            for row in rows:
                key = row["key"]
                check_run(data, group, row, inputs)
                if row["input"] not in inputs_saved:
                    bundle("inputs", inputs/row["input"], inputs=True)
                    inputs_saved.add(row["input"])
                bundle(group, data/group/key)
                rel = f"audits/{group}/{key}.json"
                documents[rel] = copy_signed(audits/group/(key+".json"), stage/rel)
                if group == "profile":
                    streams[key] = profile_streams(profiles/key)
                    bundle("profiles", profiles/key, pattern=PROFILE)
        if {p.name for p in profiles.iterdir()} != set(streams):
            raise ValueError("unexpected or missing profile stream directory")
        inventory = dict(version=1, bundles=bundles, documents=documents, profiles=streams)
        (raw/"inventory.json").write_text(json.dumps(inventory, indent=2)+"\n")
        (stage/"audits").rename(out/"audits")
        raw.rename(out/"raw")


def restore_evidence(source, out):
    raw = source/"raw"
    inventory = read(raw/"inventory.json")
    if inventory["version"] != 1:
        raise ValueError("unsupported attribution inventory")
    planned, names, docs = {}, set(), set()
    for group in PANELS:
        plan_path = f"raw/{group}/plan.json"
        planned[group] = plan_rows(source/plan_path, group)
        docs.add(plan_path)
        for row in planned[group]:
            key = row["key"]
            names.update([(group,key),("inputs",row["input"])])
            docs.add(f"audits/{group}/{key}.json")
            if group == "profile":
                names.add(("profiles",key))
    actual_archives = {p.relative_to(raw).as_posix() for p in raw.rglob("*.tar.zst")}
    if actual_archives != {f"{g}/{k}.tar.zst" for g,k in names}:
        raise ValueError("archive files differ from the complete planned inventory")
    actual_audits = {p.relative_to(source).as_posix() for p in (source/"audits").rglob("*.json")}
    if docs != set(inventory["documents"]) or actual_audits != {p for p in docs if p.startswith("audits/")}:
        raise ValueError("missing or surplus plan/report identity")
    for rel in sorted(docs):
        path = source/rel
        if inventory["documents"][rel] != dict(bytes=path.stat().st_size, sha256=digest(path)):
            raise ValueError(f"plan/report fingerprint differs for {rel}")
        dest = out/rel.removeprefix("raw/")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path,dest)
    for record in inventory["bundles"]:
        group, filename = record["group"], record["archive"]
        key = filename.removesuffix(".tar.zst")
        if filename != key+".tar.zst" or (group,key) not in names:
            raise ValueError(f"unexpected or repeated indexed archive {group}/{filename}")
        names.remove((group,key))
        restore_bundle(raw/group/filename, out/group, key, record)
    if names:
        raise ValueError(f"missing indexed archives {names}")
    for group, rows in planned.items():
        for row in rows:
            check_run(out, group, row, out/"inputs")
    profiles = {t["key"]:profile_streams(out/"profiles"/t["key"]) for t in planned["profile"]}
    if profiles != inventory["profiles"]:
        raise ValueError("restored sampling windows differ from collection")


def extract(source, out):
    if out.exists():
        raise FileExistsError(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        stage = Path(temp)/"restored"
        stage.mkdir()
        restore_evidence(source, stage)
        stage.rename(out)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="action", required=True)
    packing=sub.add_parser("pack")
    for name in ("data","inputs","profiles","audits","out"):
        packing.add_argument(name,type=Path)
    restoring=sub.add_parser("restore")
    for name in ("source","out"):
        restoring.add_argument(name,type=Path)
    a=p.parse_args()
    if a.action=="pack":
        collect(a.data,a.inputs,a.profiles,a.audits,a.out)
    else:
        extract(a.source,a.out)


if __name__=="__main__":
    main()
