"""Reconstruct latency growth height by height for three workload-matched deployments."""
import argparse
import csv
import gzip
import json
from pathlib import Path

CONDITIONS = {
    "B-stock": ("B · original HotStuff-family", "#0072B2"),
    "C-stock": ("C · original, 300 ms vote pace", "#B04620"),
    "C100-d100": ("C · 100 ms pace, same 500 ms round timeout", "#128267"),
}


def series(primary, seed):
    rows = []
    reference = None
    for name in CONDITIONS:
        trial = primary / f"{seed}-{name}"
        r = json.loads((trial / "run.json").read_bytes())
        if r["condition"]!=name or r["status"]!="complete" or r["offered_blocks_s"]!=4.92:
            raise ValueError("Unexpected trial configuration")
        digest = r["input"]["manifest_sha256"]
        if reference is not None and reference != digest:
            raise ValueError("Matched trials supplied different bodies")
        reference = digest
        available = {a["height"]:a["scheduled_ns"] for a in json.loads((trial/"arrivals.json").read_bytes())}
        times = {}
        with gzip.open(trial/"events.jsonl.gz","rt") as f:
            for line in f:
                row=json.loads(line)
                e=row["event"]
                if e["kind"] in ("executed","verified"):
                    times.setdefault((e["height"],e["kind"]),{}).setdefault(row["node"],e["mono_ns"])
        for h in range(r["prelude"]+1, r["input"]["heights"]+1):
            ns={k:sorted(times[h,k].values())[2] for k in ("executed","verified")}
            rows.append(dict(condition=name,seed=seed,height=h,
                             executed_s=(ns["executed"]-available[h])/1e9,
                             verified_s=(ns["verified"]-available[h])/1e9))
    return rows


def render(rows, output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig,axes=plt.subplots(2,1,figsize=(8,6),sharex=True,layout="constrained")
    for ax,metric,title in zip(axes,("executed_s","verified_s"),("Local execution on the third validator","Verified fill on the third validator")):
        for name,(label,color) in CONDITIONS.items():
            values=[r for r in rows if r["condition"]==name]
            ax.plot([r["height"] for r in values],[r[metric] for r in values],label=label,color=color,linewidth=2)
        ax.set(title=title,ylabel="Seconds since scheduled release",ylim=(0,None))
        ax.spines[["right","top"]].set_visible(False)
        ax.grid(axis="y",alpha=.2)
    axes[1].set_xlabel("Nonempty block height")
    axes[0].legend(loc="upper left",frameon=False,fontsize=9)
    fig.suptitle(f"Queueing under a 4.92 blocks/s offer · workload seed {rows[0]['seed']}",fontsize=14)
    fig.savefig(output,dpi=170)
    plt.close(fig)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("primary",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--seed",default=911,type=int)
    p.add_argument("--no-figure",action="store_true")
    a=p.parse_args()
    a.output.mkdir(parents=True,exist_ok=True)
    rows=series(a.primary,a.seed)
    with (a.output/"height-delays.csv").open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=rows[0],lineterminator="\n");w.writeheader();w.writerows(rows)
    if not a.no_figure:
        render(rows,a.output/"height-delays.png")
