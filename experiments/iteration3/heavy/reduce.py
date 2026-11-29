"""Reduce public sensitivity evidence, enforce delay/chronology gates and plot paired effects."""
import argparse
import csv
import gzip
import json
from pathlib import Path
import statistics
import sys

from run import CONDITIONS, HEIGHTS, PIPELINE, PRELUDE, RATE, ROOT, SEEDS, make_plan
sys.path.insert(0, str(PIPELINE))
from analyze import analyze, distribution

MILLISECOND = 1e6
PANEL_METRICS = (
    ("verified_p50_ms", "Quorum-verified p50"),
    ("verified_p95_ms", "Quorum-verified p95"),
    ("verified_p99_ms", "Quorum-verified p99"),
    ("verified_commands_s", "Verified commands/s"),
    ("ordered_p95_ms", "Quorum-ordered p95"),
    ("executed_p95_ms", "Quorum-executed p95"),
    ("admit_execute_p95_ms", "Admission to execution p95"),
)


def save_csv(path, entries):
    with path.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(entries[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(entries)


def chronologies(path, report):
    lo, hi = report["prelude"], report["input"]["heights"]
    seen, votes = {}, []
    with gzip.open(path / "events.jsonl.gz", "rt") as f:
        for line in f:
            item = json.loads(line)
            e = item["event"]
            target = (item["node"], e["height"])
            if not lo < target[1] <= hi:
                continue
            if e["kind"] in ("admitted", "executed"):
                k = (*target, e["kind"])
                if k in seen:
                    raise ValueError(f"repeated local admission/execution {k}")
                seen[k] = e["mono_ns"]
            elif e["kind"] == "vote_dispatch":
                votes.append((target, e["mono_ns"], e["executed_height"] < e["height"]))
    service_by_node = [[seen[i, h, "executed"]-seen[i, h, "admitted"]
                        for h in range(lo+1, hi+1)] for i in range(4)]
    service = [ns for row in service_by_node for ns in row]
    bound = 1000*report["worker_delay_us"]
    if min(service) < bound:
        raise ValueError(f"elapsed worker bound {min(service)} below injected delay {bound}")
    leads_by_node = [[] for _ in range(4)]
    for (i, h), when, early in votes:
        lead = seen[i, h, "executed"]-when
        if (lead > 0) != early or (early and report["mode"] == "gated"):
            raise ValueError("disagreement between local vote timestamp and recorded execution frontier")
        leads_by_node[i].append(lead)
    leads = [ns for per_node in leads_by_node for ns in per_node]
    local = []
    for i,(durations,offsets) in enumerate(zip(service_by_node,leads_by_node)):
        local.append(dict(node=i, heights=len(durations), dispatches=len(offsets),
                          early_fraction=sum(t>0 for t in offsets)/len(offsets),
                          **{"admit_execute_"+q+"_ms":v for q,v in distribution(x/MILLISECOND for x in durations).items()},
                          **{"vote_lead_"+q+"_ms":v for q,v in distribution(x/MILLISECOND for x in offsets).items()}))
    return (distribution(x/MILLISECOND for x in service),
            distribution(x/MILLISECOND for x in leads), min(service)/MILLISECOND,
            sum(lead > 0 for lead in leads), len(leads), local)


def reduce_panel(root, audits):
    plan = json.loads((root / "plan.json").read_bytes())
    panel = plan["panel"]
    if plan["trials"] != make_plan(panel):
        raise ValueError("unexpected panel order or membership")
    rows, failures, nodes = [], [], []
    witness_map = None
    if audits.is_file():
        with gzip.open(audits, "rt") as source:
            witness_map = json.load(source)
        if set(witness_map) != {t["key"] for t in plan["trials"]}:
            raise ValueError("witness archive does not match trial plan")
    for trial in plan["trials"]:
        key = trial["key"]
        path = root / key
        report = json.loads((path / "run.json").read_bytes())
        expected = plan["inputs"][trial["input"]]
        if (report["input"] != expected or report["mode"] != trial["mode"] or report["driver_dirty"]
                or report["offered_blocks_s"] != RATE or report["prelude"] != PRELUDE
                or report["worker_delay_us"] != 1000 * trial["sleep_ms"] or report["restart"]
                or len(report["affinity"]) != 4):
            raise ValueError(f"trial differs from frozen configuration: {key}")
        audit = json.loads((audits / (key + ".json")).read_bytes()) if witness_map is None else witness_map[key]
        if report["status"] == "failed":
            if audit.get("original_status") != "failed" or audit["error"] != report["error"]:
                raise ValueError(f"missing signed failed-prefix audit: {key}")
            failures.append(dict(panel=panel, key=key, seed=trial["seed"], size=trial["batch_size"],
                                 sleep_ms=trial["sleep_ms"], mode=trial["mode"], error=report["error"],
                                 started=audit["measured_window_started"], released=audit["released_nonempty"],
                                 certified_qcs=audit["distinct_aggregate_signatures_verified"],
                                 verified_tip_min=min(audit["observed_verified_tip_by_node"]),
                                 verified_tip_max=max(audit["observed_verified_tip_by_node"])))
            continue
        if (audit["confirmed_commands"] != HEIGHTS*trial["batch_size"] or
                2*audit["confirmed_fills"] != audit["confirmed_commands"]
                or audit["input_sha256"] != expected["manifest_sha256"]
                or audit["public_roster_sha256"] != report["public_keys_sha256"]
                or min(n["commit_height"] for n in audit["nodes"]) < HEIGHTS+3):
            raise ValueError(f"signed/economic audit mismatch: {key}")
        stats = analyze(path)
        service, lead, service_min, early, votes, local = chronologies(path, report)
        for n in local:
            backlog = stats["node_ordered_unexecuted"][n["node"]]
            nodes.append(dict(panel=panel,key=key,seed=trial["seed"],size=trial["batch_size"],sleep_ms=trial["sleep_ms"],
                              mode=trial["mode"],ordered_pending_mean=backlog["mean"],ordered_pending_peak=backlog["peak"],**n))
        if (early, votes) != (stats["votes_before_current_execution"], stats["votes"]):
            raise ValueError(f"vote counters disagree at {key}")
        lat = stats["scheduled_to_quorum_ms"]
        rows.append(dict(panel=panel, key=key, seed=trial["seed"], size=trial["batch_size"],
                         sleep_ms=trial["sleep_ms"], mode=trial["mode"], heights=stats["body_count"],
                         measured_s=stats["measured_seconds"], commands=stats["body_count"]*trial["batch_size"],
                         fills=stats["body_count"]*trial["batch_size"]//2, signed_qcs=audit["distinct_aggregate_signatures_verified"],
                         **{f"{phase}_{q}_ms": v for phase, obj in lat.items() for q, v in obj.items()},
                         verified_commands_s=stats["verified_commands_s"], verified_fills_s=stats["verified_fills_s"],
                         r_all_p99_ms=stats["release_all_4_p99_ms"], drain_ms=stats["drain_ms"],
                         backlog_first=stats["first_quarter_pending"]["mean"], backlog_last=stats["last_quarter_pending"]["mean"],
                         node_ordered_pending_mean=statistics.mean(v["mean"] for v in stats["node_ordered_unexecuted"]),
                         node_ordered_pending_peak=max(v["peak"] for v in stats["node_ordered_unexecuted"]),
                         max_admitted_pending=stats["max_admitted_unexecuted"], admitted_service_min_ms=service_min,
                         **{f"admit_execute_{q}_ms": v for q,v in service.items()},
                         **{f"vote_lead_{q}_ms": v for q,v in lead.items()}, early_votes=early,
                         vote_dispatches=votes, early_vote_fraction=early/votes,
                         manifest_sha256=expected["manifest_sha256"]))
    return rows, failures, nodes


def paired(rows):
    groups = {}
    for row in rows:
        key = tuple(row[k] for k in ("panel","seed","size","sleep_ms"))
        groups.setdefault(key, {})[row["mode"]] = row
    effects = []
    for (panel, seed, size, delay), modes in sorted(groups.items()):
        if len(modes) != 2:
            continue
        a, b = modes["gated"], modes["overlap"]
        if a["manifest_sha256"] != b["manifest_sha256"]:
            raise ValueError("pair workload differs")
        for metric, _ in PANEL_METRICS:
            numerator,denominator = (b,a) if metric == "verified_commands_s" else (a,b)
            if denominator[metric] <= 0:
                raise ValueError(f"undefined ratio for {metric}")
            effects.append(dict(panel=panel, seed=seed, size=size, sleep_ms=delay, metric=metric,
                                gated=a[metric], overlap=b[metric], ratio=numerator[metric]/denominator[metric]))
    return effects


def native_stats(directories):
    rows = []
    for panel, directory in directories:
        file = directory / "observations.jsonl"
        opener = open
        if not file.is_file():
            file,opener = file.with_suffix(".jsonl.gz"),gzip.open
        with opener(file, "rt") as f:
            entries = [json.loads(line) for line in f]
        grouped = {(s, n): {} for s in SEEDS for n in (32,256,1024)}
        for r in entries:
            group = grouped[r["seed"],r["batch_size"]]
            if r["status"] != "complete" or r["height"] in group or r["warmup"] != (r["height"]<=PRELUDE):
                raise ValueError("invalid native diagnostic")
            group[r["height"]] = r
        for (seed,size), by_height in grouped.items():
            if set(by_height) != set(range(1,HEIGHTS+1)):
                raise ValueError("incomplete native diagnostic")
            record = dict(panel=panel,seed=seed,size=size,samples=HEIGHTS-PRELUDE)
            for time in ("native_wall_ns","thread_cpu_ns"):
                dist = distribution(r[time]/MILLISECOND for r in by_height.values() if not r["warmup"])
                record.update({time.replace("_ns","_ms")+"_"+q: val for q,val in dist.items()})
            rows.append(record)
    return rows


def draw(output, effects):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    from matplotlib.ticker import NullFormatter, NullLocator
    fig, axes = plt.subplots(1, 2, figsize=(11,4.8), sharey=True, layout="constrained")
    conditions = [(32,0),(256,0),(1024,0),(32,12),(32,30)]
    labels = ["32 commands","256 commands","1,024 commands","32 + 12 ms sleep","32 + 30 ms sleep"]
    for ax, (metric, title) in zip(axes, [("verified_p95_ms","Verified finality p95"),
                                          ("verified_commands_s","Verified throughput")]):
        ax.axvline(1, color="#797d83", lw=1, ls="--")
        for offset, panel, color, marker in [(-.13,"primary","#185b94","o"),(.13,"repeat","#aa5332","D")]:
            for i,(size,delay) in enumerate(conditions):
                vals = [r["ratio"] for r in effects if r["metric"] == metric and r["panel"] == panel
                        and (r["size"],r["sleep_ms"]) == (size,delay)]
                if not vals:continue
                point = statistics.median(vals)
                ax.hlines(i+offset, min(vals), max(vals), color=color, lw=2)
                ax.plot(point, i+offset, marker=marker, ms=6, color=color, label=panel.capitalize() if i==0 else None)
        ax.set(xscale="log", xlabel="Ratio favoring asynchronous above 1×", title=title)
        ticks = [.6,1,2,5,10,25] if metric=="verified_p95_ms" else [1,1.25,1.5,2,2.5,3]
        ax.set_xticks(ticks,[str(x) for x in ticks])
        ax.xaxis.set_minor_locator(NullLocator())
        ax.xaxis.set_minor_formatter(NullFormatter())
        ax.set_yticks(range(5), labels)
        ax.axhline(2.5,color="#bcc1c5",lw=.7)
        ax.grid(axis="x",alpha=.2)
        ax.spines[["top","right"]].set_visible(False)
    axes[0].invert_yaxis()
    axes[1].legend(loc="best", fontsize=9)
    fig.suptitle("Asynchronous voting under heavier execution",fontsize=16,fontweight="bold")
    with matplotlib.rc_context({"svg.fonttype":"none","svg.hashsalt":"native-heavy-3"}):
        fig.savefig(output/"sensitivity.svg",metadata={"Date": None})
    plt.close(fig)
    p=output/"sensitivity.svg"
    p.write_text("\n".join(line.rstrip() for line in p.read_text().splitlines())+"\n")


def mechanisms(output, rows, native):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    from matplotlib.ticker import NullFormatter, NullLocator

    fig, axes=plt.subplots(1,2,figsize=(10,4.4),layout="constrained")
    batches=[32,256,1024]
    for panel, marker in [("primary","o"),("repeat","s")]:
        style = "-" if panel=="primary" else "--"
        group=[r for r in native if r["panel"]==panel]
        cpu=[statistics.median(r["thread_cpu_ms_p50"] for r in group if r["size"]==b) for b in batches]
        axes[0].plot(range(3),cpu,style+marker,color="#1b6879",ms=5,
                     markerfacecolor="#1b6879" if panel=="primary" else "white",label=panel.capitalize())
        for mode,color,name in [("gated","#a85432","Gated"),("overlap","#1d6392","Asynchronous")]:
            rgroup=[r for r in rows if r["panel"]==panel and r["mode"]==mode and not r["sleep_ms"]]
            work=[statistics.median(r["backlog_last"] for r in rgroup if r["size"]==b) for b in batches]
            axes[1].plot(range(3),work,style+marker,color=color,ms=5,
                         markerfacecolor=color if panel=="primary" else "white",
                         label=f"{name}, {panel}")
    axes[0].set(yscale="log",ylabel="Native thread CPU per block (ms)",title="Isolated evaluator")
    axes[0].set_yticks([.08,.2,.5,1,3],["0.08","0.2","0.5","1","3"])
    axes[0].yaxis.set_minor_locator(NullLocator())
    axes[0].yaxis.set_minor_formatter(NullFormatter())
    axes[1].set(ylabel="Mean blocks awaiting verified finality",title="Final quarter of the offer",ylim=(0,None))
    for ax in axes:
        ax.set_xticks(range(3),["32","256","1,024"])
        ax.set_xlabel("Real commands per block")
        ax.grid(axis="y",alpha=.2)
        ax.spines[["top","right"]].set_visible(False)
        ax.legend(fontsize=8)
    fig.suptitle("Native work and scheduled backlog at 49.5 blocks/s",fontsize=15,fontweight="bold")
    with matplotlib.rc_context({"svg.fonttype":"none","svg.hashsalt":"native-heavy-3"}):
        fig.savefig(output/"native-backlog.svg",metadata={"Date": None})
    plt.close(fig)
    p=output/"native-backlog.svg"
    p.write_text("\n".join(line.rstrip() for line in p.read_text().splitlines())+"\n")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--panel", type=Path,nargs=2,action="append",metavar=("TRIALS","AUDITS"),required=True)
    parser.add_argument("--native", type=Path,nargs=2,action="append",metavar=("PANEL","NATIVE_DIR"),required=True)
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    data = [reduce_panel(directory,audits) for directory,audits in args.panel]
    rows = [r for complete,_,_ in data for r in complete]
    failures = [r for _,missing,_ in data for r in missing]
    nodes = [r for _,_,local in data for r in local]
    save_csv(args.out/"nodes.csv",nodes)
    if failures:
        save_csv(args.out/"failures.csv",failures)
    if len({(r["panel"],r["key"]) for r in rows})!=len(rows):raise ValueError("repeated trial")
    effects=paired(rows)
    save_csv(args.out/"trials.csv",rows)
    save_csv(args.out/"pairs.csv",effects)
    native = native_stats([(str(k),v) for k,v in args.native])
    save_csv(args.out/"native.csv",native)
    draw(args.out,effects)
    mechanisms(args.out,rows,native)


if __name__ == "__main__":
    main()
