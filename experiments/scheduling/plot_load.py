"""Reproduce the RQ2 finite-window response and classification figure."""
import argparse
from collections import defaultdict
import gzip
import json
import math
from pathlib import Path
import statistics

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.ticker import FuncFormatter

METHODS = [("seq","Sequential","#245eaa"), ("static","Partitioned","#d38200"),
           ("occ","Optimistic","#a23d60"), ("dag","Conflict DAG","#128477")]
SCENARIOS = [("uniform","Separate trading accounts"), ("shared","Shared trading accounts")]


def read(path):
    opener = gzip.open if path.suffix == ".gz" else open
    grouped = defaultdict(dict)
    with opener(path,"rt") as f:
        for line in f:
            row = json.loads(line)
            key = row["scenario"],row["method"],row["offered_commands_per_s"]
            if row["seed"] in grouped[key]:
                raise ValueError("duplicate seed/method/rate observation")
            grouped[key][row["seed"]] = row
    return grouped


def chart(primary, replication, output):
    if primary.keys() != replication.keys():
        raise ValueError("input key mismatch")
    for key in primary:
        if set(primary[key]) != set(replication[key]) or len(primary[key]) != 6:
            raise ValueError("each method/rate must have six paired seeds")
        for seed,row in primary[key].items():
            replica = replication[key][seed]
            for field in ("state_sha256","receipts_sha256","trace_sha256","initial_state_sha256","counts"):
                if row[field] != replica[field]:
                    raise ValueError("incomparable traces")
    rates=sorted({r for _,_,r in primary})
    if len(primary)!=len(METHODS)*len(SCENARIOS)*len(rates):
        raise ValueError("incomplete matrix")

    fig,axes=plt.subplots(2,2, figsize=(14.0,7.9),gridspec_kw={"width_ratios":[1.12,1]})
    fig.subplots_adjust(left=.077,right=.98,top=.835,bottom=.154,hspace=.56,wspace=.26)
    fig.suptitle("Scheduled block arrivals under native CLOB scheduling",fontsize=18,fontweight="bold",x=.077,y=.978,ha="left")
    fig.text(.077,.927,"Each point or cell summarizes six synthetic traces of 1,536 commands, dispatched in 24 blocks.",fontsize=11)
    cmap=LinearSegmentedColormap.from_list("passing",["#faf9f6","#97c9cb","#20656c"])
    for idx,(scenario,title) in enumerate(SCENARIOS):
        ax,heat=axes[idx]
        ax.set_title(title+"  ·  Block response",loc="left",fontweight="bold",fontsize=12)
        heat.set_title(title+"  ·  Passing seeds",loc="left",fontweight="bold",fontsize=12)
        matrix=[]
        for method,label,color in METHODS:
            pairs=[]
            for rate in rates:
                key=scenario,method,rate
                pairs.append(tuple(sum(r["summary"]["passes_finite_window"] for r in table[key].values())
                                   for table in (primary,replication)))
            matrix.append(pairs)
            for table,style in [(primary,"-"),(replication,"--")]:
                latency=[statistics.median(r["summary"]["p95_scheduled_to_completion_ns"]
                                           for r in table[scenario,method,rate].values())/1e6 for rate in rates]
                ax.plot(rates,latency,style,lw=1.8,marker="o" if style=="-" else None,ms=3.5,color=color,
                        label=label if style=="-" else None,alpha=1 if style=="-" else .73)
        ax.axhline(20,color="#6b6b6b",ls=":",lw=1)
        ax.text(rates[0],22,"20 ms criterion",fontsize=8,color="#575757")
        ax.set_xscale("log",base=2)
        ax.set_yscale("log")
        ax.set_xlim(rates[0]*.83,rates[-1]*1.20)
        ax.set_ylim(.025,250)
        ax.set_ylabel("Median seed p95 (ms)")
        ax.set_xticks(rates[::2])
        ax.xaxis.set_major_formatter(FuncFormatter(lambda x,_: f"{x/1000:g}k" if x<1e6 else f"{x/1e6:.2f}M"))
        ax.grid(axis="y",which="major",alpha=.24)
        ax.spines[["top","right"]].set_visible(False)
        heat.imshow([[sum(pair)/2 for pair in item] for item in matrix],vmin=0,vmax=6,cmap=cmap,aspect="auto")
        for i,row in enumerate(matrix):
            for j,(a,b) in enumerate(row):
                heat.text(j,i,f"{a}/{b}",ha="center",va="center",fontsize=9,
                          color="white" if a+b>=9 else "#172c32",fontweight="semibold")
        heat.set_yticks(range(len(METHODS)),[m[1] for m in METHODS],fontsize=9)
        heat.set_xticks(range(len(rates)),[str(round(math.log2(r))) for r in rates])
        heat.tick_params(length=0)
        for spine in heat.spines.values():
            spine.set_visible(False)
        heat.set_xlabel("Offered commands/s (power of two)")
        ax.set_xlabel("Offered commands/s")
    fig.legend(*axes[0,0].get_legend_handles_labels(),ncol=4,loc="upper left",
               bbox_to_anchor=(.073,.903),frameon=False,fontsize=9.5)
    fig.text(.077,.065,"Solid lines show the primary run and dashed lines the reproduction. Cell labels give passing seeds in primary/reproduction order (out of six each).",fontsize=9.4)
    fig.text(.077,.029,"A window passes at ≥99% completion by horizon, p95 response ≤20 ms, and a final-quarter mean backlog within one block of its first-quarter mean.",fontsize=9.4)
    with matplotlib.rc_context({"svg.hashsalt": "clob-rq2-load-v1","svg.fonttype":"none"}):
        fig.savefig(output,metadata={"Date":None})
    plt.close(fig)
    if output.suffix.lower() == ".svg":
        output.write_text("\n".join(line.rstrip() for line in output.read_text().splitlines()) + "\n")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("primary",type=Path)
    parser.add_argument("replication",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    chart(read(args.primary),read(args.replication),args.output)
