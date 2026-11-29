"""Validate two complete ablation grids, compute paired effects, and draw figures."""
import argparse
from collections import defaultdict
import csv
import gzip
import json
from pathlib import Path
import statistics

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
import numpy as np

from ablate import METHODS, SCENARIOS, SEEDS

NAMES={"seq":"Sequential","static":"Original partition","occ":"Original optimistic","dag":"Original DAG",
       "static-coarse":"Coarse proof","static-move":"Owned books","occ-sparse":"Optimistic delta",
       "dag-sparse":"DAG delta","dag-inline":"DAG delta + inline","adaptive":"Adaptive"}
INTERVENTIONS=[("static","static-coarse","Conservative partition proof"),
               ("static-coarse","static-move","Move proven-disjoint books"),
               ("occ","occ-sparse","Sparse optimistic projection"),
               ("dag","dag-sparse","Sparse DAG projection"),
               ("dag-sparse","dag-inline","Inline singleton DAG levels"),
               ("static-move","adaptive","Adaptive selection")]
SCENARIO_NAMES={"uniform":"Uniform","shared":"Shared accounts","hot":"90% hot",
                "small-block":"16 commands","large-block":"256 commands"}
IDENTITY=["trace_sha256","initial_state_sha256","state_sha256","receipts_sha256","counts"]


def rows(path):
    opener=gzip.open if path.suffix==".gz" else open
    with opener(path,"rt") as stream:
        return [json.loads(line) for line in stream]


def grid(data):
    out={}
    for row in data:
        key=(row["scenario"],row["seed"],row["method"],row["workers"],row["repetition"])
        if key in out or row["status"]!="complete" or row["elapsed_ns"]<=0:
            raise ValueError(f"invalid or repeated observation {key}")
        out[key]=row
    expected={(s,i,m,w,r) for s in SCENARIOS for i in SEEDS for m,w in METHODS for r in range(2)}
    if set(out)!=expected:
        raise ValueError("missing or unexpected cells")
    for (s,i,_,_,_),row in out.items():
        if any(row[k]!=out[s,i,"seq",1,0][k] for k in IDENTITY):
            raise ValueError("mismatched semantic identities")
    return out


def estimate(table,scenario,base,base_workers,arm,workers,resamples):
    def elapsed(seed,method,n):
        return statistics.median(table[scenario,seed,method,n,i]["elapsed_ns"] for i in range(2))
    ratios=np.array([elapsed(seed,base,base_workers)/elapsed(seed,arm,workers) for seed in SEEDS])
    interval=np.quantile(np.median(ratios[resamples],axis=1),[.025,.975])
    return float(np.median(ratios)),float(interval[0]),float(interval[1])


def save_csv(path,items):
    with path.open("w",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=list(items[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(items)


def save_figure(fig,path):
    with matplotlib.rc_context({"svg.fonttype":"none","svg.hashsalt":"scheduler-iteration2"}):
        fig.savefig(path,metadata={"Date":None})
    plt.close(fig)
    path.write_text("\n".join(s.rstrip() for s in path.read_text().splitlines())+"\n")


def ablation_figure(items,out):
    scopes=["uniform","shared","hot","small-block","large-block"]
    lookup={(row["scenario"],row["arm"]):row for row in items if row["workers"]==4 and row["kind"]=="increment"}
    fig,axes=plt.subplots(1,2,figsize=(14,6))
    fig.subplots_adjust(top=.81,left=.22,right=.97,wspace=.1,bottom=.16)
    fig.suptitle("Contribution of scheduler changes at four workers",x=.025,ha="left",fontsize=17,fontweight="bold")
    fig.text(.025,.885,"Each cell gives the median paired time ratio across six trace seeds. A ratio above 1× means the change reduced elapsed time.",fontsize=10.5)
    for ax,series,label in zip(axes,["primary","repeat"],["Primary run","Independent reproduction"]):
        matrix=np.array([[lookup[s,arm][series] for s in scopes] for _,arm,_ in INTERVENTIONS])
        shade=np.clip(np.log2(matrix),-3,3)
        ax.imshow(shade,vmin=-3,vmax=3,cmap="RdBu",aspect="auto")
        for i in range(len(INTERVENTIONS)):
            for j in range(len(scopes)):
                value=matrix[i,j]
                ax.text(j,i,f"{value:.2f}×",ha="center",va="center",fontsize=9.5,
                        color="white" if abs(shade[i,j])>2.2 else "#171f24")
        ax.set_xticks(range(len(scopes)),[SCENARIO_NAMES[s] for s in scopes],rotation=23,ha="right")
        ax.set_yticks(range(len(INTERVENTIONS)),[n for _,_,n in INTERVENTIONS] if series=="primary" else [])
        ax.set_title(label,loc="left",fontsize=12,fontweight="bold")
        ax.tick_params(length=0)
        for sp in ax.spines.values():sp.set_visible(False)
    fig.text(.025,.025,"Blue indicates faster replay and red indicates slower replay. Planning, dispatch, validation, fallback, and receipt assembly are included.",fontsize=9)
    save_figure(fig,out/"ablations.svg")


def scaling_figure(items,out):
    lookup={(r["scenario"],r["arm"],r["workers"]):r for r in items if r["kind"]=="sequential"}
    groups=[["static","static-coarse","static-move","adaptive"],["occ","occ-sparse"],["dag","dag-sparse","dag-inline"]]
    colors=["#324d68","#b16a03","#007969","#96345a"]
    fig,axes=plt.subplots(3,3,figsize=(12.5,9.4),sharey="row",sharex=True)
    fig.subplots_adjust(top=.88,left=.09,bottom=.099,right=.98,wspace=.15,hspace=.43)
    fig.suptitle("Worker scaling relative to direct sequential replay",x=.055,ha="left",fontsize=17,fontweight="bold")
    fig.text(.055,.925,"Points show paired median speedup, ribbons show the primary 95% seed-bootstrap interval, and dashed lines show the independent estimate.",fontsize=9.6)
    for i,methods in enumerate(groups):
        for j,sc in enumerate(["uniform","shared","hot"]):
            ax=axes[i,j]
            for k,m in enumerate(methods):
                vals=[lookup[sc,m,w] for w in [1,2,4]]
                ax.plot([1,2,4],[v["primary"] for v in vals],"-o",ms=3.5,lw=1.5,color=colors[k],label=NAMES[m])
                ax.fill_between([1,2,4],[v["primary_lo"] for v in vals],[v["primary_hi"] for v in vals],color=colors[k],alpha=.1)
                ax.plot([1,2,4],[v["repeat"] for v in vals],"--",lw=1.2,color=colors[k],alpha=.85)
            ax.axhline(1,ls=":",color="#333",lw=.8)
            ax.set_xscale("log",base=2)
            ax.set_yscale("log")
            ax.set_xticks([1,2,4],["1","2","4"])
            ax.grid(axis="y",alpha=.22)
            ax.spines[["top","right"]].set_visible(False)
            if i==0:ax.set_title(SCENARIO_NAMES[sc],loc="left",fontweight="bold")
            if i==2:ax.set_xlabel("Workers")
            if j==0:ax.set_ylabel("Speedup (×)")
            if j==1:
                ax.legend(loc="upper center",bbox_to_anchor=(.5,-.09 if i<2 else -.33),ncol=len(methods),fontsize=8,frameon=False)
    save_figure(fig,out/"scaling.svg")


def profile_figure(profiles,out):
    keys=[("seq",1),("static",4),("occ",4),("dag",4)]
    fig,axes=plt.subplots(1,2,figsize=(11.5,4.8))
    fig.subplots_adjust(left=.105,right=.98,wspace=.25,top=.83,bottom=.2)
    fig.suptitle("Where the original schedulers spend resources",x=.04,ha="left",fontsize=16,fontweight="bold")
    for scenario,color in [("uniform","#245eaa"),("shared","#128477"),("hot","#a23d60")]:
        allocations=[]; residuals=[]
        for arm,w in keys:
            group=[r for r in profiles if r["scenario"]==scenario and r["method"]==arm and r["workers"]==w]
            alloc=[r for r in group if r["diagnostic_build"]=="allocation-profile"]
            stages=[r for r in group if r["diagnostic_build"]=="profile"]
            allocations.append(statistics.median(r["allocation_profile"]["requested_bytes"]/(1024*1024) for r in alloc))
            residuals.append(100*statistics.median((r["stats"]["diagnostic"]["pool_wall_ns"]-r["stats"]["diagnostic"]["busiest_worker_ns"])/r["elapsed_ns"] for r in stages))
        axes[0].plot(range(4),allocations,"-o",color=color,label=SCENARIO_NAMES[scenario])
        axes[1].plot(range(4),residuals,"-o",color=color)
    axes[0].set_yscale("log")
    axes[0].set_ylabel("Requested allocation volume (MiB)")
    axes[1].set_ylabel("Share of trace wall time (%)")
    axes[0].set_title("Allocation requests over one replay",loc="left",fontsize=11,fontweight="bold")
    axes[1].set_title("Pool time beyond busiest private worker",loc="left",fontsize=11,fontweight="bold")
    for ax in axes:
        ax.set_xticks(range(4),["Sequential","Partitioned","Optimistic","DAG"])
        ax.grid(axis="y",alpha=.22)
        ax.spines[["top","right"]].set_visible(False)
    fig.legend(*axes[0].get_legend_handles_labels(),loc="lower center",ncol=3,frameon=False)
    save_figure(fig,out/"profile.svg")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ["primary","replication","profile","output"]:p.add_argument(key,type=Path)
    a=p.parse_args()
    a.output.mkdir(parents=True,exist_ok=True)
    one,two=grid(rows(a.primary)),grid(rows(a.replication))
    if any(any(one[k][f]!=two[k][f] for f in IDENTITY) for k in one):raise ValueError("replica semantic mismatch")
    resamples=np.random.default_rng(20261130).integers(0,len(SEEDS),size=(10000,len(SEEDS)))
    items=[]; counters=[]
    for scenario in SCENARIOS:
        for kind,pairs in [("sequential",[("seq",arm,"") for arm,_ in METHODS if arm!="seq"]),
                           ("increment",INTERVENTIONS)]:
            for base,arm,_ in dict.fromkeys(pairs):
                for w in (1,2,4):
                    base_w=1 if base=="seq" else w
                    med,lo,hi=estimate(one,scenario,base,base_w,arm,w,resamples)
                    rep,rl,rh=estimate(two,scenario,base,base_w,arm,w,resamples)
                    items.append(dict(kind=kind,scenario=scenario,base=base,arm=arm,workers=w,primary=med,primary_lo=lo,
                                      primary_hi=hi,repeat=rep,repeat_lo=rl,repeat_hi=rh))
        for method,w in METHODS:
            cell=[one[scenario,s,method,w,r] for s in SEEDS for r in (0,1)]
            counter=dict(scenario=scenario,arm=method,workers=w,seed_count=len(SEEDS),run_count=len(cell),
                         median_ms=statistics.median(r["elapsed_ns"]/1e6 for r in cell),
                         median_completed_per_s=statistics.median(r["counts"]["commands"]*1e9/r["elapsed_ns"] for r in cell))
            for name in ["planning_ns","retries","worker_dispatches","sparse_projections","singleton_direct_commands",
                         "owned_partition_blocks","fallback_commands","adaptive_direct_blocks","adaptive_partition_attempts"]:
                counter["median_"+name]=statistics.median(r["stats"][name] for r in cell)
            counter["median_private_worker_time_fraction"]=statistics.median(
                (sum(r["stats"]["projection_worker_ns"])+sum(r["stats"]["owned_worker_ns"]))/(w*r["elapsed_ns"])
                for r in cell)
            counters.append(counter)
    save_csv(a.output/"effects.csv",items)
    save_csv(a.output/"counters.csv",counters)
    ablation_figure(items,a.output)
    scaling_figure(items,a.output)
    profile_figure(rows(a.profile),a.output)


if __name__=="__main__":
    main()
