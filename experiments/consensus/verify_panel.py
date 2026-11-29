"""Run independent and published reductions against every trial in a frozen panel."""
import argparse
from hashlib import sha256
import importlib.util
import json
import math
from pathlib import Path

from verify_delayed import checked
from verify_trial import verify


def compare(ours, published):
    local = ours["observation_metrics"]
    service = local["local_quorum_service"]
    for kind, expected in local["local_quorum_ms"].items():
        checked(published["scheduled_to_quorum_ms"][kind] == expected, f"{kind} local percentiles")
    for q in (50, 95, 99):
        checked(local["verified"][f"scheduled_p{q}_ms"] == published["scheduled_to_quorum_ms"]["verified_observed"][f"p{q}"],
                f"controller-observed p{q}")
    fields = [(service["blocks_per_second"], published["verified_commands_s"]/published["batch_size"]),
              (service["first_quarter_mean_backlog"], published["first_quarter_pending"]["mean"]),
              (service["last_quarter_mean_backlog"], published["last_quarter_pending"]["mean"]),
              (service["arrival_punctual_fraction"], published["fraction_released_within_1s"])]
    checked(all(math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12) for a, b in fields), "service/backlog mismatch")
    checked(service["finite_window_pass"] == published["sustainable_over_trial"], "finite-window classification")

    recovered = ours["recovery"]
    if recovered:
        for own, primary in (("target_at_restart", "quorum_verified_h_at_restart"),
                             ("prior_target_known", "height_known_before_stop"),
                             ("local_ready_ms", "relaunch_to_ready_ms"), ("catchup_ms", "node3_catch_up_ms")):
            checked(recovered[own] == published["recovery"][primary], f"recovery {own}")
    else:
        checked(published["recovery"] is None, "spurious recovery metric")


def audit(panel, inputs, verifier, published):
    plan = json.loads((panel / "plan.json").read_bytes())
    seen = set()
    trials = []
    for item in plan["trials"]:
        key = item["key"]
        checked(key not in seen, f"duplicate trial {key}")
        seen.add(key)
        path = panel / key
        run = json.loads((path / "run.json").read_bytes())
        checked((run["mode"], run["input"]["seed"], run["input"]["heights"], run["offered_blocks_s"], run["restart"]) ==
                tuple(item[f] for f in ("mode", "seed", "heights", "rate", "restart")), f"trial differs from plan: {key}")
        record = dict(key=key, status=run["status"])
        if run["status"] == "complete":
            print(f"Verifying {key}", flush=True)
            record["audit"] = verify(path, inputs / item["input"], verifier)
            compare(record["audit"], published(path))
        else:
            record["error"] = run.get("error")
        trials.append(record)
    checked({entry.name for entry in panel.iterdir() if entry.is_dir()} == seen, "unplanned or missing trial directory")
    return dict(panel=plan["panel"], rates=plan["rates"], plan_sha256=sha256((panel/"plan.json").read_bytes()).hexdigest(),
                verifier_sha256=sha256(verifier.read_bytes()).hexdigest(), trials=trials)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for arg in ("panel", "inputs", "bls_verifier", "published_analyzer", "output"):
        ap.add_argument(arg, type=Path)
    args = ap.parse_args()
    spec = importlib.util.spec_from_file_location("published_analysis", args.published_analyzer.resolve())
    reducer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reducer)
    result = audit(args.panel, args.inputs, args.bls_verifier.resolve(), reducer.analyze)
    with args.output.open("x") as out:
        json.dump(result, out, indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()
