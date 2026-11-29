"""Compare the source of C's verification difference across the two intact seed-911 runs."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
from statistics import mean, median
import sys

import rlp

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"experiments/iteration4/independent"))
from cadence import complete_jsonl, monad_protocol, number, read_wal, summarize


def timer_origins(d, rows):
    certs = d/"certificates"
    run = json.loads((d/"run.json").read_bytes())
    manifest = run["input"]["manifest_sha256"]
    roster = hashlib.sha256((certs/"roster.json").read_bytes()).digest()
    canonical, rounds, _, _, votes, _, _ = monad_protocol(certs, manifest, 69)
    triggers = Counter()
    spans = []
    for node in range(4):
        base = certs/f"node{node}"
        binding = hashlib.sha256(b"clob-rs/monad-wal/1\0" + node.to_bytes(8,"big")
                                 + roster + bytes.fromhex(manifest)).digest()
        wal = read_wal((base/"wal.bin").read_bytes(), binding)
        events, _ = complete_jsonl(base/"protocol.jsonl")
        by_time = {(e["round"],e["mono_ns"]):e for e in events if e["kind"]=="Vote"}
        times = []
        for row in rows:
            h, rd = row["height"], row["certified_round"]
            observed = votes[canonical[h],rd]
            if node not in observed:
                continue
            when, same_round = observed[node]
            event = by_time[rd,when]
            trigger = rlp.decode(wal.events[event["wal_event"]-1][1])
            times.append(when)
            if trigger[0] == b"\x01" and trigger[1][0] == b"\x04":
                gap = rd-number(trigger[1][1])
                if same_round != (gap==0):
                    raise ValueError("timer subject and signed vote disagree")
                triggers[f"vote_round_minus_timer_round_{gap}"] += 1
            else:
                triggers[f"non_timer_event_{number(trigger[0])}_{number(trigger[1][0])}"] += 1
        spans.extend((b-a)/1e6 for a,b in zip(times,times[1:]))
    quorums = []
    for h in range(8,69):
        signers = votes[canonical[h],rounds[h]]
        quorums.append(set(sorted(signers,key=lambda n:signers[n][0])[:3]))
    return dict(first_vote_wal_inputs=dict(triggers), consecutive_local_vote_intervals=len(spans),
                same_voter_elapsed_ms=dict(min=min(spans),median=median(spans),max=max(spans)),
                first_three_voter_set_changes=sum(a!=b for a,b in zip(quorums,quorums[1:])),
                certified_heights_with_three_observed_voters=sum(r["unique_voters"]==3 for r in rows))


def project(d):
    rows, summary = summarize(d)
    stamps = {}
    with gzip.open(d/"events.jsonl.gz", "rt") as f:
        for line in f:
            record = json.loads(line)
            event = record["event"]
            if event["kind"]=="verified":
                stamps.setdefault(event["height"],{}).setdefault(record["node"],event["mono_ns"])
    verified = {h: sorted(nodes.values())[2] for h,nodes in stamps.items() if len(nodes)>=3}
    groups = []
    for group in [rows]+[rows[i:i+15] for i in range(0,60,15)]:
        # Outbound aggregate-QC witnesses are locally observed. Compare successive heights in the group.
        qc_gaps = [(b["earliest_outbound_qc_ns"]-a["earliest_outbound_qc_ns"])/1e6
                   for a,b in zip(group,group[1:])]
        prop_gaps = [(r["next_proposal_ns"]-r["proposal_ns"])/1e6 for r in group]
        votewait = [(r["signed_vote3_ns"]-r["proposal_ns"])/1e6 for r in group]
        pending = [r["height"]-sum(verified.get(h,10**30)<=r["scheduled_ns"] for h in range(1,r["height"]+1))
                   for r in group]
        groups.append(dict(first=group[0]["height"],last=group[-1]["height"],
              skipped_rounds=sum(r["parent_round_gap"]-1 for r in group),
              timeout_node_rounds=sum(r["timeout_senders"] for r in group),
              observed_direct_voters=sum(r["unique_voters"] for r in group),
              same_round_vote_timer_triggers=sum(r["vote_timer_triggers"] for r in group),
              proposal_spacing_ms=dict(mean=mean(prop_gaps),median=median(prop_gaps),min=min(prop_gaps),
                                     max=max(prop_gaps),below_200ms=sum(v<200 for v in prop_gaps)),
              proposal_to_third_direct_vote_ms=dict(mean=mean(votewait),median=median(votewait)),
              successive_outbound_qc_ms=dict(samples=len(qc_gaps),mean=mean(qc_gaps),median=median(qc_gaps)),
              scheduled_minus_third_verified_at_release=dict(first=pending[0],median=median(pending),last=pending[-1])))
    return dict(cadence_summary=summary, groups=groups, voters=timer_origins(d,rows))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("traced_C",type=Path)
    p.add_argument("control_C",type=Path)
    a=p.parse_args()
    print(json.dumps(dict(traced=project(a.traced_C), untraced=project(a.control_C)),indent=2))
