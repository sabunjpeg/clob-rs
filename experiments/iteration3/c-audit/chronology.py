"""Check the common qualification exercise using the signed-evidence audit's local records."""

import json

from wal import complete_jsonl, require


def verify_qualifier(certificates, manifest_digest, audited):
    trial = certificates.parent
    report_file = trial / "qualification.json"
    if not report_file.exists():
        return None
    report = json.loads(report_file.read_bytes())
    require(
        report["status"] == "passed" and report["manifest_sha256"] == manifest_digest,
        "qualification outcome or manifest mismatch",
    )
    arrivals = report["arrivals"]
    require([r["height"] for r in arrivals] == list(range(1, 19)), "unexpected qualification releases")
    names = [
        "missing_body_observed",
        "wrong_digest_observed",
        "four_verified_2",
        "validator_3_killed",
        "three_verified_8_while_down",
        "validator_3_restarted",
        "four_verified_8_after_recovery",
        "four_verified_18",
    ]
    require([r["name"] for r in report["phases"]] == names, "qualification phases")
    clock = [r["mono_ns"] for r in report["phases"]]
    require(clock == sorted(clock), "nonmonotonic qualification phases")
    missing, corrupt, _, stopped, survivors, restarted, recovered, finish = clock
    for r in arrivals:
        h, start, delivery = r["height"], r["started_ns"], r["delivered_ns"]
        require(
            len(delivery) == 4 and r["scheduled_ns"] <= start <= delivery[0] and delivery == sorted(delivery),
            "incomplete or early release",
        )
        if h < 8:
            require(corrupt <= start <= delivery[-1] <= stopped, "pre-outage release chronology")
        elif h <= 16:
            require(stopped <= start <= delivery[-1] < restarted, "outage release chronology")
        else:
            require(recovered <= start, "late input published before declared recovery")
    stalled = [False, False]
    for i, node in enumerate(audited):
        logs = complete_jsonl(certificates / f"node{i}/app/events.jsonl")[0]
        launches = [r["mono_ns"] for r in report["launches"] if r["node"] == i]
        ready = [e for e in logs if e["kind"] == "ready"]
        require(
            len(launches) == len(ready) == node["frontiers"]["process_starts"] == 1 + (i == 3)
            and all(t <= r["mono_ns"] for t, r in zip(launches, ready)),
            "launch/replay chronology",
        )
        if i == 3:
            require(
                stopped < launches[-1] <= restarted <= ready[-1]["mono_ns"], "returning validator startup"
            )
            require(
                not any(stopped < e["mono_ns"] < restarted for e in logs), "offline validator emitted events"
            )
        for e in logs:
            h, kind, t = e["height"], e["kind"], e["mono_ns"]
            if kind == "body_stalled" and h == 1:
                if e["missing"] and t <= missing:
                    stalled[0] = True
                if not e["missing"] and missing <= t <= corrupt:
                    stalled[1] = True
            if (
                kind in ("admitted", "branch_admitted", "vote_dispatch", "executed", "ordered", "verified")
                and 1 <= h <= 18
            ):
                r = arrivals[h - 1]
                lower = r["delivered_ns"][i - 1] if i else r["started_ns"]
                require(t >= lower, f"node {i} processed height {h} before its file release")
        first = {
            h: min(e["mono_ns"] for e in logs if e["kind"] == "verified" and e["height"] == h)
            for h in (2, 8, 18)
        }
        require(first[2] <= stopped and first[18] <= finish, "incorrect before/after confirmation")
        require(
            (
                arrivals[7]["started_ns"] <= first[8] <= survivors
                if i < 3
                else restarted <= first[8] <= recovered
            ),
            "new outage target did not confirm at required time",
        )
    require(all(stalled), "missing or incorrect first-body gate was not observed before release")
    return dict(
        missing_and_wrong_body_held=True,
        new_height_verified_by_three_during_outage=8,
        four_validators_verified_after_restart=18,
        surviving_processes=3,
    )


def verify_measurement(certificates, hashes, chain):
    from gzip import open as gzip_open
    from verify_trial import delivery_floors, timing
    from proofs import leader_index

    trial = certificates.parent
    report_file = trial / "run.json"
    diagnostic_file = trial / "diagnostic.json"
    diagnostic = diagnostic_file.exists()
    if not (diagnostic or report_file.exists()):
        return None
    report = json.loads((diagnostic_file if diagnostic else report_file).read_bytes())
    if diagnostic:
        require(report["arm"] == "C", "wrong diagnostic arm")
    else:
        require(
            report["implementation"] == "C"
            and report["mode"] == "overlap"
            and report["public_keys_sha256"] == hashes["roster_sha256"],
            "timing run identity",
        )
    require(report["input"]["manifest_sha256"] == hashes["manifest_sha256"], "controller manifest")
    if report["status"] != "complete":
        return {"status": report["status"], "metrics": "censored"}
    n = report["input"]["heights"]
    arrivals = report["arrivals"] if diagnostic else json.loads((trial / "arrivals.json").read_bytes())
    logs = [complete_jsonl(certificates / f"node{i}/app/events.jsonl")[0] for i in range(4)]
    observed, local, offsets = {}, {}, [0] * 4
    last = 0
    with gzip_open(trial / "events.jsonl.gz", "rt") as stream:
        for line in stream:
            sample = json.loads(line)
            i, e, t = sample["node"], sample["event"], sample["observed_ns"]
            require(
                0 <= i < 4 and e == logs[i][offsets[i]],
                "observer record differs from authenticated local history",
            )
            require(last <= t and e["mono_ns"] <= t, "nonmonotonic observation or local clock")
            last = t
            offsets[i] += 1
            k, h = e["kind"], e["height"]
            if k in ("ordered", "executed", "verified"):
                key = k, h
                local.setdefault(key, {}).setdefault(i, e["mono_ns"])
                if len(local[key]) >= 3:
                    observed.setdefault(key, t)
    emitted = json.loads((trial / "quorum.json").read_bytes())
    require(
        len(observed) == len(emitted)
        and observed == {(v["kind"], v["height"]): v["observed_ns"] for v in emitted},
        "third-observed quorum does not reconstruct",
    )
    for h in range(1, n + 1):
        require(
            all(len(local[k, h]) == 4 for k in ("ordered", "executed", "verified")),
            "completed trial lacks a validator observation",
        )
    for i, events in enumerate(logs):
        floors = delivery_floors(arrivals, i)
        for e in events:
            if e["height"] in floors and e["kind"] in (
                "admitted",
                "branch_admitted",
                "executed",
                "ordered",
                "verified",
                "vote_dispatch",
            ):
                require(
                    e["mono_ns"] >= floors[e["height"]], "validator processed a body before its file release"
                )
    if diagnostic:
        phases = {p["name"]: p["mono_ns"] for p in report["phases"]}
        require(
            observed["verified", 8] <= phases["quorum_verified_h8"]
            and max(local["verified", n].values()) <= phases["all_verified_last_height"],
            "diagnostic barriers",
        )
        require(
            [r["height"] for r in arrivals] == list(range(1, n + 1))
            and phases["begin_workload"] <= arrivals[0]["started_ns"],
            "diagnostic arrival schedule",
        )
        result = dict(status="complete", case=report["case"], filled_heights=n, all_four_verified=True)
        if report["case"] == "leader":
            roster = json.loads((certificates / "roster.json").read_bytes())
            election = report["election"]
            i = election["node"]
            proposed = election["witness"]
            history = complete_jsonl(certificates / f"node{i}/protocol.jsonl")[0]
            require(
                proposed["kind"] == "CreateProposal"
                and proposed in history
                and election["application"] in logs[i]
                and election["application"]["kind"] == "body_stalled"
                and election["application"]["height"] == 1
                and election["application"]["missing"] is True,
                "targeted leader witness",
            )
            identities = sorted(row["node_id"] for row in roster)
            require(
                identities[leader_index(proposed["round"])] == roster[i]["node_id"],
                "victim not elected in witnessed round",
            )
            stop, resume = phases["elected_proposer_killed"], phases["proposer_relaunched"]
            require(
                proposed["mono_ns"] <= stop <= phases["begin_workload"] <= arrivals[0]["started_ns"]
                and phases["quorum_verified_h8"] < resume,
                "targeted outage ordering",
            )
            ready = next(e for e in logs[i] if e["kind"] == "ready" and e["mono_ns"] >= resume)
            require(
                not any(stop < e["mono_ns"] < resume for e in logs[i])
                and local["verified", 8][i] >= resume
                and all(t <= phases["quorum_verified_h8"] for j, t in local["verified", 8].items() if j != i),
                "leader logged while offline or H8 not recovered",
            )
            result.update(
                elected_node=i,
                elected_round=proposed["round"],
                survivors_verified_new_height=8,
                missing_leader_ready_ms=(ready["mono_ns"] - resume) / 1e6,
            )
        else:
            require(report["case"] == "bandwidth", "unknown diagnostic")
        return result
    target = report["prelude"] - 5
    require(
        target == report["prelude_verified_target"]
        and report["prelude_observed"]["verified"] >= target
        and observed["verified", target] <= report["start_ns"] - 20_000_000,
        "warm-up gate",
    )
    result = dict(status="complete", metrics=timing(report, arrivals, observed, local, chain))
    if report["restart"]:
        stop, restart = report["fault"]
        require(
            stop["kind"] == "stopped"
            and restart["kind"] == "restarted"
            and stop["node"] == restart["node"] == 3
            and stop["mono_ns"] < restart["mono_ns"],
            "fault sequence",
        )
        t0, t1 = stop["mono_ns"], restart["mono_ns"]
        require(not any(t0 < e["mono_ns"] < t1 for e in logs[3]), "unavailable validator emitted events")
        quorum = {h: sorted(local["verified", h].values())[2] for h in range(1, n + 1)}
        at_stop = max((h for h, t in quorum.items() if t <= t0), default=0)
        at_restart = max((h for h, t in quorum.items() if t <= t1), default=0)
        ready = next(e for e in logs[3] if e["kind"] == "ready" and e["mono_ns"] >= t1)
        if max(0, ready["height"] - 3) >= at_restart:
            checkpoint = ready["mono_ns"]
        else:
            checkpoint = min(
                e["mono_ns"]
                for e in logs[3]
                if e["kind"] == "verified" and e["mono_ns"] >= t1 and e["height"] >= at_restart
            )
        result["recovery"] = dict(
            verified_at_stop=at_stop,
            verified_at_restart=at_restart,
            quorum_progress_while_down=at_restart - at_stop,
            local_ready_ms=(ready["mono_ns"] - t1) / 1e6,
            catchup_ms=(max(checkpoint, ready["mono_ns"]) - t1) / 1e6,
        )
    else:
        require(not report["fault"], "unexpected ordinary-row interruption")
    return result
