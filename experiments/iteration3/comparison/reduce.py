"""Reduce matched four-validator B/C event archives, including incomplete trials."""
import argparse
import csv
import gzip
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "iteration2/pipeline"))
from analyze import analyze, distribution
from matrix import calibration
from udp_bytes import count as udp_count

STAGES = ("ordered", "executed", "verified")
ARMS = ("B", "C")
COLORS = {"B": "#095e8b", "C": "#ba521d"}


def read(path):
    return json.loads(path.read_bytes())


def write_csv(path, rows):
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def stage_events(path):
    events = defaultdict(dict)
    votes = defaultdict(list)
    verified_ids = defaultdict(dict)
    with gzip.open(path / "events.jsonl.gz", "rt") as stream:
        for line in stream:
            item = json.loads(line)
            node, event = item["node"], item["event"]
            if event["kind"] == "vote_dispatch":
                votes[event["height"]].append((event["mono_ns"], node, event["block_id"], event.get("upstream_id")))
            if event["kind"] == "verified":
                verified_ids[event["height"]][node] = (event["block_id"], event.get("upstream_id"))
            if event["kind"] in STAGES:
                key = (event["kind"], event["height"])
                events[key].setdefault(node, event["mono_ns"])
    return events, votes, verified_ids


def provisional_dispatch(path, row, votes, verified_ids, output):
    arrivals = {r['height']:r['scheduled_ns'] for r in read(path/'arrivals.json')}
    delays = []
    for h in range(row['prelude'] + 1, row['planned_heights'] + 1):
        ids = verified_ids[h]
        if len(set(ids.values())) > 1:
            raise ValueError(f'Disagreeing canonical execution IDs at {path}, height {h}')
        app_id = upstream = None
        if len(ids) >= 3:
            app_id, upstream = next(iter(ids.values()))
            if row['arm'] == 'C':
                marker = path/'certificates/node0/ledger/finalized'/f'{h}.json'
                if marker.exists():
                    final = read(marker)
                    if final['height'] != h or final['block_id'] != upstream:
                        raise ValueError(f'Durable marker disagrees with verified upstream ID at {path}, height {h}')
                elif row['status'] == 'complete':
                    raise ValueError(f'Missing durable canonical marker at {path}, height {h}')
                else:
                    app_id = upstream = None
        candidates = [v for v in votes[h] if app_id is not None and (v[2],v[3]) == (app_id,upstream)]
        record = dict(panel=row['panel'], trial=row['trial'], seed=row['seed'], rate=row['rate'], arm=row['arm'],
                      height=h, app_id=app_id, upstream_id=upstream, confirmed_nodes=len(ids),
                      scheduled_ns=arrivals.get(h), matching_dispatches=len(candidates))
        if candidates and h in arrivals:
            time, node, _, _ = min(candidates)
            latency = (time - arrivals[h]) / 1e6
            if latency < 0:
                raise ValueError(f'Canonical vote preceded scheduled request at {path}, height {h}')
            record.update(first_node=node,first_vote_ns=time,latency_ms=latency)
            delays.append(latency)
        output.append(record)
    row['first_vote_covered_heights'] = len(delays)
    if delays:
        row.update({f'first_vote_{q}_ms': v for q,v in distribution(delays).items()})


def summarize_trial(root, panel, plan, dispatches):
    path = root / plan["key"]
    row = dict(panel=panel, case="node3_outage" if plan["restart"] else panel if panel == "calibration" else "intact",
               seed=plan["seed"], arm=plan["arm"], rate=plan["rate"], trial=plan["key"], planned_heights=plan["heights"])
    if not (path / "run.json").exists():
        return dict(row, status="missing", error="run.json unavailable")
    run = read(path / "run.json")
    if 'input' not in run:
        if run.get('status') == 'complete':
            raise ValueError(f'Missing trial configuration in {path}')
        return dict(row, status=run.get('status','incomplete'), error=run.get('error','no archived trial configuration'))
    if ((run["input"]["seed"], run["input"]["heights"], run["offered_blocks_s"], run["restart"])
            != (plan["seed"], plan["heights"], plan["rate"], plan["restart"])):
        raise ValueError(f"Plan mismatch in {path}")
    row.update(status=run["status"], error=run.get("error"), size=run["input"]["batch_size"],
               manifest=run["input"]["manifest_sha256"], oracle=run["input"]["oracle_sha256"], library=run["library_sha256"],
               prelude=run["prelude"], binary=run["binary_sha256"], status_detail="complete cohort" if run["status"] == "complete" else "censored cohort")
    row.update({f"prelude_{k}": v for k, v in run.get("prelude_observed", {}).items()})
    if not (path / "events.jsonl.gz").exists():
        if run["status"] == "complete":
            raise ValueError(f"Missing events in complete trial {path}")
        return row
    events, votes, verified_ids = stage_events(path)
    if (path/'arrivals.json').exists():
        provisional_dispatch(path, row, votes, verified_ids, dispatches)
    thirds = {key: sorted(nodes.values())[2] for key, nodes in events.items() if len(nodes) >= 3}
    warm, n = row["prelude"], plan["heights"]
    row["offered_blocks"] = n - warm
    verified = {h: t for (kind, h), t in thirds.items() if kind == "verified" and 1 <= h <= n}
    row["quorum_verified_cohort"] = sum(h > warm for h in verified)
    row["all_four_verified_cohort"] = sum(len(events["verified", h]) == 4 for h in range(warm + 1, n + 1))
    start, end = run.get("start_ns"), run.get("horizon_ns")
    # After the full finite cohort drains, no further cohort completions are possible.
    if start is not None and end is not None and (run["status"] == "complete" or run["end_ns"] >= end):
        steady = start + (end - start) // 4
        row["window_s"] = (end - start) / 1e9
        for stage in STAGES:
            count = sum(kind == stage and 1 <= h <= n and steady <= t < end for (kind, h), t in thirds.items())
            row[f"tail_{stage}_blocks"] = count
            row[f"tail_{stage}_blocks_s"] = count * 1e9 / (end - steady)
        row["tail_verified_prelude_blocks"] = sum(h <= warm and steady <= t < end for h,t in verified.items())
        row["tail_verified_measured_blocks"] = row["tail_verified_blocks"] - row["tail_verified_prelude_blocks"]
        row["tail_verified_commands_s"] = row["tail_verified_blocks_s"] * row["size"]
        row["tail_verified_fills_s"] = row["tail_verified_blocks_s"] * row["size"] / 2
        row["tail_service_fraction"] = row["tail_verified_blocks_s"] / row["rate"]
        row["tail_rate_pass"] = row["tail_service_fraction"] >= .95
    if run["fault"]:
        stop = run["fault"][0]["mono_ns"]
        row["quorum_height_at_stop"] = max((h for h, t in verified.items() if t <= stop), default=0)
        if len(run["fault"]) >= 2:
            restart = run["fault"][1]["mono_ns"]
            row["quorum_heights_during_outage"] = sum(stop <= t < restart for t in verified.values())
            row["quorum_height_at_restart"] = max((h for h, t in verified.items() if t <= restart), default=0)
    if run["status"] != "complete":
        return row
    results = analyze(path)
    if abs(results["verified_fills_s"] - row["tail_verified_fills_s"]) > 1e-7:
        raise ValueError(f"Tail throughput disagrees with per-trial analyzer in {path}")
    q1, q4 = results["first_quarter_pending"], results["last_quarter_pending"]
    row.update(release_within_1s=results["fraction_released_within_1s"], release_pass=results["fraction_released_within_1s"] >= .99,
               release_p99_ms=results["release_all_4_p99_ms"], pending_q1=q1["mean"], pending_q4=q4["mean"],
               pending_growth=q4["mean"] - q1["mean"], pending_bound=max(3, .02*(n-warm)), pending_q1_peak=q1["peak"], pending_q4_peak=q4["peak"],
               admitted_unexecuted_peak=results["max_admitted_unexecuted"], ordered_unexecuted_peak=max(b["peak"] for b in results["node_ordered_unexecuted"]),
               votes=results["votes"], votes_before_execution=results["votes_before_current_execution"], drain_ms=results["drain_ms"])
    if row["votes"]:
        row["vote_overlap_fraction"] = row["votes_before_execution"] / row["votes"]
    row["backlog_pass"] = row["pending_growth"] <= row["pending_bound"]
    if not plan["restart"]:
        row["finite_window_pass"] = results["sustainable_over_trial"]
        if row["finite_window_pass"] != all(row[k] for k in ("release_pass", "tail_rate_pass", "backlog_pass")):
            raise ValueError(f"Finite window qualification disagrees in {path}")
    for kind, values in results["scheduled_to_quorum_ms"].items():
        row.update({f"{kind}_{q}_ms": v for q, v in values.items()})
    controller = {(a["kind"], a["height"]): a["observed_ns"] for a in read(path / "quorum.json")}
    arrivals = {a["height"]: a["scheduled_ns"] for a in read(path / "arrivals.json")}
    for stage in STAGES:
        observed = distribution((controller[stage, h] - arrivals[h]) / 1e6 for h in range(warm + 1, n + 1))
        row.update({f"{stage}_observed_{q}_ms": v for q, v in observed.items()})
    if results["recovery"]:
        row.update(results["recovery"])
    if panel == "calibration":
        row["calibration_blocks_s"] = calibration(path)
    return row


PAIR_METRICS = ("tail_verified_fills_s", "ordered_p95_ms", "executed_p95_ms", "verified_p50_ms", "verified_p95_ms", "verified_p99_ms",
                "verified_observed_p95_ms", "drain_ms", "vote_overlap_fraction", "node3_catch_up_ms", "relaunch_to_ready_ms")


def compare(trials):
    grouped = defaultdict(dict)
    for row in trials:
        arms = grouped[row["panel"], row["case"], row["seed"], row["rate"]]
        if row["arm"] in arms:
            raise ValueError(f"Duplicate arm {row['trial']}")
        arms[row["arm"]] = row
    pairs = []
    for (panel, case, seed, rate), arms in sorted(grouped.items()):
        if set(arms) != set(ARMS):
            raise ValueError(f"Unpaired trial plan for {seed}, {rate}")
        b, c = (arms[k] for k in ARMS)
        if all("manifest" in r for r in (b, c)) and any(b[key] != c[key] for key in ("manifest", "oracle", "size", "library", "prelude", "planned_heights")):
            raise ValueError(f"Unmatched paired inputs or native runtime at {seed}, {rate}")
        row = dict(panel=panel, case=case, seed=seed, rate=rate, B_status=b["status"], C_status=c["status"])
        for k in PAIR_METRICS:
            bv, cv = b.get(k), c.get(k)
            row[f"B_{k}"] = bv
            row[f"C_{k}"] = cv
            if bv is None or cv is None:
                result = "unavailable"
            elif bv == 0:
                result = "both zero" if cv == 0 else "B zero"
            else:
                result = cv / bv
            row[f"C_over_B_{k}"] = result
        pairs.append(row)
    return pairs


def diagnostic(path):
    r = read(path / "diagnostic.json")
    row = dict(arm=r["arm"], case=r["case"], status=r["status"], error=r.get("error"), seed=r["input"]["seed"])
    if r["case"] == "bandwidth":
        if r["status"] == "complete":
            values = udp_count(path)
            matrix = values.pop("udp_payload_bytes")
            begin, end = values.pop("unix_window_ns")
            row.update(values, window_s=(end - begin) / 1e9)
            row.update({f"udp_node{i}_to_{j}_bytes": n for i, peers in enumerate(matrix) for j, n in enumerate(peers)})
    elif r["case"] == "leader":
        phases = {p["name"]: p["mono_ns"] for p in r["phases"]}
        row["victim"] = r.get("election", {}).get("node")
        for k, lo, hi in (("kill_to_quorum_h8_ms", "elected_proposer_killed", "quorum_verified_h8"),
                          ("down_ms", "elected_proposer_killed", "proposer_relaunched"),
                          ("relaunch_to_all_h18_ms", "proposer_relaunched", "all_verified_last_height")):
            if lo in phases and hi in phases:
                row[k] = (phases[hi] - phases[lo]) / 1e6
    return row


def fmt(value):
    if value is None:
        return '—'
    if isinstance(value, bool):
        return 'pass' if value else 'fail'
    if isinstance(value, int):
        return f'{value:,}'
    if isinstance(value, float):
        return f'{value:,.0f}' if abs(value) >= 1000 else f'{value:.3g}'
    return str(value)


def table(headers, rows):
    return ['| ' + ' | '.join(headers) + ' |', '| ' + ' | '.join('---' for _ in headers) + ' |',
            *['| ' + ' | '.join(fmt(cell) for cell in row) + ' |' for row in rows]]


def report(trials, pairs, diags):
    calibration_rows = [r for r in trials if r['panel'] == 'calibration']
    intact = [r for r in trials if r['case'] == 'intact']
    outage = [r for r in trials if r['case'] == 'node3_outage']
    text = ['# Four-validator implementation comparison', '',
            'B runs the asynchronous HotStuff-family validator over QUIC. C runs the MonadBFT validator over signed UDP. Each arm has four local validators, the same native matching implementation and matched workloads. The comparison includes the complete protocol, transport, persistence and host implementation in each arm.', '',
            '## Calibration', '',
            'Each arm received 64 blocks/s. Service over H16–H40 determines the three offers. Pending values are time-weighted means of scheduled but unverified blocks in the first and last offer quarters.', '']
    text += table(['Arm', 'H16–H40 blocks/s', 'Q1 pending', 'Q4 pending', 'Drain after last offer (ms)'],
                  ([r['arm'], *(r.get(k) for k in ('calibration_blocks_s', 'pending_q1', 'pending_q4', 'drain_ms'))] for r in calibration_rows))
    text += ['', '## Intact load panel', '',
             'Each cell gives a median across the primary workload seeds or the single independent seed. The throughput window covers the final three quarters of the offer period and counts nonempty heights, including outstanding prelude work. Zero means no three-validator verification landed in that window. Latency includes queueing from scheduled body release to the third distinct validator and can extend into the drain.', '']
    cells = defaultdict(list)
    for r in intact:
        cells[r['panel'], r['rate'], r['arm']].append(r)
    def mid(group, key):
        values = [r[key] for r in group if r.get(key) is not None]
        return statistics.median(values) if values else None
    text += table(['Panel', 'Blocks/s offered', 'Arm', 'Complete / planned', 'Finite passes / planned', 'Verified fills/s', 'Ordered p95 (ms)', 'Executed p95 (ms)', 'Verified p95 (ms)', 'Pending Δ', 'Votes before execution / all'],
                  ([panel, rate, arm, f"{sum(r['status']=='complete' for r in rows)}/{len(rows)}", f"{sum(r.get('finite_window_pass') is True for r in rows)}/{len(rows)}",
                    *(mid(rows, k) for k in ('tail_verified_fills_s', 'ordered_p95_ms', 'executed_p95_ms', 'verified_p95_ms', 'pending_growth')),
                    f"{sum(r.get('votes_before_execution',0) for r in rows)}/{sum(r.get('votes',0) for r in rows)}"] for (panel, rate, arm), rows in sorted(cells.items())))
    text.append('')
    for arm in ARMS:
        offers = sorted({r['rate'] for r in intact if r['arm'] == arm})
        consistent = []
        for rate in offers:
            rows = [r for r in intact if r['arm'] == arm and r['rate'] == rate]
            if len(rows) == 4 and all(r.get('finite_window_pass') is True for r in rows):
                consistent.append(rate)
        if consistent:
            text.append(f"Arm {arm} passed on all three primary seeds and the independent seed at {', '.join(str(v) for v in consistent)} blocks/s.")
        else:
            text.append(f"Arm {arm} had no tested offer that passed on all three primary seeds and the independent seed.")
    text += ['', 'A finite pass requires at least 99% of offered bodies delivered to all four nodes within one second of schedule, final-three-quarter verified service at least 95% of offered rate, and Q4 minus Q1 mean pending no greater than max(3 blocks, 2% of cohort). Each trial tests a bounded window on one host.', '',
             '## Matched seeds', '', 'Ratios divide C by B within the same seed and offer. A ratio above one denotes higher C throughput or longer C latency, depending on the column. The raw arm values are retained when a zero denominator makes a quotient undefined.', '']
    index = {(r['panel'],r['seed'],r['rate'],r['arm']):r for r in intact}
    def pass_pair(p):
        return ' / '.join(fmt(index[p['panel'], p['seed'], p['rate'], arm].get('finite_window_pass')) for arm in ARMS)
    text += table(['Panel', 'Seed', 'Blocks/s', 'B fills/s', 'C fills/s', 'C/B fills/s', 'C/B verified p95', 'B / C finite test', 'B / C status'],
                  ([p['panel'], p['seed'], p['rate'], *(p[k] for k in ('B_tail_verified_fills_s','C_tail_verified_fills_s','C_over_B_tail_verified_fills_s','C_over_B_verified_p95_ms')), pass_pair(p), f"{p['B_status']} / {p['C_status']}"] for p in pairs if p['case'] == 'intact'))
    text += ['', 'Finite-window throughput counts the prelude heights that verify during the tail. The trial CSV reports measured and prelude contributions separately. Bursts of work carried into the tail can raise measured throughput above the offer even when the backlog criterion fails.', '']
    text += ['', '## Descriptive pre-finality signal', '',
             'For each measured height we took the first local vote dispatch for the eventual canonical block across the four nodes. B uses the finalized application ID. C also requires the upstream block ID in the durable height marker. A single local dispatch provides an early timing signal. Quorum ordering and verified fills are measured separately. This post hoc measure conditions on the branch that eventually finalized.', '']
    text += table(['Panel','Offered blocks/s','Arm','Covered / offered heights','First vote p50 (ms)','First vote p95 (ms)','Third ordered p95 (ms)','Third verified p95 (ms)'],
                  ([panel, rate, arm, f"{sum(r.get('first_vote_covered_heights',0) for r in rows)}/{sum(r.get('offered_blocks',0) for r in rows)}",
                    *(mid(rows, k) for k in ('first_vote_p50_ms','first_vote_p95_ms','ordered_p95_ms','verified_p95_ms'))] for (panel, rate, arm), rows in sorted(cells.items())))
    complete_primary_rates = sorted(rate for panel,rate,arm in cells if panel == 'primary' and arm == 'B'
                                    and ('primary',rate,'C') in cells
                                    and all(mid(cells['primary',rate,a], 'verified_p95_ms') is not None for a in ARMS))
    for rate in complete_primary_rates[::max(1,len(complete_primary_rates)-1)]:
        b, c = (cells['primary',rate,a] for a in ARMS)
        text += ['', f"At {rate:g} blocks/s, the primary median p95 for first canonical dispatch was {fmt(mid(b,'first_vote_p95_ms'))} ms in B and {fmt(mid(c,'first_vote_p95_ms'))} ms in C. "
                 f"The corresponding p95s for third-replica ordering were {fmt(mid(b,'ordered_p95_ms'))} and {fmt(mid(c,'ordered_p95_ms'))} ms. "
                 f"Third-replica verification reached {fmt(mid(b,'verified_p95_ms'))} and {fmt(mid(c,'verified_p95_ms'))} ms."]
    text += ['', '## Replication by offered load', '',
             'Each primary value is the median of the three within-seed C/B ratios with their full range. The independent ratio uses a fresh fourth seed. Undefined ratios retain the reason in the seed table.', '']
    def ratio_range(group, metric):
        vals = [p[f'C_over_B_{metric}'] for p in group]
        numerical = [v for v in vals if isinstance(v, (float, int))]
        if not numerical:
            return ' / '.join(dict.fromkeys(vals)) or '—'
        return f'{fmt(statistics.median(numerical))} [{fmt(min(numerical))}, {fmt(max(numerical))}], n={len(numerical)}'
    reproduction = []
    for rate in sorted({r['rate'] for r in intact}):
        at_load = [p for p in pairs if p['case'] == 'intact' and p['rate'] == rate]
        for metric, name in [('tail_verified_fills_s','Verified fills/s'), ('verified_p95_ms','Verified p95 latency')]:
            original = [p for p in at_load if p['panel']=='primary']
            repeated = [p for p in at_load if p['panel']=='repeat']
            reproduction.append([rate, name, ratio_range(original,metric), *(p[f'C_over_B_{metric}'] for p in repeated)])
    text += table(['Offered blocks/s', 'Measure', 'Primary C/B median [min, max]', 'Independent C/B'], reproduction)
    text += ['', '## Fixed-node outage', '', 'Node 3 was stopped approximately one third into the offer window irrespective of its elected role. Catch-up ends when its post-restart readiness and verification evidence cover the quorum height at relaunch. The verified-height count during outage uses local third-replica timestamps.', '']
    text += table(['Panel', 'Seed', 'Arm', 'Status', 'Down (s)', 'Quorum heights verified while down', 'Quorum H at restart', 'Relaunch to ready (ms)', 'Relaunch to catch-up (ms)', 'Tail verified fills/s'],
                  ([r['panel'],r['seed'],r['arm'],r['status'], *(r.get(k) for k in ('outage_s','quorum_heights_during_outage','quorum_height_at_restart','relaunch_to_ready_ms','node3_catch_up_ms','tail_verified_fills_s'))] for r in outage))
    if diags:
        text += ['', '## Elected proposer interruption', '',
                 'With H1 withheld, the controller killed the elected proposer waiting for the body. It released H1–15, awaited three verified H8 events, relaunched the proposer, released H16–18 and waited for four verified H18 events.', '']
        text += table(['Arm', 'Status', 'Victim', 'Kill to H8 quorum (ms)', 'Down (ms)', 'Relaunch to all H18 (ms)'],
                      ([r.get(k) for k in ('arm','status','victim','kill_to_quorum_h8_ms','down_ms','relaunch_to_all_h18_ms')] for r in diags if r['case'] == 'leader'))
        text += ['', '## Dedicated intact wire diagnostic', '',
                 'Peer UDP payload totals cover the interval from workload release until all four validators verified H18. They include consensus traffic for empty finality carriers and QUIC overhead where applicable. Self-addressed sends are counted separately. The measurement excludes IP/UDP headers. Tracing and the short separate workload affect the rates.', '']
        text += table(['Arm', 'Status', 'Window (s)', 'Remote peer bytes', 'Self bytes', 'Remote bytes/nonempty block', 'Remote bytes/s'],
                      ([r.get(k) for k in ('arm','status','window_s','remote_peer_bytes','self_addressed_bytes','remote_peer_bytes_per_nonempty_block','remote_peer_bytes_per_s')] for r in diags if r['case'] == 'bandwidth'))
    text += ['', 'Vote overlap counts all measured-height dispatch events, including multiple rounds, when that validator’s execution frontier was below the proposed height. The first-dispatch data use the distinct canonical-filtered definition above. The timing files and public witness archives support separate reproduction of event reduction and of protocol proof validation.', '']
    failures = [r for r in trials if r['status'] != 'complete']
    if failures:
        text += ['', '## Incomplete trials', '', *table(['Trial', 'Status', 'Error', 'Cohort observed at quorum', 'Planned cohort'],
                ([r['trial'],r['status'],r.get('error'),r.get('quorum_verified_cohort'),r.get('offered_blocks')] for r in failures))]
    text += ['', 'The trial CSV retains scheduled-to-third-local and scheduled-to-third-controller-observed p50/p95/p99 for each stage, each stage’s tail completion rate, exact release and backlog gates, worker backlog, dispatch counts, and drain duration. Paired ratios use the measured rates without a continuity correction. The diagnostics CSV preserves per-peer traffic.', '']
    return '\n'.join(text)


def plot(trials, output):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.ticker import MaxNLocator, PercentFormatter

    primary = [r for r in trials if r['case'] == 'intact' and r['panel'] == 'primary']
    repeat = [r for r in trials if r['case'] == 'intact' and r['panel'] == 'repeat']
    rates = sorted({r['rate'] for r in primary+repeat})
    if not rates:
        return
    fig, axes = plt.subplots(2, 2, figsize=(11, 7.6), constrained_layout=True)
    panels = [('tail_verified_fills_s', 'Verified throughput', 'Verified fills/s'),
              ('verified_p95_ms', 'Verification latency', 'Scheduled to third verifier, p95 (ms)'),
              ('pending_growth', 'Backlog change', 'Q4 minus Q1 mean pending blocks'),
              ('vote_overlap_fraction', 'Voting before current execution', 'Share of dispatched votes')]
    for ax, (metric, title, ylabel) in zip(axes.flat, panels):
        for arm, offset in (('B', -.10), ('C', .10)):
            centers, vals = [], []
            for i, rate in enumerate(rates):
                results = sorted((r for r in primary if r['arm']==arm and r['rate']==rate and r.get(metric) is not None), key=lambda r:r['seed'])
                if results:
                    centers.append(i+offset)
                    vals.append(statistics.median(r[metric] for r in results))
                ax.scatter([i+offset+(j-(len(results)-1)/2)*.035 for j in range(len(results))], [r[metric] for r in results],
                           color=COLORS[arm], alpha=.72, s=22, zorder=3)
                for r in repeat:
                    if r['arm']==arm and r['rate']==rate and r.get(metric) is not None:
                        ax.scatter(i+offset, r[metric], marker='D', facecolors='none', edgecolors=COLORS[arm], s=76, lw=1.4, zorder=4)
            ax.plot(centers, vals, color=COLORS[arm], lw=1.7)
        ax.set(title=title, ylabel=ylabel, xlabel='Offered nonempty blocks/s', xticks=range(len(rates)), xticklabels=[str(r) for r in rates], xlim=(-.38,len(rates)-.62))
        ax.grid(axis='y', alpha=.24)
        ax.spines[['top','right']].set_visible(False)
        if metric=='tail_verified_fills_s':
            size = next((r['size'] for r in primary+repeat if 'size' in r), 32)
            ax.plot(range(len(rates)),[rate*size/2 for rate in rates], ls=':', lw=1.2, color='0.35')
            ax.set_ylim(bottom=0)
        elif metric=='pending_growth':
            bounds=[next((r['pending_bound'] for r in primary+repeat if r['rate']==rate and 'pending_bound' in r), None) for rate in rates]
            ax.plot(range(len(rates)),bounds,ls=':',lw=1.2,color='0.35')
        elif metric=='vote_overlap_fraction':
            high = max([r[metric] for r in primary+repeat if r.get(metric) is not None] or [0.0])
            limit = min(1.01,max(.01,high*1.2))
            ax.set_ylim(-.04*limit,limit)
            ax.yaxis.set_major_formatter(PercentFormatter(xmax=1,decimals=1))
            ax.yaxis.set_major_locator(MaxNLocator(5))
        else:
            ax.set_ylim(bottom=0)
    fig.suptitle('Four-validator intact load trials', fontsize=16, fontweight='bold')
    handles=[Line2D([],[],color=COLORS[a],lw=2,label=a) for a in ARMS]+[Line2D([],[],marker='o',ls='none',color='0.35',label='Primary seeds'),
             Line2D([],[],marker='D',mfc='none',ls='none',color='0.35',label='Independent seed'),Line2D([],[],ls=':',color='0.35',label='Offer / backlog bound')]
    fig.legend(handles=handles,loc='outside lower center',ncol=5,frameon=False)
    fig.savefig(output/'intact-load.png', dpi=180)
    plt.close(fig)


def plot_pairs(pairs, output):
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    data = [p for p in pairs if p['case'] == 'intact']
    if not data:
        return
    rates = sorted({p['rate'] for p in data})
    seeds = sorted({p['seed'] for p in data})
    offsets = {s: (j-(len(seeds)-1)/2)*.055 for j,s in enumerate(seeds)}
    fig, axes = plt.subplots(1, 2, figsize=(10.8, 4.2), constrained_layout=True)
    for ax, metric, title in zip(axes, ('tail_verified_fills_s', 'verified_p95_ms'), ('Verified fills per second', 'Scheduled-to-verified p95')):
        missing = 0
        for p in data:
            value = p[f'C_over_B_{metric}']
            x = rates.index(p['rate']) + offsets[p['seed']]
            repeat = p['panel'] == 'repeat'
            if isinstance(value, (float, int)):
                ax.plot(x, value, marker='D' if repeat else 'o', markerfacecolor='none' if repeat else '#34556a',
                        markeredgecolor='#34556a', markersize=7 if repeat else 5)
            else:
                missing += 1
                ax.plot(x, .025, transform=ax.get_xaxis_transform(), marker='x', color='0.4', clip_on=False)
        ax.axhline(1,ls=':',color='0.35')
        ax.set(xlabel='Offered nonempty blocks/s', ylabel='Within-seed C / B', title=title,
               xticks=range(len(rates)), xticklabels=[str(r) for r in rates], xlim=(-.32,len(rates)-.68))
        ax.set_ylim(bottom=0)
        ax.grid(axis='y',alpha=.24)
        ax.spines[['top','right']].set_visible(False)
        if missing:
            ax.text(.02,.97,f'{missing} undefined or unavailable',transform=ax.transAxes,va='top',fontsize=8)
    handles=[Line2D([],[],marker='o',color='#34556a',ls='none',label='Primary seed'),
             Line2D([],[],marker='D',mfc='none',color='#34556a',ls='none',label='Independent seed'),
             Line2D([],[],marker='x',color='0.4',ls='none',label='Undefined / unavailable')]
    if all(isinstance(p[f'C_over_B_{metric}'],(int,float)) for p in data for metric in ('tail_verified_fills_s','verified_p95_ms')):
        handles.pop()
    fig.legend(handles=handles,loc='outside lower center',ncol=len(handles),frameon=False)
    fig.suptitle('Matched effects within individual workload seeds',fontweight='bold')
    fig.savefig(output/'paired-effects.png',dpi=180)
    plt.close(fig)


def crosscheck(trials, independently_reduced):
    indexed = {r['trial']: r for r in trials if r['panel'] == 'repeat'}
    independent = read(independently_reduced)['rows']
    if len(indexed) != len(independent) or {r['key'] for r in independent} != set(indexed):
        raise ValueError('Independent trial keys differ')
    rows = []
    for audit in independent:
        actual = indexed[audit['key']]
        fields = {'status': (actual['status'], audit['status'])}
        if audit['status'] == 'complete':
            mapping = {'arm':'arm', 'seed':'seed', 'rate':'rate', 'manifest':'manifest_sha256',
                       'tail_verified_blocks_s':'steady_verified_blocks_s', 'tail_verified_commands_s':'verified_commands_s', 'tail_verified_fills_s':'verified_fills_s',
                       'release_within_1s':'release_within_one_second', 'pending_q1':'first_pending',
                       'pending_q4':'last_pending', 'admitted_unexecuted_peak':'peak_admitted_pending',
                       'votes_before_execution':'early_votes', 'votes':'votes', 'drain_ms':'drain_ms', 'window_s':'measured_seconds'}
            fields.update({k:(actual[k],audit[v]) for k,v in mapping.items()})
            if actual['case'] != 'node3_outage':
                fields['finite_window_pass'] = actual['finite_window_pass'], audit['passed']
            for stage, dist in audit['stages'].items():
                name = 'verified_observed' if stage == 'observed_verified' else stage
                for q, value in dist.items():
                    field = f'{name}_{q}_ms'
                    fields[field] = actual[field], value
            if audit['recovery']:
                mapping = {'relaunch_to_ready_ms':'ready_ms', 'node3_catch_up_ms':'catchup_ms', 'quorum_height_at_restart':'target',
                           'quorum_heights_during_outage':'quorum_progress', 'height_known_before_stop':'already_known'}
                fields.update({k:(actual[k],audit['recovery'][v]) for k,v in mapping.items()})
        for field, (a,b) in fields.items():
            same = math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-9) if isinstance(a,float) and isinstance(b,(int,float)) else a==b
            if not same:
                raise ValueError(f"{audit['key']} {field} differs between reductions: {a} versus {b}")
        rows.append(dict(trial=audit['key'],status=audit['status'],fields_compared=len(fields)))
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--calibration', type=Path, required=True)
    ap.add_argument('--primary', type=Path, required=True)
    ap.add_argument('--repeat', type=Path, required=True)
    ap.add_argument('--diagnostic', type=Path, action='append', default=[], help='One leader or bandwidth diagnostic directory. Repeat per case and arm.')
    ap.add_argument('--independent-metrics',type=Path,help='Independent repeat reducer JSON to cross-check.')
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--no-figure', action='store_true')
    a = ap.parse_args()
    trials, dispatches = [], []
    for panel in ('calibration','primary','repeat'):
        root = getattr(a,panel)
        plan = read(root/'plan.json')
        if plan['panel'] != panel:
            raise ValueError(f'Wrong plan in {root}')
        trials.extend(summarize_trial(root,panel,t,dispatches) for t in plan['trials'])
    pairs = compare(trials)
    diags = [diagnostic(path) for path in a.diagnostic]
    a.output.mkdir(parents=True,exist_ok=True)
    write_csv(a.output/'trials.csv', trials)
    write_csv(a.output/'first-dispatch.csv',dispatches)
    write_csv(a.output/'pairs.csv', pairs)
    if diags:
        write_csv(a.output/'diagnostics.csv', diags)
    summary = report(trials, pairs, diags)
    if a.independent_metrics:
        checks = crosscheck(trials, a.independent_metrics)
        write_csv(a.output/'reduction-check.csv', checks)
        summary += f"\nThe independent reduction matched {sum(r['fields_compared'] for r in checks)} fields across {len(checks)} repeat trial records.\n"
    if not a.no_figure:
        summary += '\n![Intact load trials, throughput, latency, backlog and dispatched votes](intact-load.png)\n\n![Within-seed C/B ratios at each offer](paired-effects.png)\n'
    summary += '''
## Reproduction

From the repository root, supply the extracted trial directories, the four extracted diagnostic directories under `$DIAGNOSTICS`, and the JSON produced by the independent signed-evidence reduction. The figure renderer requires Matplotlib 3.7 or newer.

```sh
python3 -B experiments/iteration3/comparison/reduce.py \\
  --calibration "$CALIBRATION" --primary "$PRIMARY" --repeat "$REPEAT" \\
  --diagnostic "$DIAGNOSTICS/leader-B" --diagnostic "$DIAGNOSTICS/leader-C" \\
  --diagnostic "$DIAGNOSTICS/bandwidth-B" --diagnostic "$DIAGNOSTICS/bandwidth-C" \\
  --independent-metrics "$REPEAT_METRICS" --output "$OUTPUT"
```
'''
    (a.output/'summary.md').write_text(summary)
    if not a.no_figure:
        plot(trials, a.output)
        plot_pairs(pairs, a.output)


if __name__ == '__main__':
    main()
