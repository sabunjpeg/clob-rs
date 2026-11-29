"""Create tabular pair contrasts and research figures from archived pipeline trials."""
import argparse
import csv
import json
from pathlib import Path
from statistics import median
from analyze import analyze


def render(archives, out):
    from matplotlib import pyplot as plt
    out.mkdir(parents=True, exist_ok=True)
    results, failures = [], []
    for archive in archives:
        plan=json.loads((archive/"plan.json").read_bytes())
        for t in plan["trials"]:
            directory=archive/t["key"]
            run=json.loads((directory/"run.json").read_bytes())
            if run["status"]!="complete":
                failures.append(dict(panel=plan["panel"],trial=t,reason=run.get("error")))
                continue
            results.append(dict(panel=plan["panel"],key=t["key"],**analyze(directory)))
    (out/"summary.json").write_text(json.dumps(dict(trials=results,failures=failures),indent=2)+"\n")
    group_keys = sorted({(r["panel"],r["offered_commands_s"],r["mode"])
                         for r in results if r["recovery"] is None})
    with (out/"rates.csv").open("w") as f:
        writer=csv.writer(f)
        writer.writerow(["panel","offered_commands_s","mode","complete_trials","finite_window_passes",
                         "verified_commands_s_median","verified_commands_s_min","verified_commands_s_max",
                         "ordered_p50_ms","execution_p50_ms","verified_p50_ms","verified_p95_ms",
                         "verified_p99_ms","observer_verified_p95_ms","last_quarter_mean_pending",
                         "peak_ordered_unexecuted","max_admitted_unexecuted","fraction_votes_early",
                         "drain_ms_median","window_seconds_median"])
        for panel,rate,mode in group_keys:
            sample=[r for r in results if r["recovery"] is None and
                    (r["panel"],r["offered_commands_s"],r["mode"])==(panel,rate,mode)]
            throughput=[r["verified_commands_s"] for r in sample]
            stages=[median(r["scheduled_to_quorum_ms"][kind][q] for r in sample)
                    for kind,q in (("ordered","p50"),("executed","p50"),("verified","p50"),
                                   ("verified","p95"),("verified","p99"),("verified_observed","p95"))]
            writer.writerow([panel,rate,mode,len(sample),sum(r["sustainable_over_trial"] for r in sample),
                             median(throughput),min(throughput),max(throughput),*stages,
                             median(r["last_quarter_pending"]["mean"] for r in sample),
                             max(z["peak"] for r in sample for z in r["node_ordered_unexecuted"]),
                             max(r["max_admitted_unexecuted"] for r in sample),
                             sum(r["votes_before_current_execution"] for r in sample)/sum(r["votes"] for r in sample),
                             median(r["drain_ms"] for r in sample),median(r["measured_seconds"] for r in sample)])
    pairs={}
    for row in results:
        if row["recovery"] is None:
            pairs.setdefault((row["panel"],row["seed"],row["offered_blocks_s"]),{})[row["mode"]]=row
    with (out/"pairs.csv").open("w") as f:
        fields=["panel","seed","rate","ordered_p50_ratio","executed_p50_ratio","verified_p50_ratio",
                "verified_p95_ratio","verified_p99_ratio","verified_throughput_ratio"]
        writer=csv.writer(f)
        writer.writerow(fields)
        for (panel,seed,rate),ms in sorted(pairs.items()):
            if "gated" not in ms or "overlap" not in ms:
                continue
            a,b=ms["gated"],ms["overlap"]
            ratio=[b["scheduled_to_quorum_ms"][kind][q]/a["scheduled_to_quorum_ms"][kind][q]
                   for kind,q in (("ordered","p50"),("executed","p50"),("verified","p50"),
                                  ("verified","p95"),("verified","p99"))]
            writer.writerow([panel,seed,rate,*ratio,b["verified_commands_s"]/a["verified_commands_s"]
                             if a["verified_commands_s"] else None])
    fig, axes=plt.subplots(1,3,figsize=(12,4),constrained_layout=True)
    primary=[r for r in results if r["panel"]=="primary" and r["recovery"] is None]
    if not primary:
        raise ValueError("No completed primary trials")
    rates=sorted({r["offered_commands_s"] for r in primary})
    for mode,color,label in (("gated","#7851a9","A · gated"),("overlap","#087e83","B · asynchronous")):
        for i,y_label in enumerate(("Verified throughput (commands/s)","Time to verified finality, p95 (ms)",
                                    "Scheduled, awaiting verification (blocks)")):
            ax=axes[i]
            xpoints,ypoints=[],[]
            for x in rates:
                pool=[r for r in primary if r["mode"]==mode and r["offered_commands_s"]==x]
                vals=[(r["verified_commands_s"],r["scheduled_to_quorum_ms"]["verified"]["p95"],
                       r["last_quarter_pending"]["mean"])[i] for r in pool]
                if vals:
                    xpoints.append(x)
                    ypoints.append(median(vals))
                    ax.scatter([x]*len(vals),vals,alpha=.45,s=18,color=color)
            ax.plot(xpoints,ypoints,marker="o",label=label,color=color)
            repeat=[r for r in results if r["panel"]=="repeat" and r["mode"]==mode
                    and r["recovery"] is None]
            if repeat:
                ys=[(r["verified_commands_s"],r["scheduled_to_quorum_ms"]["verified"]["p95"],
                     r["last_quarter_pending"]["mean"])[i] for r in repeat]
                ax.scatter([r["offered_commands_s"] for r in repeat],ys,marker="D",s=35,
                           facecolors="none",edgecolors=color,label=f"{label[0]} · repeat")
            ax.set_xlabel("Offered commands/s")
            ax.set_ylabel(y_label)
            ax.grid(axis="y",alpha=.22)
            ax.spines[["top","right"]].set_visible(False)
    for ax in axes:
        ax.set_xticks(rates, [f"{v:,.1f}".rstrip("0").rstrip(".") for v in rates])
    axes[1].set_yscale("log")
    axes[1].set_ylabel("Time to verified finality, p95 (ms, log scale)")
    axes[0].plot([min(rates),max(rates)],[min(rates),max(rates)],"--",color="0.65",label="Offered rate")
    axes[0].legend(frameon=False,fontsize=8)
    fig.suptitle("Execution gating and delayed commitment on four local validators")
    for ext in ("png","svg"):
        fig.savefig(out/f"pipeline.{ext}",dpi=180)
    plt.close(fig)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("out",type=Path)
    p.add_argument("archives",nargs="+",type=Path)
    args=p.parse_args()
    render(args.archives,args.out)
