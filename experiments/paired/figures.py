"""Regenerate bounded cloud pilot summaries and figures from measured observations."""
import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
import random
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter


SEEDS = [41, 43, 47, 53, 59, 61]
PROFILES = ["balanced", "cancel-heavy", "aggressive", "cancel-surge"]
SCENARIOS = ["uniform", "hot", "shared", "small-block", "large-block"]
NAMES = {"static": "Static partition", "occ": "Optimistic", "dag": "Conflict graph"}
COLORS = ["#196b75", "#a34e28", "#50438a"]
LABELS = {"balanced":"Balanced", "cancel-heavy":"Cancellation-heavy", "aggressive":"Aggressive",
          "cancel-surge":"Cancellation surge", "uniform":"Uniform", "hot":"90% hot book",
          "shared":"Shared accounts", "small-block":"16 per block", "large-block":"256 per block"}


def read_rows(path, raw):
    manifest = json.loads((path / "manifest.json").read_bytes())
    if manifest["status"] != "complete":
        raise ValueError(f"Incomplete panel in {path}")
    return [json.loads(line) for line in (path / raw).read_text().splitlines()]


def interval(data):
    rng = random.Random(41001)
    estimates = sorted(median(rng.choices(data, k=len(data))) for _ in range(10000))
    return estimates[249], estimates[9749]


def write_table(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def print_figure(fig, out, name):
    fig.savefig(out / f"{name}.png", dpi=180, bbox_inches="tight")
    plt.close(fig)


def evm_panel(path, out):
    groups = defaultdict(dict)
    for row in read_rows(path,"raw.jsonl"):
        if row["phase"] == "measure":
            key = row["scenario"], row["seed"]
            if row["method"] in groups[key]:
                raise ValueError(f"Repeated timing for {key}")
            groups[key][row["method"]] = row["observation"]
    if len(groups) != len(PROFILES) * len(SEEDS):
        raise ValueError("Unexpected number of trace pairs")
    summary = []
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 3.8), layout="constrained")
    for i, profile in enumerate(PROFILES):
        times = []
        points = defaultdict(list)
        for seed in SEEDS:
            native, evm = (groups[profile, seed][method] for method in ("native","evm"))
            for field in ("trace_sha256","initial_state_sha256","final_state_sha256","receipts_sha256",
                          "commands","accepted_placements","successful_cancels","rejected","fills","filled_lots"):
                if native[field] != evm[field]:
                    raise ValueError(f"Invalid pair {profile}/{seed}/{field}")
            times.append(evm["elapsed_ns"] / native["elapsed_ns"])
            for obs in (native,evm):
                name = obs["method"]
                points[name].append(obs["commands"] * 1e9 / obs["elapsed_ns"])
                points[name+"_cpu"].append(obs["cpu_ns"] / obs["commands"])
                points[name+"_rss"].append(obs["peak_rss_kib"] / 1024)
                points[name+"_accepted"].append((obs["accepted_placements"]+obs["successful_cancels"]) * 1e9 / obs["elapsed_ns"])
            points["gas"].append(evm["gas_used"] / evm["commands"])
        lo, hi = interval(times)
        summary.append(dict(profile=profile, seeds=len(times), median_ratio=median(times), low95=lo, high95=hi,
                            minimum=min(times), maximum=max(times), native_cmd_s=median(points["native"]),
                            evm_cmd_s=median(points["evm"]), native_accepted_s=median(points["native_accepted"]),
                            evm_accepted_s=median(points["evm_accepted"]), median_gas_per_cmd=median(points["gas"]),
                            native_cpu_ns_per_cmd=median(points["native_cpu"]),evm_cpu_ns_per_cmd=median(points["evm_cpu"]),
                            native_peak_mib=median(points["native_rss"]),evm_peak_mib=median(points["evm_rss"])))
        for m,offset,c in [("native",-.12,COLORS[0]),("evm",.12,COLORS[1])]:
            axes[0].scatter(points[m], [i+offset]*len(SEEDS), s=17, alpha=.52, c=c,
                            label=("Native Rust" if m=="native" else "Solidity / REVM") if i==0 else None)
        axes[1].scatter(times,[i]*len(times),s=14,color="#abb8c3")
        axes[1].errorbar(median(times),i,xerr=[[median(times)-lo],[hi-median(times)]],
                         color=COLORS[0],fmt="D",capsize=4)
    for ax in axes:
        ax.set_yticks(range(len(PROFILES)),[LABELS[p] for p in PROFILES])
        ax.invert_yaxis()
        ax.grid(axis="x",color="#d4d9dd",linewidth=.6)
        ax.set_axisbelow(True)
    axes[0].set_xscale("log")
    axes[0].set_xlabel("Completed commands / second (log scale)")
    axes[0].legend(fontsize=8,loc="lower center",bbox_to_anchor=(.5,-.39),ncol=2,frameon=False)
    axes[1].set_xlabel("Paired EVM / native elapsed time")
    axes[1].xaxis.set_major_formatter(FuncFormatter(lambda x,_:f"{x:g}×"))
    axes[1].tick_params(labelleft=False)
    fig.suptitle("One-book sequential replay · six seeds per profile",fontweight="bold")
    print_figure(fig,out,"rq1-runtime")
    write_table(out/"rq1-summary.csv",summary)


def scheduler_panel(path, out):
    groups = {}
    for r in read_rows(path,"observations.jsonl"):
        key=r["scenario"],r["seed"],r["method"],r["workers"]
        if key in groups or r["status"]!="complete":
            raise ValueError(f"Invalid scheduler observation {key}")
        groups[key]=r
    if len(groups)!=300:
        raise ValueError("Expected the complete 300-row scheduler matrix")
    summary=[]
    for scenario in SCENARIOS:
        for method in NAMES:
            for workers in (1,2,4):
                values=defaultdict(list)
                for seed in SEEDS:
                    ref=groups[scenario,seed,"seq",1]
                    obs=groups[scenario,seed,method,workers]
                    if any(ref[k]!=obs[k] for k in ("counts","trace_sha256","initial_state_sha256","state_sha256","receipts_sha256")):
                        raise ValueError(f"Invalid scheduler pair {scenario}/{seed}/{method}")
                    counts, stats=obs["counts"],obs["stats"]
                    values["ratio"].append(ref["elapsed_ns"]/obs["elapsed_ns"])
                    values["rate"].append(counts["commands"]*1e9/obs["elapsed_ns"])
                    values["accepted"].append((counts["placements"]+counts["cancels"])*1e9/obs["elapsed_ns"])
                    for key in ("retries","fallback_commands","planning_ns","critical_path_max"):
                        values[key].append(stats[key])
                    blocks=sorted(obs["block_ns"])
                    values["p95_ms"].append(blocks[(95*len(blocks)+99)//100-1]/1e6)
                ratios=values["ratio"]
                lo,hi=interval(ratios)
                summary.append(dict(scenario=scenario,method=method,workers=workers,seeds=len(ratios),
                                    median_ratio=median(ratios),low95=lo,high95=hi,minimum=min(ratios),maximum=max(ratios),
                                    cmd_s=median(values["rate"]),accepted_s=median(values["accepted"]),
                                    median_seed_p95_block_ms=median(values["p95_ms"]),
                                    blocks_per_seed=len(blocks),median_retries=median(values["retries"]),
                                    median_fallback_commands=median(values["fallback_commands"]),
                                    median_planning_ms=median(values["planning_ns"])/1e6,
                                    median_max_critical_path=median(values["critical_path_max"])))
    write_table(out/"rq2-summary.csv",summary)
    fig,axes=plt.subplots(1,2,figsize=(9.6,4),layout="constrained")
    for j,(method,name) in enumerate(NAMES.items()):
        for ax,rows,offset in [
            (axes[0],[r for r in summary if r["scenario"]=="uniform" and r["method"]==method],(j-1)*.08),
            (axes[1],[r for r in summary if r["workers"]==4 and r["method"]==method],(j-1)*.17)]:
            centers=[r["median_ratio"] for r in rows]
            ax.errorbar([i+offset for i in range(len(rows))],centers,
                        yerr=[[m-r["low95"] for m,r in zip(centers,rows)],
                              [r["high95"]-m for m,r in zip(centers,rows)]],
                        fmt=["o","s","D"][j],color=COLORS[j],label=name,capsize=2.5,ms=4)
    axes[0].set_xticks(range(3),["1","2","4"])
    axes[0].set_xlabel("Workers · uniform books, 64 commands per block")
    axes[0].set_ylabel("Sequential / scheduler elapsed time (log scale)")
    axes[1].set_xticks(range(len(SCENARIOS)),[LABELS[s] for s in SCENARIOS],rotation=23,ha="right")
    axes[1].set_xlabel("Workload · four workers")
    for ax in axes:
        ax.axhline(1,ls="--",color="#545454",lw=1)
        ax.set_yscale("log")
        ax.grid(axis="y",lw=.5,alpha=.35)
    axes[0].legend(loc="upper center",bbox_to_anchor=(.5,-.22),ncol=3,fontsize=8,frameon=False)
    fig.suptitle("Multi-book schedulers · speed relative to sequential replay",fontweight="bold")
    print_figure(fig,out,"rq2-scheduling")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rq1",type=Path)
    parser.add_argument("rq2",type=Path)
    parser.add_argument("out",type=Path)
    args=parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    plt.rcParams.update({"axes.spines.top":False,"axes.spines.right":False,"font.size":9})
    evm_panel(args.rq1,args.out)
    scheduler_panel(args.rq2,args.out)


if __name__=="__main__":
    main()
