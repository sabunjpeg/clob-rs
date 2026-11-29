"""Describe B's observed publication, quorum clocks, certified views and direct commit spacing."""
import argparse
import csv
import gzip
import json
import math
from pathlib import Path
import sqlite3
import tempfile


def positions(database, warm, last):
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"history.db"
        path.write_bytes(gzip.decompress(database.read_bytes()))
        db=sqlite3.connect(path.as_uri()+"?immutable=1",uri=True)
        try:
            views=dict(db.execute("SELECT height,view FROM history ORDER BY height"))
            direct=[h for (h,) in db.execute("SELECT DISTINCT committed FROM commit_witness ORDER BY committed")]
        finally:
            db.close()
    observed=[h for h in direct if warm<h<=last]
    before=max([h for h in direct if h<=warm],default=0)
    at_or_after=next(h for h in direct if h>warm)
    steps=[views[h]-views[h-1] for h in range(warm+1,last+1)]
    return dict(last_direct_before_cohort=before,first_direct_in_or_after_cohort=at_or_after,
                direct_heights_in_cohort=len(observed),certified_view_steps_over_one=sum(v>1 for v in steps),
                largest_certified_view_step=max(steps))


def inspect(path):
    run=json.loads((path/"run.json").read_bytes())
    if run["status"]!="complete" or run["restart"]:
        raise ValueError("requires a completed uninterrupted B trial")
    warm,n=run["prelude"],run["input"]["heights"]
    cohort=list(range(warm+1,n+1))
    arrivals=json.loads((path/"arrivals.json").read_bytes())
    clocks={}
    with gzip.open(path/"events.jsonl.gz","rt") as f:
        for raw in f:
            obs=json.loads(raw); e=obs["event"]
            if e["height"] in cohort and e["kind"] in ("ordered","executed","verified"):
                clocks.setdefault((e["kind"],e["height"]),{}).setdefault(obs["node"],e["mono_ns"])
    def third(kind,h):
        return sorted(clocks[kind,h].values())[2]
    def since_start(kind,h):
        return (third(kind,h)-run["start_ns"])/1e9
    first=cohort[0]
    first_verified=third("verified",first)
    quantiles={}
    for k in ("ordered","executed","verified"):
        lats=sorted((third(k,h)-arrivals[h-1]["scheduled_ns"])/1e6 for h in cohort)
        quantiles[k+"_p95_ms"]=lats[math.ceil(.95*len(lats))-1]
    row=dict(seed=run["input"]["seed"], offered_blocks_s=run["offered_blocks_s"], measured_blocks=len(cohort),
             first_measured_executed_s=since_start("executed",first),first_measured_ordered_s=since_start("ordered",first),
             first_measured_verified_s=since_start("verified",first),last_measured_verified_s=since_start("verified",n),
             measured_verified_span_ms=(third("verified",n)-first_verified)/1e6,
             fully_delivered_by_first_verified=sum(a["delivered_ns"][-1]<=first_verified for a in arrivals[warm:]),
             last_delivery_to_first_verified_ms=(first_verified-arrivals[-1]["delivered_ns"][-1])/1e6,**quantiles)
    nodes=[positions(path/"certificates"/f"node{i}.sqlite.gz",warm,n) for i in range(4)]
    for k in nodes[0]:
        row[k+"_min"]=min(v[k] for v in nodes)
        row[k+"_max"]=max(v[k] for v in nodes)
    return row


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("primary",type=Path)
    p.add_argument("repeat",type=Path)
    p.add_argument("output",type=Path)
    a=p.parse_args()
    rows=[]
    for directory in [a.primary,a.repeat]:
        plan=json.loads((directory/"plan.json").read_bytes())
        for t in plan["trials"]:
            if t["arm"]=="B" and not t["restart"]:
                rows.append(dict(panel=plan["panel"],key=t["key"],**inspect(directory/t["key"])))
    rows.sort(key=lambda r:(r["offered_blocks_s"],r["seed"]))
    if len(rows)!=12 or len({(r["seed"],r["offered_blocks_s"]) for r in rows})!=12:
        raise ValueError("incomplete or duplicated four-seed three-offer panel")
    with a.output.open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__=="__main__":
    main()
