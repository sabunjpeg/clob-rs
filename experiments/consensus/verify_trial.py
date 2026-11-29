"""Offline certificate, application and observation audit for a completed four-node trial."""
import argparse
import gzip
from hashlib import sha256
from itertools import groupby
import json
import math
from pathlib import Path
import sqlite3
import struct
import subprocess
import tempfile

from verify_delayed import check_events, checked, expected_chain, DELAY


def qc(row, chain, certs):
    height, view, block, parent, signature, mask = row
    checked(0 <= height < len(chain) and block.hex() == chain[height]["block_id"], f"certified ID at {height}")
    previous = bytes.fromhex(chain[height-1]["block_id"]) if height else bytes(32)
    checked(parent == previous, f"certified parent at {height}")
    if height == 0:
        checked(view == 0 and signature == bytes(96) and mask == b"", "unexpected genesis certificate")
    else:
        checked(view > 0 and len(mask) == 1 and len(signature) == 96, f"invalid quorum encoding at {height}")
        # The pinned client signs little-endian view and height, then the two IDs.
        certs.add(mask + struct.pack("<QQ", view, height) + parent + block + signature)


def history(path, chain, confirmed_through, certificates):
    # A completed SQLite backup can retain the WAL-format header; open the
    # immutable on-disk backup without depending on a separate -wal file.
    with tempfile.TemporaryDirectory() as scratch:
        archive = Path(scratch)/"history.sqlite"
        archive.write_bytes(gzip.decompress(path.read_bytes()))
        database = sqlite3.connect(archive.as_uri()+"?immutable=1", uri=True)
        try:
            heights = database.execute("SELECT commit_height FROM safety").fetchall()
            checked(len(heights) == 1, "ambiguous durable commit cursor")
            committed, = heights[0]
            fields = "height,view,block_id,block_prev,signature,signers"
            rows = list(database.execute(f"SELECT {fields} FROM history ORDER BY height"))
            witnesses = list(database.execute(f"SELECT committed,{fields} FROM commit_witness ORDER BY committed,height"))
        finally:
            database.close()
    checked(rows and confirmed_through + DELAY <= committed < len(rows) <= len(chain), "invalid durable extent")
    prior_view = -1
    for index, row in enumerate(rows):
        checked(row[0] == index and row[1] > prior_view, f"nonsequential certified history at {index}")
        qc(row, chain, certificates)
        prior_view = row[1]
    # A recertification can replace a history row's original view. The durable
    # witness records preserve the *actual* two certificates behind that commit.
    witness_heights = []
    for height, group in groupby(witnesses, key=lambda row: row[0]):
        pair = [row[1:] for row in group]
        checked(0 < height <= committed and len(pair) == 2, f"invalid witness group at {height}")
        parent, child = pair
        checked(parent[0] == height and child[0] == height + 1 and child[1] == parent[1] + 1,
                f"missing consecutive-view parent/child at {height}")
        for row in pair:
            qc(row, chain, certificates)
        witness_heights.append(height)
    checked(witness_heights and witness_heights[-1] == committed, "missing witness for durable cursor")
    return dict(commit_height=committed, qc_tip=len(rows)-1,
                direct_commit_witnesses=len(witness_heights), non_genesis_history_qcs=len(rows)-1)


def check_dispatch(log, chain, mode, delivery_floor=None, launches=1):
    admitted = executed = ordered = maximum = lagging = votes = 0
    last_clock = -1
    epochs = 1
    for event in log:
        kind, height, at = event["kind"], event["height"], event["mono_ns"]
        checked(type(at) is int and at >= last_clock, "local monotonic telemetry is out of order")
        last_clock = at
        if kind not in ("admitted", "executed", "ordered", "verified", "vote_dispatch"):
            continue
        checked(0 < height < len(chain) and event["block_id"] == chain[height]["block_id"], "candidate ID")
        if delivery_floor and height in delivery_floor:
            checked(at >= delivery_floor[height], f"validator processed unreleased height {height}")
        if kind == "admitted":
            # Recovery reconstructs native state from height 1, and emits ready
            # only *after* checking the durable chain. No other operation can
            # enqueue an already admitted height in the same process lifetime.
            if height == 1 and admitted:
                admitted = executed = ordered = 0
                epochs += 1
            checked(height == admitted + 1, "nonconsecutive admission")
            admitted = height
            pending = admitted - executed
            checked(1 <= pending <= DELAY and event["outstanding"] == pending, "wrong admitted backlog")
            maximum = max(maximum, pending)
        elif kind == "executed":
            checked(height == executed + 1 and height <= admitted, "nonconsecutive or unadmitted execution")
            executed = height
        elif kind == "ordered":
            checked(height == ordered + 1 and height <= admitted, "unadmitted or out-of-order durable block")
            ordered = height
        elif kind == "verified":
            checked(height <= executed and height + DELAY <= ordered, "result lacks this process's execution/order")
        elif kind == "vote_dispatch":
            votes += 1
            checked(height <= admitted and event["executed_height"] == executed, "vote frontier differs from execution")
            checked(height <= executed + DELAY, "vote exceeded delay bound")
            if height > executed:
                checked(mode == "overlap", "gated vote preceded current execution")
                lagging += 1
    checked(epochs == launches, "reconstructed histories differ from actual launches")
    checked(votes > 0 and maximum > 0, "missing vote dispatch or admission telemetry")
    return dict(vote_dispatches=votes, before_current_execution=lagging, max_outstanding=maximum,
                reconstructed_process_histories=epochs)


def delivery_floors(arrivals, node):
    # Each reported per-node delivery timestamp is taken *after* its rename.
    # That rename can unblock the local validator before its own stamp. The
    # preceding node's stamp (or distribution start) is a valid lower bound.
    return {r["height"]: (r["delivered_ns"][node-1] if node else r["started_ns"]) for r in arrivals}


def timing(report, arrivals, observed, local, chain):
    n, prelude = report["input"]["heights"], report["prelude"]
    checked([r["height"] for r in arrivals] == list(range(1, n+1)), "missing or duplicate releases")
    rows = arrivals[prelude:]
    start, horizon = report["start_ns"], report["horizon_ns"]
    period = 1e9 / report["offered_blocks_s"]
    checked(horizon == start + round(len(rows) * period), "offer horizon differs")
    schedule = [start + round(i * period) for i in range(len(rows))]
    checked([r["scheduled_ns"] for r in rows] == schedule, "independent release schedule differs")
    for row in rows:
        delivery = row["delivered_ns"]
        checked(len(delivery) == 4 and delivery == sorted(delivery), "missing validator delivery")
        checked(row["scheduled_ns"] <= row["started_ns"] <= delivery[0], "early release")

    metrics = {}
    for kind in ("ordered", "executed", "verified"):
        lats = []
        completed = 0
        for row in rows:
            height = row["height"]
            t = observed[(kind, height)]
            checked(t >= row["started_ns"], f"{kind} observed before offered block {height}")
            lats.append(t - row["scheduled_ns"])
            completed += t <= horizon
        lats.sort()
        metrics[kind] = dict(on_time_heights=completed, scheduled_p50_ms=lats[math.ceil(len(lats)*.5)-1]/1e6,
                             scheduled_p95_ms=lats[math.ceil(len(lats)*.95)-1]/1e6,
                             scheduled_p99_ms=lats[math.ceil(len(lats)*.99)-1]/1e6)
    # Compute the local quorum clock separately. Reading an event is a later
    # observation, and the third observed event need not be the third local one.
    local_q = {key: sorted(times.values())[2] for key, times in local.items() if len(times) >= 3}
    local_lats = {}
    for kind in ("ordered", "executed", "verified"):
        measured = sorted((local_q[(kind, r["height"])] - r["scheduled_ns"])/1e6 for r in rows)
        checked(measured[0] >= 0, f"early local {kind} quorum")
        local_lats[kind] = {f"p{q}": measured[math.ceil(len(measured)*q/100)-1] for q in (50, 95, 99)}
    quarter = (horizon-start)//4
    def mean_pending(a, b):
        overlaps = [max(0, min(b, local_q[("verified", r["height"])]) - max(a, r["scheduled_ns"]))
                    for r in arrivals]
        return sum(overlaps)/(b-a)
    first, last = mean_pending(start, start+quarter), mean_pending(horizon-quarter, horizon)
    steady_count = sum(start+quarter <= local_q["verified", h] < horizon for h in range(1, n+1))
    block_rate = steady_count*1e9/(horizon - (start+quarter))
    punctual = sum(r["delivered_ns"][-1] - r["scheduled_ns"] <= 1e9 for r in rows)/len(rows)
    metrics["local_quorum_ms"] = local_lats
    metrics["local_quorum_service"] = dict(steady_heights=steady_count, blocks_per_second=block_rate,
        first_quarter_mean_backlog=first, last_quarter_mean_backlog=last, arrival_punctual_fraction=punctual,
        finite_window_pass=not report["restart"] and punctual >= .99 and block_rate >= .95*report["offered_blocks_s"]
                                  and last-first <= max(3, len(rows)*.02))
    metrics["on_time_verified_fills"] = sum(chain[h]["fills"] for h in range(prelude+1,n+1)
                                           if observed[("verified", h)] <= horizon)
    metrics["scheduled_offer_heights"] = len(rows)
    metrics["horizon_seconds"] = (horizon-start)/1e9
    metrics["confirmed_tail_after_horizon_ms"] = max(0, max(observed[("verified", h)]
        for h in range(prelude+1,n+1)) - horizon)/1e6
    return metrics


def verify_qcs(trial, chain, targets, verifier):
    public = (trial / "certificates/public_keys").read_bytes()
    keys = sorted(bytes.fromhex(s.removeprefix("0x")) for s in public.decode("ascii").splitlines())
    checked(len(keys) == len(set(keys)) == 4 and all(len(k) == 48 for k in keys), "invalid four-member roster")
    certs = set()
    nodes = [history(trial / f"certificates/node{i}.sqlite.gz", chain, target, certs)
             for i, target in enumerate(targets)]
    payload = b"".join(keys + sorted(certs))
    result = subprocess.run([verifier], input=payload, check=True, stdout=subprocess.PIPE)
    checked(int(result.stdout) == len(certs), "BLS count mismatch")

    return nodes, len(certs), sha256(public).hexdigest()


def qualify(trial, inputs, verifier):
    report = json.loads((trial / "qualification.json").read_bytes())
    checked(report["status"] == "passed", "qualification did not pass")
    manifest = (inputs / "manifest.json").read_bytes()
    checked(sha256(manifest).hexdigest() == report["manifest_sha256"], "qualification manifest mismatch")
    n = len(json.loads(manifest)["payload_sha256"])
    checked(n == 18, "unexpected qualification workload")
    chain = expected_chain(inputs, n+12, body_directory="bodies")
    nodes, count, roster_hash = verify_qcs(trial, chain, [n]*4, verifier)
    phases = {entry["name"]: entry["mono_ns"] for entry in report["phases"]}
    stopped, restarted = phases["validator_3_killed"], phases["validator_3_restarted"]
    arrivals = report["arrivals"]
    checked([r["height"] for r in arrivals] == list(range(1, n+1)), "unexpected qualification release history")
    down_target, survivors, recovered = 8, phases["three_verified_8_while_down"], phases["four_verified_8_after_recovery"]
    checked(phases["four_verified_2"] <= stopped <= survivors < restarted <= recovered <=
            phases["four_verified_18"], "invalid qualification phase order")
    for row in arrivals:
        h, start, delivered = row["height"], row["started_ns"], row["delivered_ns"]
        checked(len(delivered) == 4 and [start, *delivered] == sorted([start, *delivered]), "missing delivery")
        if h < down_target:
            checked(delivered[-1] <= stopped, "pre-outage release after stop")
        elif h <= 16:
            checked(stopped <= start <= delivered[-1] < restarted, "outage body released outside outage")
        else:
            checked(recovered <= start, "recovery tail released before checkpoint")
    release = {r["height"]: r["started_ns"] for r in arrivals}
    missing = bad_digest = lagging_votes = 0
    for i, node in enumerate(nodes):
        with gzip.open(trial / f"node{i}.jsonl.gz", "rt") as raw:
            events = [json.loads(line) for line in raw]
        node["application_events"] = check_events(events, chain, n)
        node["execution_and_votes"] = check_dispatch(events, chain, report["mode"], delivery_floors(arrivals, i),
                                                    sum(launch["node"] == i for launch in report["launches"]))
        lagging_votes += node["execution_and_votes"]["before_current_execution"]
        for e in events:
            t, k, h = e["mono_ns"], e["kind"], e["height"]
            if k == "body_stalled" and h == 1 and t < release[1]:
                missing += e["missing"] is True
                bad_digest += e["missing"] is False
            if k in ("admitted", "vote_dispatch", "ordered", "executed", "verified") and h in release:
                checked(t >= release[h], f"unreleased qualification height {h}")
            if k == "ordered":
                checked(h <= node["commit_height"], "ordering beyond durable commit")
        original = min(e["mono_ns"] for e in events if e["kind"] == "verified" and e["height"] == 2)
        target = min(e["mono_ns"] for e in events if e["kind"] == "verified" and e["height"] == down_target)
        checked(original <= stopped, "node lacked pre-outage result")
        if i < 3:
            checked(release[down_target] <= target <= survivors, "survivor lacked new confirmation before restart")
        else:
            checked(restarted <= target <= recovered, "returning validator lacked new confirmation after restart")
            checked(not any(stopped < e["mono_ns"] < restarted for e in events), "offline validator emitted telemetry")
    checked(missing and bad_digest and (report["mode"] == "gated" or lagging_votes > 0), "qualification coverage")
    return dict(mode=report["mode"], public_roster_sha256=roster_hash, reconstructed_application_heights=n, post_stop_newly_released_verified_height=down_target,
                distinct_aggregate_signatures_verified=count, missing_body_events=missing, wrong_body_events=bad_digest,
                nodes=nodes)


def partial_qualification(trial, inputs, verifier):
    """Report how far the original failed gate got without changing its status."""
    report = json.loads((trial / "qualification.json").read_bytes())
    checked(report["status"] == "failed", "partial audit requires an originally failed qualification")
    raw = (inputs / "manifest.json").read_bytes()
    checked(sha256(raw).hexdigest() == report["manifest_sha256"], "failed qualification manifest mismatch")
    chain = expected_chain(inputs, len(json.loads(raw)["payload_sha256"])+12, body_directory="bodies")
    logs = []
    for i in range(4):
        with gzip.open(trial / f"node{i}.jsonl.gz", "rt") as f:
            logs.append([json.loads(line) for line in f])
    achieved = [max(e["height"] for e in log if e["kind"] == "verified") for log in logs]
    nodes, count, roster_hash = verify_qcs(trial, chain, achieved, verifier)
    for i, (log, node, height) in enumerate(zip(logs, nodes, achieved)):
        node["application_events"] = check_events(log, chain, height)
        node["execution_and_votes"] = check_dispatch(log, chain, report["mode"], delivery_floors(report["arrivals"], i),
                                                    sum(launch["node"] == i for launch in report["launches"]))
    return dict(original_status="failed", original_error=report["error"], reached_phases=report["phases"],
                mode=report["mode"], observed_verified_tip_by_node=achieved, nodes=nodes,
                public_roster_sha256=roster_hash, distinct_aggregate_signatures_verified=count)


def recovery(report, logs, local, n):
    if not report["restart"]:
        checked(not report["fault"], "unexpected interruption in ordinary trial")
        return None
    stopped, restarted = report["fault"]
    checked(stopped["node"] == restarted["node"] == 3 and stopped["kind"] == "stopped"
            and restarted["kind"] == "restarted", "wrong interruption schedule")
    stop, start = stopped["mono_ns"], restarted["mono_ns"]
    checked(stop < start and not any(stop < e["mono_ns"] < start for e in logs[3]),
            "unexpected activity on interrupted node")
    third = {h: sorted(local["verified", h].values())[2] for h in range(1, n+1)}
    target = max((h for h,t in third.items() if t <= start), default=0)
    at_stop = max((h for h,t in third.items() if t <= stop), default=0)
    known = target == 0 or any(e["kind"] == "verified" and e["height"] == target and e["mono_ns"] < stop
                               for e in logs[3])
    restored = [e for e in logs[3] if e["mono_ns"] >= start]
    ready = min(e["mono_ns"] for e in restored if e["kind"] == "ready")
    checkpoint = min(e["mono_ns"] for e in restored if e["kind"] == "verified" and e["height"] >= target)
    return dict(target_at_restart=target, prior_target_known=known, local_ready_ms=(ready-start)/1e6,
                catchup_ms=(max(ready, checkpoint)-start)/1e6, quorum_progress_while_down=target-at_stop)


def verify(trial, inputs, verifier):
    report = json.loads((trial / "run.json").read_bytes())
    checked(report["status"] == "complete", "trial is not completed")
    manifest = (inputs / "manifest.json").read_bytes()
    checked(sha256(manifest).hexdigest() == report["input"]["manifest_sha256"], "manifest differs")
    n = report["input"]["heights"]
    checked(n == len(json.loads(manifest)["payload_sha256"]), "manifest length differs")
    chain = expected_chain(inputs, n + 12, body_directory="bodies")

    nodes, count, roster_hash = verify_qcs(trial, chain, [n]*4, verifier)
    checked(roster_hash == report["public_keys_sha256"], "public roster differs")
    logs = [[] for _ in nodes]
    local_first = {}
    observed_quorum = {}
    last_observed = -1
    with gzip.open(trial / "events.jsonl.gz", "rt") as events:
        for line in events:
            sample = json.loads(line)
            i, event, observed = sample["node"], sample["event"], sample["observed_ns"]
            checked(type(observed) is int and observed >= last_observed, "observer monotonic clock reordered")
            last_observed = observed
            checked(type(i) is int and 0 <= i < len(nodes), "non-roster observation")
            logs[i].append(event)
            kind = event["kind"]
            if kind not in ("ordered", "executed", "verified"):
                continue
            h = event["height"]
            checked(type(h) is int and 0 <= h < len(chain), "event height outside manifest")
            checked(event["mono_ns"] <= observed, "local event occurs after observation")
            if kind in ("ordered", "verified"):
                witness_height = h + DELAY if kind == "verified" else h
                checked(witness_height <= nodes[i]["commit_height"], "reported order exceeds durable evidence")
            arrivals = local_first.setdefault((kind, h), {})
            arrivals.setdefault(i, event["mono_ns"])
            if len(arrivals) == 3:
                observed_quorum.setdefault((kind, h), observed)
    arrivals = json.loads((trial / "arrivals.json").read_bytes())
    for i, (log, node) in enumerate(zip(logs, nodes)):
        node["application_events"] = check_events(log, chain, n)
        node["execution_and_votes"] = check_dispatch(log, chain, report["mode"], delivery_floors(arrivals, i),
                                                    sum(launch["node"] == i for launch in report["launches"]))
    raw_quorum = json.loads((trial / "quorum.json").read_bytes())
    emitted = {(r["kind"], r["height"]): r["observed_ns"] for r in raw_quorum}
    checked(len(emitted) == len(raw_quorum) and emitted == observed_quorum, "quorum timestamps differ")
    return dict(mode=report["mode"], input_sha256=sha256(manifest).hexdigest(),
                public_roster_sha256=roster_hash, declared_data_heights=n,
                distinct_aggregate_signatures_verified=count,
                confirmed_commands=sum(h["commands"] for h in chain[1:n+1]),
                confirmed_fills=sum(h["fills"] for h in chain[1:n+1]), nodes=nodes,
                recovery=recovery(report, logs, local_first, n),
                observation_metrics=timing(report, arrivals, observed_quorum, local_first, chain))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path)
    parser.add_argument("inputs", type=Path, help="prepared manifest.json and bodies/<height>.json")
    parser.add_argument("bls_verifier", type=Path, help="path to the built clob-vote-check binary")
    parser.add_argument("--partial", action="store_true", help="audit the partial evidence of a failed qualification")
    args = parser.parse_args()
    audit = qualify if (args.trial / "qualification.json").is_file() else verify
    if args.partial:
        audit = partial_qualification
    print(json.dumps(audit(args.trial, args.inputs, args.bls_verifier.resolve()), indent=2))


if __name__ == "__main__":
    main()
