"""Reconstruct pacing with four real ledgers, outbound frames, WAL ordinals and local clocks."""
import argparse
from collections import defaultdict
import csv
import gzip
from hashlib import sha256
import json
import math
from pathlib import Path
import sqlite3
from statistics import median
import sys
from tempfile import TemporaryDirectory

from blake3 import blake3
import rlp

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "experiments/iteration3/c-audit"))
from wal import complete_jsonl, read_wal, require


def number(raw):
    return int.from_bytes(raw, "big")


def read(path):
    return json.loads(path.read_bytes())


def quantile(values, probability):
    items = sorted(values)
    return items[math.ceil(probability * len(items)) - 1]


def source_rounds(directory, end):
    sources = []
    for node in range(4):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "history.db"
            path.write_bytes(gzip.decompress((directory / f"node{node}.sqlite.gz").read_bytes()))
            connection = sqlite3.connect(path.as_uri() + "?immutable=1", uri=True)
            try:
                sources.append(dict(connection.execute(
                    "select height, view from history where height between 1 and ?", (end,))))
            finally:
                connection.close()
    require(all(x == sources[0] for x in sources) and len(sources[0]) == end, "B certified view coverage")
    return sources[0]


def monad_protocol(directory, manifest_digest, end, *, allow_short_tail=False, vote_triggers=None):
    """Read the earliest canonical proposal and earliest outbound witness of a QC for that proposal."""
    rst = (directory / "roster.json").read_bytes()
    canonical, rounds = {}, {}
    proposals, creates = defaultdict(list), defaultdict(list)
    votes, qc_witness, timeouts = defaultdict(dict), defaultdict(list), defaultdict(set)
    for node in range(4):
        base = directory / f"node{node}"
        binding = sha256(b"clob-rs/monad-wal/1\0" + node.to_bytes(8, "big")
                         + sha256(rst).digest() + bytes.fromhex(manifest_digest)).digest()
        wal = read_wal((base / "wal.bin").read_bytes(), binding, allow_short_tail=allow_short_tail)
        for h in range(1, end + 1):
            mark = read(base / "ledger/finalized" / f"{h}.json")
            block = mark["block_id"]
            require(mark["height"] == h and canonical.setdefault(h, block) == block
                    and rounds.setdefault(h, mark["block_round"]) == mark["block_round"], "C finality mismatch")
        events, partial = complete_jsonl(base / "protocol.jsonl")
        for event in events:
            kind, rd, t = event["kind"], event["round"], event["mono_ns"]
            if kind == "CreateProposal":
                creates[rd].append((node, t))
            if kind not in {"Vote", "AdvanceRound", "Proposal", "Timeout"}:
                continue
            packet = (base / "wire" / event["wire_sha256"]).read_bytes()
            require(sha256(packet).hexdigest() == event["wire_sha256"], "outbound packet checksum")
            payload = rlp.decode(packet)[2][0][1][2]
            cert = None
            if kind == "Proposal":
                header = payload[2][0]
                subject = blake3(rlp.encode(header)).hexdigest()
                h = number(header[4])
                if h in canonical and canonical[h] == subject:
                    proposals[h].append((t, node, rd))
                cert = header[2]
            elif kind == "AdvanceRound" and number(payload[0][0]) == 1:
                cert = payload[0][1]
            elif kind == "Vote":
                (block, wire_round, epoch), _ = payload
                require(number(wire_round) == rd and number(epoch) == 1, "vote round or epoch")
                key = (block.hex(), rd)
                if node not in votes[key]:
                    ordinal = event["wal_event"]
                    require(1 <= ordinal <= len(wal.events), "invalid signed vote input")
                    trigger = rlp.decode(wal.events[ordinal - 1][1])
                    is_timer = trigger == [b"\x01", [b"\x04", wire_round]]
                    if vote_triggers is not None:
                        if trigger[0] == b"\x01" and trigger[1][0] == b"\x04":
                            label = f"send_vote_round_offset_{number(trigger[1][1])-rd:+d}"
                        elif trigger[0] == b"\x01" and trigger[1][0] == b"\x01":
                            label = "incoming_consensus_message"
                        else:
                            label = f"other_event_family_{number(trigger[0])}"
                        vote_triggers[(*key, node)] = label
                    votes[key][node] = (t, is_timer)
            elif kind == "Timeout":
                timeouts[rd].add(node)
            if cert:
                (block, wire_round, epoch), ((size, mask), _) = cert
                if number(wire_round):
                    require(number(epoch) == 1 and number(size) == 4 and number(mask).bit_count() >= 3,
                            "insufficient parent QC")
                    qc_witness[block.hex(), number(wire_round)].append(t)
    return canonical, rounds, proposals, creates, votes, qc_witness, timeouts


def summarize(directory):
    run = read(directory / "run.json")
    require(run["status"] == "complete" and not run["restart"], "uninterrupted complete trial required")
    n, warm = run["input"]["heights"], run["prelude"]
    arm = run.get("implementation", "B")
    seed = run["input"]["seed"]
    arrivals = {v["height"]: v["scheduled_ns"] for v in read(directory / "arrivals.json")}
    local = defaultdict(dict)
    with gzip.open(directory / "events.jsonl.gz", "rt") as stream:
        for raw in stream:
            rec = json.loads(raw)
            e = rec["event"]
            k, h, t = e["kind"], e["height"], e["mono_ns"]
            if k in {"admitted", "executed", "ordered", "verified", "vote_dispatch"}:
                require(t <= rec["observed_ns"], "local event after observation")
                local[k, h].setdefault(rec["node"], t)
    def third(kind, h):
        clock = sorted(local[kind, h].values())
        require(len(clock) >= 3, f"{kind} {h} has fewer than three distinct nodes")
        return clock[2]
    certs = directory / "certificates"
    if arm == "B":
        rounds = source_rounds(certs, n)
    else:
        canonical, rounds, props, creates, votes, qcs, timeouts = monad_protocol(
            certs, run["input"]["manifest_sha256"], n + 1)
    rows = []
    for h in range(warm + 1, n + 1):
        rd = rounds[h]
        s, a, e, o, v = arrivals[h], *(third(k, h) for k in ("admitted", "executed", "ordered", "verified"))
        intervals = [a - s, e - a, o - e, v - o]
        require(sum(intervals) == v - s, "local verification decomposition")
        row = dict(trial=directory.name, arm=arm, seed=seed, height=h, certified_round=rd,
                   parent_round_gap=rd - rounds[h - 1], offered_blocks_s=run["offered_blocks_s"],
                   scheduled_ns=s, admitted_q3_ns=a, executed_q3_ns=e, ordered_q3_ns=o, verified_q3_ns=v,
                   admitted_interval_ns=a - third("admitted", h - 1),
                   vote_q3_ns=third("vote_dispatch", h), verified_latency_ns=v - s)
        if arm == "C":
            block = canonical[h]
            ps = [(t, node) for t, node, signed_round in props[h] if signed_round == rd]
            require(len(ps) == 1, "ambiguous canonical proposal")
            p, leader = ps[0]
            create = [t for node, t in creates[rd] if node == leader and t <= p]
            require(len(create) == 1, "canonical leader proposal creation")
            distinct = votes[block, rd]
            ordered_votes = sorted(t for t, _ in distinct.values())
            require(len(ordered_votes) >= 3, "fewer than three directly observed canonical voters")
            w = ordered_votes[2]
            q = min(qcs[block, rd])
            next_p = min(t for t, _, rnd in props[h + 1] if rnd == rounds[h + 1])
            require(p <= w <= q <= next_p, "signed temporal decomposition")
            row.update(leader=leader, create_ns=create[0], proposal_ns=p, signed_vote3_ns=w,
                       earliest_outbound_qc_ns=q, next_proposal_ns=next_p, unique_voters=len(distinct),
                       vote_timer_triggers=sum(used_timer for _, used_timer in distinct.values()),
                       timeout_senders=sum(len(timeouts[r]) for r in range(rounds[h - 1] + 1, rd + 1)))
        rows.append(row)
    p95 = sorted(rows, key=lambda r: r["verified_latency_ns"])[math.ceil(len(rows) * .95) - 1]
    r = dict(trial=directory.name, arm=arm, seed=seed, data_heights=len(rows),
             mean_offer_interval_ms=(rows[-1]["scheduled_ns"] - rows[0]["scheduled_ns"]) / (len(rows)-1) / 1e6,
             admission_spacing_ms=median(row["admitted_interval_ns"] for row in rows) / 1e6,
             skipped_certified_rounds=sum(row["parent_round_gap"] - 1 for row in rows),
             p95_height=p95["height"], verified_p95_ms=p95["verified_latency_ns"] / 1e6)
    for left, right, label in [
        ("scheduled_ns", "admitted_q3_ns", "scheduled_to_admitted"),
        ("admitted_q3_ns", "executed_q3_ns", "admitted_to_executed"),
        ("executed_q3_ns", "ordered_q3_ns", "executed_to_ordered"),
        ("ordered_q3_ns", "verified_q3_ns", "ordered_to_verified")]:
        r["at_p95_" + label + "_ms"] = (p95[right] - p95[left]) / 1e6
    if arm == "C":
        spans = [row["next_proposal_ns"] - row["proposal_ns"] for row in rows]
        waits = [row["signed_vote3_ns"] - row["proposal_ns"] for row in rows]
        r.update(median_proposal_spacing_ms=median(spans) / 1e6,
                 proposal_to_third_vote_ms=median(waits) / 1e6,
                 third_vote_to_qc_egress_ms=median(row["earliest_outbound_qc_ns"] - row["signed_vote3_ns"]
                                                   for row in rows) / 1e6,
                 qc_egress_to_next_proposal_ms=median(row["next_proposal_ns"] - row["earliest_outbound_qc_ns"]
                                                       for row in rows) / 1e6,
                 proposal_build_ms=median(row["proposal_ns"] - row["create_ns"] for row in rows) / 1e6,
                 pooled_proposal_to_vote_fraction=sum(waits) / sum(spans),
                 unique_votes=sum(row["unique_voters"] for row in rows),
                 vote_timer_triggers=sum(row["vote_timer_triggers"] for row in rows),
                 timeout_senders_rounds=sum(row["timeout_senders"] for row in rows))
    return rows, r


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("trial", type=Path, nargs="+")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    all_rows, summaries = [], []
    for trial in sorted(args.trial, key=lambda t: t.name):
        rows, summary = summarize(trial)
        all_rows.extend(rows)
        summaries.append(summary)
    require(len({r["trial"] for r in summaries}) == len(summaries), "duplicate trial names")
    keys = list(dict.fromkeys(k for row in all_rows for k in row))
    with (args.output / "heights.csv").open("w", newline="") as dest:
        out = csv.DictWriter(dest, fieldnames=keys, lineterminator="\n")
        out.writeheader()
        out.writerows(all_rows)
    (args.output / "summary.json").write_text(json.dumps(summaries, indent=2) + "\n")


if __name__ == "__main__":
    main()
