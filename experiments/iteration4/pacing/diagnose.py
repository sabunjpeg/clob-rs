"""Recover cadence and the original trigger for each standalone vote from published, audited archives."""
import argparse
import csv
import gzip
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys

import rlp
from blake3 import blake3

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "iteration3/c-audit"))
from wal import complete_jsonl, read_wal, require


def read(path):
    return json.loads(path.read_bytes())


def digest(data):
    return hashlib.sha256(data).digest()


def p95(values):
    return sorted(values)[math.ceil(len(values) * .95) - 1]


def ms(value):
    return round(value / 1_000_000, 5)


def c_timers(directory, n, prelude, manifest_digest):
    certificates = directory / "certificates"
    roster = digest((certificates / "roster.json").read_bytes())
    proposals = {}
    votes_by_round = {}
    header_rounds = {}
    counts = dict(timer_fired=0, standalone_votes=0, canonical_round_gaps=0)
    for node in range(4):
        base = certificates / f"node{node}"
        binding = digest(b"clob-rs/monad-wal/1\0" + node.to_bytes(8, "big") + roster + manifest_digest)
        wal = read_wal((base / "wal.bin").read_bytes(), binding)
        markers = [read(base / f"ledger/finalized/{h}.json") for h in range(prelude + 1, n + 1)]
        by_id = {m["block_id"]: m["height"] for m in markers}
        if node == 0:
            header_rounds = {m["height"]: m["block_round"] for m in markers}
            counts["canonical_round_gaps"] = sum(b["block_round"] != a["block_round"] + 1
                                                  for a, b in zip(markers, markers[1:]))
        seen = set()
        for event in complete_jsonl(base / "protocol.jsonl")[0]:
            kind = event["kind"]
            if kind not in ("Vote", "Proposal") or event["wire_sha256"] in seen:
                continue
            seen.add(event["wire_sha256"])
            packet = (base / "wire" / event["wire_sha256"]).read_bytes()
            require(digest(packet).hex() == event["wire_sha256"], "outbound digest")
            message = rlp.decode(packet, strict=True)[2][0][1][2]
            block_id = (message[0][0] if kind == "Vote" else blake3(rlp.encode(message[2][0])).digest()).hex()
            h = by_id.get(block_id)
            if h is None:
                continue
            if kind == "Vote":
                votes_by_round.setdefault((h, event["round"]), {})[node] = event["mono_ns"]
                counts["standalone_votes"] += 1
                index = event["wal_event"]
                require(index >= 1, "missing triggering WAL event")
                original_input = wal.events[index - 1][1]
                counts["timer_fired"] += original_input == rlp.encode([1, [4, event["round"]]])
            else:
                proposals[h] = min(proposals.get(h, event["mono_ns"]), event["mono_ns"])
    # Only compare original-round signed shares for adjacent header rounds. Timing a
    # local emission from the shared clock does not imply delivery at the next proposer.
    quorum_lags, prevote_lags = [], []
    for h in range(prelude + 1, n):
        times = sorted(votes_by_round.get((h, header_rounds[h]), {}).values())
        if len(times) >= 3 and header_rounds[h + 1] == header_rounds[h] + 1:
            prevote_lags.append(times[2] - times[0])
            quorum_lags.append(proposals[h + 1] - times[2])
    counts["adjacent_three_standalone_coverage"] = len(quorum_lags)
    if quorum_lags:
        counts["first_to_third_standalone_p50_ms"] = ms(statistics.median(prevote_lags))
        counts["third_standalone_to_next_proposal_p50_ms"] = ms(statistics.median(quorum_lags))
    return proposals, counts


def summarize(directory):
    run = read(directory / "run.json")
    arm = directory.name.rsplit("-", 1)[-1]
    prelude, n = run["prelude"], run["input"]["heights"]
    heights = range(prelude + 1, n + 1)
    arrivals = {a["height"]: a["scheduled_ns"] for a in read(directory / "arrivals.json")}
    stages = {}
    with gzip.open(directory / "events.jsonl.gz", "rt") as stream:
        for line in stream:
            record = json.loads(line)
            e = record["event"]
            h = e.get("height")
            if h in heights and e["kind"] in {"admitted", "executed", "verified", "ordered", "vote_dispatch"}:
                stages.setdefault((record["node"], h, e["kind"]), e)
    canonical = {}
    for h in heights:
        for node in range(4):
            e = stages[node, h, "verified"]
            ids = (e["block_id"], e.get("upstream_id"))
            require(canonical.setdefault(h, ids) == ids, "verified identities differ")
    work = []
    for node in range(4):
        for h in heights:
            admit = stages[node, h, "admitted"]
            execution = stages[node, h, "executed"]
            require(admit["block_id"] == execution["block_id"] == canonical[h][0], "execution identity mismatch")
            work.append(execution["mono_ns"] - admit["mono_ns"])
    votes = {}
    # A round can be repeated or a candidate can become noncanonical. Use only matching dispatches.
    with gzip.open(directory / "events.jsonl.gz", "rt") as stream:
        for line in stream:
            e = json.loads(line)["event"]
            h = e.get("height")
            if (e["kind"] == "vote_dispatch" and h in heights and
                    (e["block_id"], e.get("upstream_id")) == canonical[h]):
                votes[h] = min(votes.get(h, e["mono_ns"]), e["mono_ns"])
    require(set(votes) == set(heights), "missing first canonical standalone vote")
    cadence = [votes[h] - votes[h - 1] for h in list(heights)[1:]]
    final = [sorted(stages[node, h, "verified"]["mono_ns"] for node in range(4))[2] for h in heights]
    results = dict(trial=directory.name, heights=len(heights),
                   first_vote_spacing_p50_ms=ms(statistics.median(cadence)), first_vote_spacing_p95_ms=ms(p95(cadence)),
                   admitted_to_executed_p50_ms=ms(statistics.median(work)), admitted_to_executed_p95_ms=ms(p95(work)),
                   verified_spacing_p50_ms=ms(statistics.median(b-a for a,b in zip(final, final[1:]))),
                   first_height_offer_to_vote_ms=ms(votes[heights[0]]-arrivals[heights[0]]),
                   last_height_offer_to_vote_ms=ms(votes[heights[-1]]-arrivals[heights[-1]]))
    if arm == "C":
        proposals, counts = c_timers(directory, n, prelude, bytes.fromhex(run["input"]["manifest_sha256"]))
        require(set(proposals) == set(heights), "missing signed proposal")
        proposal_to_vote = [votes[h] - proposals[h] for h in heights]
        vote_to_next = [proposals[h] - votes[h - 1] for h in list(heights)[1:]]
        results.update(counts, proposal_to_vote_p50_ms=ms(statistics.median(proposal_to_vote)),
                       vote_to_next_proposal_p50_ms=ms(statistics.median(vote_to_next)))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trials", nargs="+", type=Path)
    args = parser.parse_args()
    rows = [summarize(p) for p in sorted(args.trials, key=lambda p: p.name)]
    columns = dict.fromkeys(k for r in rows for k in r)
    writer = csv.DictWriter(sys.stdout, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    main()
