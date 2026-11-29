"""Reduce the 30 paired propagation and vote-pacing trials from issue 95."""
import argparse
import csv
import gzip
import hashlib
import json
import math
from pathlib import Path
import runpy
import statistics
import sys
from collections import defaultdict

ROOT = Path(__file__).resolve().parents[3]
PRIOR = ROOT / "experiments/iteration3/comparison"
sys.path.insert(0, str(PRIOR))
# Reuse the historical, independently checked local clocks and finite-window test.
bc = runpy.run_path(str(PRIOR / "reduce.py"))

CONDITIONS = ("B-stock", "C-stock", "C100-d50", "C100-d100", "C200-d50",
              "C300-d50", "C300-d100", "C400-d50")
CAPACITY = ("C100-d50", "C200-d50", "C300-d50", "C400-d50")
PANELS = {
    "primary": ((911, 929), CONDITIONS, 4.92, 68),
    "repeat": ((1451,), CONDITIONS, 4.92, 68),
    "capacity": ((1499,), CAPACITY, 24.0, 48),
    "profile": ((911,), ("C100-d50", "C300-d50"), 4.92, 68),
}
STOCK_HASHES = {
    "B-stock": "61a24dd69ec5734892312d263b10c670f9d85533257bd8987a2a627bd272c0f2",
    "C-stock": "13a435a09f4f6c9de4d94510447fb01c7bb62e55377460d7551c6cb3ca4516ba",
}
LIBRARY = "d2b914c4fa1eadccec859a27524b59e9882cb0ce26618959cf82924bd5065548"
CONTRASTS = [
    *((name, "B-stock", "system") for name in CONDITIONS if name != "B-stock"),
    ("C300-d50", "C-stock", "binary at stock parameters"),
    *((name, "C300-d50", "vote pace at delta 50") for name in CAPACITY if name != "C300-d50"),
    ("C100-d100", "C300-d100", "vote pace at delta 100"),
    ("C100-d100", "C300-d50", "equal 500 ms base timeout"),
    ("C100-d100", "C100-d50", "delta at pace 100"),
    ("C300-d100", "C300-d50", "delta at pace 300"),
]
METRICS = ("verified_p50_ms", "verified_p95_ms", "verified_p99_ms", "verified_observed_p95_ms",
           "ordered_p95_ms", "executed_p95_ms", "tail_verified_blocks_s", "tail_verified_fills_s",
           "drain_ms", "child_cpu_s")


def check(value, message):
    if not value:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def verify_audit(directory, trial, row, run):
    """Bind an independent signature verifier's root/roster and check its clocks."""
    arm, key = trial["arm"], trial["key"]
    proof_path = directory / row["panel"] / f"{key}.json"
    proof = read(proof_path)
    if arm == "B":
        roster, manifest = proof["public_roster_sha256"], proof["input_sha256"]
        heights, final_key = proof["declared_data_heights"], "commit_height"
        measurements = proof["observation_metrics"]
        check(proof["distinct_aggregate_signatures_verified"] > 0, f"No B signatures in {key}")
    else:
        roster, manifest = proof["roster_sha256"], proof["manifest_sha256"]
        heights, final_key = proof["required"], "final_height"
        measurements = proof["measurement"]["metrics"]
        check(proof["measurement"]["status"] == "complete", f"Incomplete C proof for {key}")
        check(proof["signatures"]["qc"] > 0 and proof["signatures"]["vote"] > 0, f"No C signed votes or QCs in {key}")
    check(roster == run["public_keys_sha256"] and manifest == row["manifest"], f"Audit binding in {key}")
    check(heights == trial["heights"] and len(proof["nodes"]) == 4 and
          min(n[final_key] for n in proof["nodes"]) >= heights + 3, f"Final prefix in {key}")
    compared = {}
    for stage in bc["STAGES"]:
        for q in ("p50", "p95", "p99"):
            compared[f"{stage}_{q}_ms"] = measurements["local_quorum_ms"][stage][q]
            compared[f"{stage}_observed_{q}_ms"] = measurements[stage][f"scheduled_{q}_ms"]
    service = measurements["local_quorum_service"]
    compared.update(tail_verified_blocks=service["steady_heights"], tail_verified_blocks_s=service["blocks_per_second"],
                    pending_q1=service["first_quarter_mean_backlog"], pending_q4=service["last_quarter_mean_backlog"],
                    release_within_1s=service["arrival_punctual_fraction"], finite_window_pass=service["finite_window_pass"])
    for field, expected in compared.items():
        check(math.isclose(row[field], expected, rel_tol=1e-12, abs_tol=1e-8), f"Independent {field} mismatch at {key}")
    return dict(audit_sha256=hashlib.sha256(proof_path.read_bytes()).hexdigest(), audit_fields_checked=len(compared))


def capacity_probe(path, trial, run):
    stamps = defaultdict(dict)
    with gzip.open(path / "events.jsonl.gz", "rt") as stream:
        for line in stream:
            obs = json.loads(line)
            event = obs["event"]
            if event["kind"] == "verified" and 12 <= event["height"] <= 40:
                stamps[event["height"]].setdefault(obs["node"], event["mono_ns"])
    arrivals = read(path / "arrivals.json")
    releases = [max(r["delivered_ns"]) for r in sorted(arrivals, key=lambda r: r["height"])]
    check(releases == sorted(releases) and len(releases) == trial["heights"], "Non-consecutive body availability")
    points = []
    for h in range(12, 41):
        check(len(stamps[h]) == 4, f"Insufficient verified evidence at {path.name}/{h}")
        clock = sorted(stamps[h].values())[2]
        available = sum(release <= clock for release in releases)
        points.append(dict(trial=trial["key"], condition=trial["condition"], seed=trial["seed"],
                           height=h, verified_third_ns=clock, available_to_all_four=available,
                           available_minus_verified=available-h))
    clock = [r["verified_third_ns"] for r in points]
    check(clock == sorted(clock) and clock[-1] > clock[0], f"Unexpected H12 to H40 clocks in {path.name}")
    elapsed = (clock[-1] - clock[0]) / 1e9
    rate = 28 / elapsed
    return dict(trial=trial["key"], condition=trial["condition"], seed=trial["seed"], pace_ms=trial["pace_ms"],
                offered_blocks_s=run["offered_blocks_s"], h12_third_ns=clock[0], h40_third_ns=clock[-1],
                verified_increments=28, elapsed_s=elapsed, plateau_blocks_s=rate,
                interval_ms=elapsed*1000/28, interval_minus_pace_ms=elapsed*1000/28-trial["pace_ms"],
                pace_reference_blocks_s=1000/trial["pace_ms"],
                queued_at_h12=points[0]["available_minus_verified"], queued_at_h40=points[-1]["available_minus_verified"],
                min_available_minus_verified=min(x["available_minus_verified"] for x in points)), points


def contrasts(rows):
    indexed = {(r["panel"],r["seed"],r["condition"]):r for r in rows}
    result = []
    for panel in ("primary","repeat"):
        for seed in PANELS[panel][0]:
            for candidate, reference, comparison in CONTRASTS:
                a, b = (indexed[panel,seed,c] for c in (candidate,reference))
                row = dict(panel=panel, seed=seed, comparison=comparison, candidate=candidate, reference=reference,
                           candidate_status=a["status"], reference_status=b["status"])
                if a["status"] == b["status"] == "complete":
                    check(all(a[k] == b[k] for k in ("manifest","oracle","library","rate","size","prelude","offered_blocks")),
                          f"Paired workload identity in {candidate}/{reference}/{seed}")
                    for field in METRICS:
                        av, bv = a[field], b[field]
                        row[f"{field}_difference"] = av - bv
                        row[f"{field}_ratio"] = av / bv if bv else "both zero" if av == 0 else "reference zero"
                    row["pending_growth_difference"] = a["pending_growth"] - b["pending_growth"]
                    row.update(candidate_pass=a["finite_window_pass"], reference_pass=b["finite_window_pass"])
                result.append(row)
    return result


def measurements(raw, audits):
    rows, dispatches, probes, probe_heights = [], [], [], []
    shadow = set()
    for panel, (seeds, conditions, rate, heights) in PANELS.items():
        directory = raw / panel
        plan = read(directory / "plan.json")
        keys = {(t["seed"],t["condition"],t["rate"],t["heights"]) for t in plan["trials"]}
        expected = {(s,c,rate,heights) for s in seeds for c in conditions}
        check(plan["panel"] == panel and keys == expected and len(keys) == len(plan["trials"]), f"Plan coverage at {panel}")
        for trial in plan["trials"]:
            condition = trial["condition"]
            row = bc["summarize_trial"](directory, panel, trial, dispatches)
            row.update(condition=condition, pace_ms=trial["pace_ms"], delta_ms=trial["delta_ms"],
                       base_round_timeout_ms=trial["pace_ms"] + 4*trial["delta_ms"] if trial["arm"] == "C" else None)
            path = directory / trial["key"]
            rows.append(row)
            if row["status"] != "complete":
                continue
            run = read(path / "run.json")
            check(run["condition"] == condition and run["implementation"] == trial["arm"]
                  and run["vote_pace_ms"] == trial["pace_ms"] and run["delta_ms"] == trial["delta_ms"]
                  and run["profiled"] == (panel == "profile") and run["mode"] == "overlap", f"Treatment readback at {path}")
            check(row["library"] == LIBRARY and run["affinity"] == [0,1,2,3] and row["size"] == 32
                  and row["prelude"] == 8, f"Runtime configuration at {path}")
            if condition in STOCK_HASHES:
                check(row["binary"] == STOCK_HASHES[condition], f"Stock binary at {path}")
            else:
                check(run["configured_vote_pace_ms_by_replica"] == [trial["pace_ms"]]*4, f"Validator pace readback at {path}")
                shadow.add(row["binary"])
            cpu = run["child_cpu_seconds_including_keygen"]
            row.update(child_user_cpu_s=cpu["user"],child_system_cpu_s=cpu["system"],child_cpu_s=sum(cpu.values()),
                       profiled=run["profiled"], roster_sha256=run["public_keys_sha256"], driver_sha=run["driver_sha"])
            if audits:
                row.update(verify_audit(audits, trial, row, run))
            if panel == "capacity":
                probe, points = capacity_probe(path, trial, run)
                probes.append(probe)
                probe_heights.extend(points)
    check(len(shadow) <= 1, "Mixed experimental binaries")
    rosters = [r["roster_sha256"] for r in rows if r["status"] == "complete"]
    check(len(rosters)==len(set(rosters)), "Reused validator roster")
    return rows, dispatches, probes, probe_heights



def compare_historical_stocks(rows):
    historical = ROOT / "results/iteration3/comparison/analysis/trials.csv"
    with historical.open(newline="") as f:
        old = {(int(r["seed"]),r["arm"]):r for r in csv.DictReader(f)
               if r["panel"] == "primary" and r["case"] == "intact" and float(r["rate"]) == 4.92}
    comparisons = []
    for new in rows:
        if new["panel"] != "primary" or new["condition"] not in STOCK_HASHES:
            continue
        prior = old[new["seed"],new["arm"]]
        comparison = dict(arm=new["arm"],seed=new["seed"],historical_trial=prior["trial"],new_trial=new["trial"],
                          historical_status=prior["status"],new_status=new["status"])
        if new["status"] == prior["status"] == "complete":
            check(all(prior[k] == new[k] for k in ("manifest","oracle","binary","library")), "Historical stock identity mismatch")
            for field in ("verified_p95_ms","tail_verified_blocks_s","pending_growth"):
                prior_value = float(prior[field])
                comparison[f"historical_{field}"] = prior_value
                comparison[f"fresh_{field}"] = new[field]
                comparison[f"change_{field}"] = new[field] - prior_value
            comparison["p95_ratio_fresh_over_historical"] = new["verified_p95_ms"] / float(prior["verified_p95_ms"])
            comparison["historical_pass"] = prior["finite_window_pass"] == "True"
            comparison["fresh_pass"] = new["finite_window_pass"]
        comparisons.append(comparison)
    return sorted(comparisons,key=lambda r:(r["seed"],r["arm"]))


def check_repeat_metrics(rows, path):
    """Check the repeat analyst's separate event-level reconstruction and signed archive identities."""
    audit_rows = read(path)["trials"]
    actual = {r["trial"]:r for r in rows if r["panel"]=="repeat"}
    check(len(audit_rows)==len(actual)==8 and {a["key"] for a in audit_rows}==set(actual), "Independent repeat keys")
    checks = []
    for audit in audit_rows:
        row = actual[audit["key"]]
        fields = {k:(row[k],audit[k]) for k in ("panel","arm","seed","rate","status","condition","delta_ms")}
        if row["status"] == audit["status"] == "complete":
            check(audit["signature_check"]>0, f"Missing independent signature check for {row['trial']}")
            keys = {"pace_ms":"vote_pace_ms","roster_sha256":"signed_roster_sha256","manifest":"manifest_sha256",
                    "driver_sha":"consensus_driver","tail_verified_commands_s":"verified_commands_s","tail_verified_fills_s":"verified_fills_s",
                    "tail_verified_blocks_s":"steady_verified_blocks_s","release_within_1s":"release_within_one_second",
                    "pending_q1":"first_pending","pending_q4":"last_pending","finite_window_pass":"passed","drain_ms":"drain_ms",
                    "admitted_unexecuted_peak":"peak_admitted_pending","votes_before_execution":"early_votes","votes":"votes","window_s":"measured_seconds"}
            fields.update({k:(row[k],audit[v]) for k,v in keys.items()})
            for stage, dist in audit["stages"].items():
                name = "verified_observed" if stage=="observed_verified" else stage
                fields.update({f"{name}_{q}_ms":(row[f"{name}_{q}_ms"],value) for q,value in dist.items()})
        for field,(a,b) in fields.items():
            same = math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-8) if isinstance(a,float) and isinstance(b,(int,float)) else a==b
            check(same,f"Independent repeat {row['trial']} {field} differs: {a} versus {b}")
        checks.append(dict(trial=row["trial"],condition=row["condition"],status=row["status"],checked_fields=len(fields)))
    return checks

def median(rows, field):
    values = [r[field] for r in rows if r.get(field) is not None]
    return statistics.median(values) if values else None


def format_value(value):
    if value is None:
        return "—"
    if isinstance(value, float):
        if abs(value) >= 1000:
            return f"{value:,.0f}"
        return f"{value:.3g}"
    return str(value)


def table(headers, data):
    return "\n".join(["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |",
                    *["| " + " | ".join(map(format_value,row)) + " |" for row in data]])


def report(rows, pairs, probes, historical):
    normal = [r for r in rows if r["panel"] in ("primary","repeat")]
    group = defaultdict(list)
    for r in normal:
        group[r["panel"],r["condition"]].append(r)
    parts = ["# Vote pacing at an offered 4.92 blocks/s",
             "Each 4.92 blocks/s trial used four validators on one cloud host, eight prelude blocks, 60 measured blocks, "
             "32 commands and 16 fills per nonempty block. The 4.92 blocks/s offer releases one block every 203.25 ms. "
             "B-stock and C-stock use their original release binaries. The C parameter controls share an experimental release binary. "
             "Each unprofiled condition at this offer has two primary seeds and one independent seed.",
             "## Verification latency and backlog",
             "The primary columns give the median of each trial-level measure across seeds 911 and 929. "
             "The independent columns give seed 1451. Verified p95 measures elapsed time from scheduled release "
             "to the third validator’s local verification of the fill commitment anchored three heights later. "
             "Tail service counts verified nonempty blocks in the last three quarters of the fixed offer window. "
             "The backlog is the time-weighted number of scheduled, unverified blocks. Δ is Q4 minus Q1."]
    body = []
    for condition in CONDITIONS:
        values = []
        for panel in ("primary","repeat"):
            subset = group[panel,condition]
            values.extend(median(subset,k) for k in ("verified_p95_ms","tail_verified_blocks_s","pending_growth"))
            values.append(f"{sum(r.get('finite_window_pass') is True for r in subset)}/{len(subset)}")
        body.append([condition,*values])
    parts.append(table(["Condition","Primary p95 (ms)","Tail blocks/s","Δ backlog","Pass","Independent p95 (ms)",
                        "Tail blocks/s","Δ backlog","Pass"],body))
    parts += ["A finite-window pass requires at least 99% timely release to all four replicas within one second, "
              "tail verification rate at least 95% of the offer, and backlog growth no greater than max(3 blocks, 2% of the cohort). "
              "The tail includes any prelude heights served within the window.",
              "## Same-seed changes",
              "Differences subtract the reference from the candidate. The ratio divides the candidate by the reference. "
              "C’s base round timeout is vote pace plus four times delta. The 100/100 and 300/50 pair holds that timeout at 500 ms "
              "while changing the vote pace and delta. The separate delta controls preserve the stated vote pace. "
              "The controls can also change acceptable block timestamps."]
    important = [
        ("C-stock","B-stock"),("C300-d50","C-stock"),("C100-d50","C300-d50"),("C200-d50","C300-d50"),
        ("C400-d50","C300-d50"),("C100-d100","C300-d50"),("C100-d100","C100-d50"),("C300-d100","C300-d50")]
    comparisons = []
    for cand, ref in important:
        entries = sorted((p for p in pairs if p["candidate"] == cand and p["reference"] == ref),key=lambda p:p["seed"])
        comparisons.append([f"{cand} / {ref}", *[p.get("verified_p95_ms_difference") for p in entries],
                            *[p.get("verified_p95_ms_ratio") for p in entries]])
    parts.append(table(["Candidate / reference","Δ p95 ms, 911","Δ p95 ms, 929","Δ p95 ms, 1451",
                        "p95 ratio, 911","p95 ratio, 929","p95 ratio, 1451"],comparisons))
    parts += ["## Separate 24 blocks/s service probes",
              "Seed 1499 supplied each C pace setting with delta fixed at 50 ms. Measured service is 28 height increments "
              "divided by elapsed time from third-replica verified H12 to third-replica verified H40. "
              "The minimum available backlog counts blocks delivered to all four validators minus the verified height, "
              "sampled at every local third-verification event from H12 through H40. It includes work waiting for delayed finality. "
              "Each setting has one capacity probe."]
    parts.append(table(["Condition","Pace (ms)","H12–H40 time (s)","Verified blocks/s","Mean interval (ms)",
                        "Interval minus pace (ms)","Min. available backlog","H12 backlog","H40 backlog"],
                       ([r[k] for k in ("condition","pace_ms","elapsed_s","plateau_blocks_s","interval_ms",
                        "interval_minus_pace_ms","min_available_minus_verified","queued_at_h12","queued_at_h40")] for r in sorted(probes,key=lambda r:r["pace_ms"]))))
    if len(probes) == 4:
        fit = statistics.linear_regression([p["pace_ms"] for p in probes], [p["interval_ms"] for p in probes])
        residual = max(abs(p["interval_ms"] - fit.intercept - fit.slope*p["pace_ms"]) for p in probes)
        parts.append(f"Across the four sampled settings, a descriptive linear fit gave {fit.slope*100:.2f} ms "
                     f"of additional mean verified interval for each additional 100 ms of configured pace. "
                     f"The intercept was {fit.intercept:.2f} ms and the largest absolute residual was {residual:.2f} ms. "
                     "The capacity panel has one workload seed and one run per setting.")
    parts += ["## Original stock workload reproduction",
              "Seeds 911 and 929 share the original study’s exact input manifest, oracle, stock validator executables and native library. Ratios divide fresh p95 latency by the historical p95 on that seed and arm.",
              table(["Arm","Seed","Earlier p95 (ms)","Fresh p95 (ms)","Fresh / earlier","Earlier pass","Fresh pass"],
                    ([r.get(k) for k in ("arm","seed","historical_verified_p95_ms","fresh_verified_p95_ms",
                     "p95_ratio_fresh_over_historical","historical_pass","fresh_pass")] for r in historical))]
    profiles = [r for r in rows if r["panel"] == "profile"]
    parts += ["## Profiled runs",
              "The two instrumented runs used seed 911. Whole-child CPU includes key generation, startup, active execution and shutdown. "
              "Wall-clock latency includes waiting. The separate profiler files decompose the measured boundaries.",
              table(["Profile condition","Status","Verified p95 (ms)","Tail blocks/s","Child user CPU (s)","Child system CPU (s)"],
                    ([r.get(k) for k in ("condition","status","verified_p95_ms","tail_verified_blocks_s","child_user_cpu_s","child_system_cpu_s")] for r in profiles))]
    stages = []
    for condition in ("B-stock","C-stock","C300-d50","C100-d50","C100-d100"):
        for panel in ("primary","repeat"):
            subset = group[panel,condition]
            stages.append([condition,panel,*(median(subset,k) for k in ("first_vote_p95_ms","executed_p95_ms","ordered_p95_ms","verified_p95_ms"))])
    parts += ["## Timing by stage",
              "Each column uses the trial’s own 95th-percentile height for that stage. "
              "The first local vote dispatch is filtered to the eventual canonical block. The other columns use the third local replica. "
              "Differences between these marginal quantiles need not describe a single height’s timeline. "
              "The independent timing reconstruction follows the same verified-p95 height through all stages.",
              table(["Condition","Panel","First canonical dispatch p95 (ms)","Third executed p95 (ms)",
                     "Third ordered p95 (ms)","Third verified p95 (ms)"],stages)]
    complete = [r for r in rows if r["status"] == "complete"]
    parts += ["## Coverage",
              f"{len(complete)} of {len(rows)} planned trials completed. The CSVs retain every planned trial and paired contrast. "
              f"{sum('audit_sha256' in r for r in complete)} completed trials were cross-checked against independent signed-proof reports, "
              f"covering {sum(r.get('audit_fields_checked',0) for r in complete)} local and controller timing, service and finite-window fields."]
    if len(complete) != len(rows):
        parts.append(table(["Panel","Trial","Status","Error"],([r.get(k) for k in ("panel","trial","status","error")]
                            for r in rows if r["status"] != "complete")))
    parts += ["The matched comparisons cover this host, workload and four-validator deployment. "
              "The direct timing records and signed-stage reconstruction are needed to distinguish where time accumulated.",
              "![Individual seed latency, backlog and plateau probe observations](pacing-results.png)",
              "[Same-seed contrasts](contrasts.csv) · [Trial-level data](trials.csv) · [H12–H40 per-height clocks](capacity-heights.csv)"]
    return "\n\n".join(parts) + "\n"


def plot(rows, probes, output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    normal = [r for r in rows if r["panel"] in ("primary","repeat") and r["status"]=="complete"]
    seeds = {911:("#22739a","o",-.16),929:("#357f71","s",0),1451:("#a65522","D",.16)}
    fig, axes = plt.subplots(1,3,figsize=(13.5,4.6),constrained_layout=True)
    for ax, key, label, factor in ((axes[0],"verified_p95_ms","Verified p95 latency (s)",.001),
                                   (axes[1],"pending_growth","Q4 minus Q1 pending blocks",1)):
        for row in normal:
            pos = CONDITIONS.index(row["condition"])
            color,marker,offset = seeds[row["seed"]]
            ax.scatter(row[key]*factor,pos+offset,color=color,marker=marker,s=34,
                       facecolors="none" if row["panel"]=="repeat" else color)
        ax.set(yticks=range(len(CONDITIONS)),yticklabels=CONDITIONS,xlabel=label,ylim=(len(CONDITIONS)-.55,-.55))
        ax.grid(axis="x",alpha=.20)
        ax.spines[["top","right"]].set_visible(False)
    axes[0].set_title("Scheduled release to verification")
    axes[0].set_xlim(left=0)
    axes[1].set_title("Backlog in the offer window")
    axes[1].axvline(3,color="0.3",ls=":",lw=1.2)
    ax=axes[2]
    ordered=sorted(probes,key=lambda r:r["pace_ms"])
    ax.plot([r["pace_ms"] for r in ordered],[r["interval_ms"] for r in ordered],marker="o",color="#24566a")
    ax.plot([100,400],[100,400],ls=":",color="0.35")
    ax.set(title="Service under a 24 blocks/s offer",xlabel="Configured C vote pace (ms)",
           ylabel="Mean verified interval, H12–H40 (ms)",xticks=[100,200,300,400],ylim=(0,None))
    ax.grid(alpha=.2)
    ax.spines[["top","right"]].set_visible(False)
    handles=[Line2D([],[],ls="none",marker=m,markeredgecolor=c,mfc="none" if seed==1451 else c,
                    label=f"{'Independent' if seed==1451 else 'Primary'} seed {seed}") for seed,(c,m,_) in seeds.items()]
    handles.append(Line2D([],[],color="0.35",ls=":",label="Backlog bound / one interval per pace"))
    fig.legend(handles=handles,loc="outside lower center",ncol=4,frameon=False)
    fig.suptitle("Vote pace, delayed fill verification and queue growth",fontsize=15,fontweight="bold")
    fig.savefig(output/"pacing-results.png",dpi=175)
    plt.close(fig)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--raw",type=Path,required=True,help="Contains primary, repeat, capacity and profile panels")
    ap.add_argument("--audits",type=Path,help="Independent per-panel, per-trial signed report root")
    ap.add_argument("--independent-metrics",type=Path,help="Separate eight-condition repeat reconstruction, including signed rosters")
    ap.add_argument("--out",type=Path,required=True)
    ap.add_argument("--no-figures",action="store_true")
    args=ap.parse_args()
    rows,dispatches,probes,points=measurements(args.raw,args.audits)
    pairs=contrasts(rows)
    historical=compare_historical_stocks(rows)
    args.out.mkdir(exist_ok=True,parents=True)
    for name,data in (("trials",rows),("contrasts",pairs),("capacity",probes),
                      ("capacity-heights",points),("provisional-dispatch",dispatches),("stock-replication",historical)):
        bc["write_csv"](args.out/(name+".csv"),data)
    summary=report(rows,pairs,probes,historical)
    if args.independent_metrics:
        checks=check_repeat_metrics(rows,args.independent_metrics)
        bc["write_csv"](args.out/"repeat-crosscheck.csv",checks)
        summary+=f"\nThe separate event-level reduction of the eight repeat trials matched {sum(r['checked_fields'] for r in checks)} timing and provenance fields.\n"
    summary += """
## Reproduction

With the raw archives restored under `$RAW`, run from the repository root.

```sh
python3 -B experiments/iteration4/attribution/reduce.py \\
  --raw "$RAW" --audits results/iteration4/attribution/audits \\
  --independent-metrics results/iteration4/attribution/independent/metrics.json \\
  --out "$OUTPUT"
```

Matplotlib 3.7 or later renders the figure. Adding `--no-figures` regenerates the same CSVs and Markdown using only the Python standard library.
"""
    (args.out/"summary.md").write_text(summary)
    if not args.no_figures:
        plot(rows,probes,args.out)


if __name__=="__main__":
    main()
