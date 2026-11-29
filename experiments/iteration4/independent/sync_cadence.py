"""Compare the signed canonical vote participation and proposal cadence in the two stock C runs."""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
from statistics import mean, median

from cadence import monad_protocol, read, require, summarize
from fresh_cadence import one_trial


def inspect(panel, case):
    run = read(case/"run.json")
    n = run["input"]["heights"]
    t = dict(key=case.name, seed=911, condition="C-stock", rate=4.92, pace_ms=300, delta_ms=50)
    require(n == 68 and run["input"]["seed"] == 911 and run["prelude"] == 8, "changed traced fixture")
    rows, signature_clock = one_trial(panel, case, t)
    _, end_to_end = summarize(case)
    blocks, rounds, _, _, votes, _, _ = monad_protocol(
        case/"certificates", run["input"]["manifest_sha256"], n+1)
    voters = Counter()
    adjacent = Counter()
    previous = None
    local = defaultdict(list)
    for h in range(9, n+1):
        signed = votes[blocks[h], rounds[h]]
        voters[len(signed)] += 1
        if previous is not None:
            adjacent[len(previous & set(signed))] += 1
        previous = set(signed)
        for signer, (stamp, _) in signed.items():
            local[signer].append((h, stamp))
    local_spans = [(later - earlier)/1e6 for clock in local.values()
                   for (_, earlier), (_, later) in zip(clock, clock[1:])]
    release = [(max(a["delivered_ns"])-a["scheduled_ns"])/1e6
               for a in read(case/"arrivals.json") if 9 <= a["height"] <= n]
    require(len(release) == 60 and len(rows) == 60, "incomplete release or signed cohort")
    elapsed = [(r["next_proposal_ns"]-r["proposal_ns"])/1e6 for r in rows]
    return dict(trial=case.name, protocol=signature_clock, end_to_end=end_to_end,
                actual_body_delivery_p95_ms=sorted(release)[math.ceil(.95*len(release))-1],
                latest_body_delivery_ms=max(release), mean_proposal_interval_ms=mean(elapsed),
                cohort_standalone_voters_per_height=dict(sorted(voters.items())),
                cohort_adjacent_common_standalone_voters=dict(sorted(adjacent.items())),
                median_observed_same_voter_intervote_ms=median(local_spans),
                distinct_votes_per_physical_replica={i:len(clock) for i,clock in sorted(local.items())})


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("traced", type=Path)
    p.add_argument("untraced", type=Path)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    d = dict(traced=inspect("syscall", a.traced), untraced=inspect("primary", a.untraced))
    require(d["traced"]["trial"] != d["untraced"]["trial"], "identical trials")
    a.output.write_text(json.dumps(d, indent=2) + "\n")
