"""Explain every eligible signed proposal interval in each fresh C trial and disclose coverage."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
from statistics import median

from cadence import monad_protocol, read, require


def one_trial(panel, case, trial):
    run = read(case/"run.json")
    first, end = run["prelude"] + 1, run["input"]["heights"]
    triggers = {}
    cohort_triggers = Counter()
    blocks, rounds, proposals, _, votes, qcs, timeouts = monad_protocol(
        case/"certificates", run["input"]["manifest_sha256"], end + 1, allow_short_tail=True, vote_triggers=triggers)
    rows = []
    for h in range(first, end + 1):
        rd = rounds[h]
        pr = rounds[h - 1]
        nr = rounds[h + 1]
        require(pr < rd < nr, "certified lineage does not advance")
        early = sorted(t for t, _, signed_rd in proposals[h] if signed_rd == rd)
        late = sorted(t for t, _, signed_rd in proposals[h + 1] if signed_rd == nr)
        subject = blocks[h], rd
        cohort_triggers.update(triggers[(*subject, node)] for node in votes[subject])
        observed_votes = sorted(v[0] for v in votes[subject].values())
        tv = observed_votes[2] if len(observed_votes) >= 3 else None
        to = min(qcs[subject], default=None)
        row = dict(panel=panel, trial=trial["key"], condition=trial["condition"], seed=trial["seed"],
                   offered_blocks_s=trial["rate"], pace_ms=trial["pace_ms"], delta_ms=trial["delta_ms"],
                   height=h, block_round=rd, parent_round_gap=rd-pr, next_round_gap=nr-rd,
                   timeout_senders=sum(len(timeouts[k]) for k in range(pr+1, rd+1)),
                   timeout_rounds=sum(bool(timeouts[k]) for k in range(pr+1, rd+1)),
                   unique_standalone_voters=len(observed_votes),
                   same_round_send_vote_inputs=sum(v[1] for v in votes[subject].values()),
                   proposal_ns=early[0] if early else None, next_proposal_ns=late[0] if late else None,
                   third_vote_ns=tv, first_qc_egress_ns=to)
        if rd-pr != 1 or nr-rd != 1:
            status = "skipped_certified_round"
        elif not early or not late:
            status = "canonical_proposal_egress_unobserved"
        elif tv is None:
            status = "insufficient_standalone_vote_egress"
        elif to is None:
            status = "external_qc_witness_unobserved"
        elif not early[0] <= tv <= to <= late[0]:
            status = "external_events_do_not_form_monotonic_partition"
        else:
            status = "direct_successor_complete"
        row["interval_status"] = status
        rows.append(row)
    comparable = [r for r in rows if r["interval_status"] == "direct_successor_complete"]
    def ms(a, b):
        return median((r[b] - r[a])/1e6 for r in comparable) if comparable else None
    package = dict(panel=panel, key=trial["key"], condition=trial["condition"], status="complete", seed=trial["seed"],
                   expected_pace_ms=trial["pace_ms"], measured_heights=len(rows),
                   prelude_heights=first-1, right_censored_at_H=end,
                   direct_certified_parent_steps=sum(r["parent_round_gap"] == 1 for r in rows),
                   skipped_certified_rounds=sum(r["parent_round_gap"] - 1 for r in rows),
                   emitted_timeout_senders_rounds=sum(r["timeout_senders"] for r in rows),
                   emitted_timeout_rounds=sum(r["timeout_rounds"] for r in rows),
                   unique_observed_standalone_votes=sum(r["unique_standalone_voters"] for r in rows),
                   same_round_send_vote_inputs=sum(r["same_round_send_vote_inputs"] for r in rows),
                   observed_vote_wal_triggers=dict(sorted(cohort_triggers.items())),
                   interval_coverage=dict(sorted(Counter(r["interval_status"] for r in rows).items())),
                   proposal_to_third_vote_ms=ms("proposal_ns", "third_vote_ns"),
                   third_vote_to_qc_egress_ms=ms("third_vote_ns", "first_qc_egress_ns"),
                   qc_egress_to_next_proposal_ms=ms("first_qc_egress_ns", "next_proposal_ns"),
                   proposal_spacing_ms=ms("proposal_ns", "next_proposal_ns"))
    return rows, package


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--panel", choices=("primary", "repeat", "profile", "capacity"), action="append")
    args = p.parse_args()
    all_rows = []
    summaries = []
    for panel in args.panel or ("primary", "repeat", "capacity", "profile"):
        directory = args.root/panel
        plan = read(directory/"plan.json")
        for trial in plan["trials"]:
            if trial["arm"] != "C":
                continue
            case = directory/trial["key"]
            run = read(case/"run.json")
            if run["status"] != "complete":
                summaries.append(dict(panel=panel, key=trial["key"], status=run["status"], reason=run.get("error")))
                continue
            require(run["condition"] == trial["condition"] and run["vote_pace_ms"] == trial["pace_ms"]
                    and run["delta_ms"] == trial["delta_ms"] and run["input"]["heights"] == trial["heights"]
                    and run["input"]["seed"] == trial["seed"], "configuration mismatch")
            if trial["condition"] != "C-stock":
                require(run["configured_vote_pace_ms_by_replica"] == [trial["pace_ms"]] * 4, "pace readback")
            rows, summary = one_trial(panel, case, trial)
            summaries.append(summary)
            all_rows.extend(rows)
    require(all_rows, "no completed C rows")
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out/"c-heights.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(all_rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(all_rows)
    (args.out/"c-cadence.json").write_text(json.dumps(summaries, indent=2) + "\n")


if __name__ == "__main__":
    main()
