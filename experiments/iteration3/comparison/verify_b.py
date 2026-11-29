"""Audit HotStuff-family B signed histories, the observed leader interruption and traced peer sends."""
import argparse
from collections import Counter
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "experiments/consensus"))
from verify_trial import check_dispatch, check_events, checked, delivery_floors, expected_chain, verify, verify_qcs
from udp_bytes import count as collector_bandwidth


def read(path):
    return json.loads(path.read_bytes())


def chronological(trial, chain):
    local = [[] for _ in range(4)]
    clocks, reproduced = {}, {}
    last = 0
    with gzip.open(trial/"events.jsonl.gz", "rt") as handle:
        for line in handle:
            item=json.loads(line)
            node,e,t=item["node"],item["event"],item["observed_ns"]
            checked(0<=node<4 and t>=last and e["mono_ns"]<=t,"out-of-order observed event")
            last=t
            local[node].append(e)
            if e["kind"] not in ("ordered","executed","verified"):
                continue
            k=e["kind"],e["height"]
            checked(0<=k[1]<len(chain) and e["block_id"]==chain[k[1]]["block_id"],"noncanonical observer block")
            by=clocks.setdefault(k,{})
            by.setdefault(node,e["mono_ns"])
            if len(by)>=3:reproduced.setdefault(k,t)
    published=read(trial/"quorum.json")
    checked(len(published)==len(reproduced) and {(r["kind"],r["height"]):r["observed_ns"] for r in published}==reproduced,
            "third-observed timestamps differ from event stream")
    return local,clocks,reproduced


def bandwidth(trial, report):
    from math import isclose
    phases={e["name"]:e["unix_ns"] for e in report["phases"]}
    lo,hi=phases["begin_workload"],phases["all_verified_last_height"]
    ports={int(addr.rpartition(":")[2]):i for i,addr in enumerate(report["peers"])}
    checked(len(ports)==4 and hi>lo,"invalid bandwidth window/roster")
    totals=[[0]*4 for _ in range(4)]
    calls=Counter()
    p=re.compile(r"^(\d+\.\d+)\s+(sendto|sendmsg|sendmmsg)\((.*)\)\s+=\s+(-?\d+).*?<(\d+\.\d+)>$")
    dst=re.compile(r'sin_port=htons\((\d+)\), sin_addr=inet_addr\("127\.0\.0\.1"\)')
    for trace in sorted((trial/"trace").glob("udp.*.*")):
        source=int(trace.name.split(".")[1])
        checked(0<=source<4,"non-roster source")
        for line in trace.read_text().splitlines():
            if not re.search(r"\b(?:sendto|sendmsg|sendmmsg)\(",line):
                continue
            m=p.match(line)
            checked(m is not None and "<UDP:" in m[3].split(",",1)[0],"unknown UDP send record")
            completed=int((Decimal(m[1])+Decimal(m[5]))*10**9)
            result=int(m[4])
            if not lo<=completed<hi or result<=0:
                continue
            if m[2]=="sendmmsg":
                # For a partial sendmmsg, the return value is the completed
                # datagram count. Each completed msg_len is a payload byte count.
                chunks=re.split(r"\bmsg_hdr=",m[3])[1:result+1]
                checked(len(chunks)==result,"missing completed mmsg")
                peers=[]
                for chunk in chunks:
                    port=dst.search(chunk);size=re.search(r"\bmsg_len=(\d+)",chunk)
                    checked(port and size,"undecodable mmsg destination or length")
                    peers.append((int(port[1]),int(size[1])))
            else:
                matches=dst.findall(m[3])
                checked(len(matches)==1,"ambiguous UDP send destination")
                peers=[(int(matches[0]),result)]
            for port,n in peers:
                checked(port in ports and n>0,"unknown peer or datagram")
                totals[source][ports[port]]+=n
            calls[m[2]]+=1
    primary=collector_bandwidth(trial)
    checked(totals==primary["udp_payload_bytes"] and all(sum(r)>0 for r in totals),
            "independent UDP byte reconstruction differs")
    remote=sum(totals[i][j] for i in range(4) for j in range(4) if i!=j)
    self_bytes=sum(totals[i][i] for i in range(4))
    checked(remote==primary["remote_peer_bytes"] and self_bytes==primary["self_addressed_bytes"]
            and isclose(remote*1e9/(hi-lo),primary["remote_peer_bytes_per_s"]),"UDP summary mismatch")
    return dict(unix_window_ns=[lo,hi],successful_calls_in_window=dict(calls),udp_payload_bytes=totals,
                remote_peer_bytes=remote,self_addressed_bytes=self_bytes,
                remote_peer_bytes_per_s=remote*1e9/(hi-lo),
                remote_peer_bytes_per_nonempty_block=remote/report["input"]["heights"])


def diagnostic(trial,inputs,checker):
    report=read(trial/"diagnostic.json")
    checked(report["arm"]=="B" and report["input"]==read(inputs/"config.json"),"wrong B fixture")
    cfg=report["input"];n=cfg["heights"]
    checked(cfg["seed"]==347 and n==18 and cfg["batch_size"]==8 and len(report["affinity"])==4,"unmatched diagnostic settings")
    manifest=(inputs/"manifest.json").read_bytes()
    checked(sha256(manifest).hexdigest()==cfg["manifest_sha256"],"changed diagnostic manifest")
    chain=expected_chain(inputs,n+12,body_directory="bodies")
    logs,clocks,quorum=chronological(trial,chain)
    complete=report["status"]=="complete"
    tips=[max((e["height"] for e in log if e["kind"]=="verified"),default=0) for log in logs]
    nodes,nq,roster=verify_qcs(trial,chain,[n]*4 if complete else [h or -3 for h in tips],checker)
    arrivals=report["arrivals"]
    checked([a["height"] for a in arrivals]==list(range(1,len(arrivals)+1)),"missing release")
    phases=report["phases"]
    times={p["name"]:p["mono_ns"] for p in phases}
    checked(len(times)==len(phases) and list(times.values())==sorted(times.values()),"invalid phase ordering")
    for a in arrivals:
        checked(a["scheduled_ns"]<=a["started_ns"]<=min(a["delivered_ns"])
                and a["delivered_ns"]==sorted(a["delivered_ns"]) and len(a["delivered_ns"])==4,"arrival clocks")
    for i,node in enumerate(nodes):
        node["application_events"]=check_events(logs[i],chain,n if complete else tips[i])
        if any(e["kind"]=="vote_dispatch" for e in logs[i]):
            # An elected proposer killed with H1 withheld has no first-life
            # admission. Its one execution history starts only after relaunch.
            node["execution_and_votes"]=check_dispatch(logs[i],chain,"overlap",delivery_floors(arrivals,i))
        for e in logs[i]:
            if e["kind"] in ("ordered","verified"):
                checked(e["height"]+(3 if e["kind"]=="verified" else 0)<=node["commit_height"],"undurable reported order")
    result=dict(arm="B",case=report["case"],status=report["status"],error=report.get("error"),
                public_roster_sha256=roster,input_sha256=sha256(manifest).hexdigest(),
                distinct_aggregate_signatures_verified=nq,verified_tips=tips,nodes=nodes)
    if not complete:
        return result
    checked(len(arrivals)==n and all(len(clocks[k,h])==4 for h in range(1,n+1) for k in ("verified","executed","ordered")),
            "missing complete prefix after drain")
    checked(max(clocks["verified",n].values())<=times["all_verified_last_height"]
            and quorum["verified",8]<=times["quorum_verified_h8"],"phase precedes quorum observation")
    checked(all(a["started_ns"]>=times["begin_workload"] for a in arrivals),"release before measurement")
    counts=[sum(e["kind"]=="ready" for e in log) for log in logs]
    launches=Counter(x["node"] for x in report["launches"])
    checked(counts==[launches[i] for i in range(4)],"process-ready counts differ")
    if report["case"]=="leader":
        election=report["election"];i=election["node"];w=election["witness"]
        stop,start=times["elected_proposer_killed"],times["proposer_relaunched"]
        checked(w in logs[i] and w["height"]==1 and w["kind"]=="body_stalled" and w["missing"] is True,
                "elected proposer witness is absent")
        checked(w["mono_ns"]<=times["proposal_waiting_for_h1"]<=stop<=times["begin_workload"] and
                all(e["mono_ns"]>=arrivals[0]["started_ns"] for log in logs for e in log
                    if e["kind"] in ("admitted","executed","ordered","verified","vote_dispatch")),"proposer attribution before H1")
        relaunched=next(x["mono_ns"] for x in reversed(report["launches"]) if x["node"]==i)
        checked(counts[i]==2 and sum(counts)==5 and stop<quorum["verified",8]<=times["quorum_verified_h8"]<=relaunched<=start,
                "leader interruption chronology")
        checked(not any(stop<e["mono_ns"]<relaunched for e in logs[i]),"killed proposer active during outage")
        checked(all(clocks["verified",8][j]<relaunched for j in range(4) if j!=i)
                and clocks["verified",8][i]>relaunched,"H8 not confirmed by three surviving validators")
        checked(max(a["delivered_ns"][-1] for a in arrivals[:15])<=quorum["verified",8] and
                all(a["started_ns"]>=start for a in arrivals[15:]),"diagnostic release phases")
        result["election"]=dict(victim=i,witness=w,kill_to_3_observed_h8_ms=(quorum["verified",8]-stop)/1e6,
                                relaunch_to_victim_h8_ms=(clocks["verified",8][i]-relaunched)/1e6,
                                relaunch_to_victim_h18_ms=(clocks["verified",n][i]-relaunched)/1e6)
    else:
        checked(report["case"]=="bandwidth" and counts==[1]*4,"wrong intact topology")
        result["bandwidth"]=bandwidth(trial,report)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("panel",choices=["calibration","primary","repeat","diagnostics"])
    p.add_argument("raw",type=Path)
    p.add_argument("inputs",type=Path)
    p.add_argument("verifier",type=Path)
    p.add_argument("out",type=Path)
    args=p.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    indexed = {}
    if args.panel=="diagnostics":
        jobs=[(p.parent.name,p.parent,args.inputs) for p in sorted(args.raw.glob("*/diagnostic.json"))
              if read(p)["arm"]=="B"]
        checked(len(jobs)==2,"expected both B diagnostics")
    else:
        plan=read(args.raw/"plan.json")
        checked(plan["panel"]==args.panel,"incorrect B panel")
        indexed={t["key"]:t for t in plan["trials"] if t["arm"]=="B"}
        expected={"calibration":1,"primary":10,"repeat":4}[args.panel]
        checked(len(indexed)==expected,"missing or duplicate B trial in declared plan")
        jobs=[(k,args.raw/k,args.inputs/t["input"]) for k,t in indexed.items()]
    for key,trial,inputs in jobs:
        if args.panel=="diagnostics":d=diagnostic(trial,inputs,args.verifier.resolve())
        else:
            report=read(trial/"run.json")
            t=indexed[key]
            checked(report["panel"]=="RQ3B" and report["mode"]=="overlap" and report["input"]==read(inputs/"config.json")
                    and report["input"]["heights"]==t["heights"] and report["input"]["seed"]==t["seed"]
                    and report["input"]["batch_size"]==32 and report["offered_blocks_s"]==t["rate"]
                    and report["prelude"]==8 and report["restart"]==t["restart"]
                    and report["upstream_revision"]=="9c0694bae302c062609e425436fad4cf710b7fd7"
                    and report["protocol_revision"]=="98f3d051f91b5075a7014c20b77498763cb3bc94"
                    and report["native_revision"]=="983f98599c75b209c4eacd75135cb140bd648dc7"
                    and report.get("worker_delay_us",0)==0 and len(report["affinity"])==4,
                    "B metadata differs from frozen protocol/workload")
            if report["status"]=="complete":
                d=verify(trial,inputs,args.verifier.resolve())
            else:
                manifest=(inputs/"manifest.json").read_bytes()
                chain=expected_chain(inputs,report["input"]["heights"]+12,body_directory="bodies")
                logs,_,_=chronological(trial,chain)
                tips=[max((e["height"] for e in log if e["kind"]=="verified"),default=0) for log in logs]
                nodes,count,roster=verify_qcs(trial,chain,[v or -3 for v in tips],args.verifier.resolve())
                for i,log in enumerate(logs):nodes[i]["application_events"]=check_events(log,chain,tips[i])
                d=dict(status=report["status"],error=report.get("error"),input_sha256=sha256(manifest).hexdigest(),
                       public_roster_sha256=roster,nodes=nodes,verified_tips=tips,distinct_aggregate_signatures_verified=count)
        (args.out/(key+".json")).write_text(json.dumps(d,indent=2)+"\n")


if __name__=="__main__":
    main()
