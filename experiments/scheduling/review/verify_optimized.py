"""Independently replay candidate schedulers, checking whole state and each receipt."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "independent"))
from oracle import cancel, digest, encode, fixture, place, run, tag


def wide_blocks():
    """Mix deep, independent blocks with a single new cross-book maker dependency."""
    funding = [dict(owner=i, base=1000, quote=10000) for i in range(12)]
    funding[11]["quote"] = 0
    initial = [tag(m, place(m+1, 2*m, "Sell", 4, 1)) for m in range(4)]
    batches = []
    next_id = 100
    for number in range(4):
        block = []
        # Each 512-command block contains many independent books and fresh IDs.
        for j in range(508):
            m = j % 4
            owner = 2*m + (j // 4 % 2)
            block.append(tag(m, place(next_id, owner, "Buy", 1, 1, "Ioc")))
            next_id += 1
        if number == 0:
            for m in range(4):
                block.append(tag(m, place(next_id, 2*m+1, "Buy", 4, 1, "Ioc")))
                next_id += 1
        elif number == 1:
            # A first-time maker receives precisely the funds a later book spends.
            maker, taker, spend = next_id, next_id + 1, next_id + 2
            block.extend([tag(0, place(maker, 11, "Sell", 3, 2)),
                          tag(0, place(taker, 0, "Buy", 3, 2, "Ioc")),
                          tag(2, place(spend, 11, "Buy", 6, 1)),
                          tag(3, place(spend, 1, "Buy", 1, 1))])
            next_id += 3
        elif number == 2:
            # Cross-book duplicate ID after a cancellation and after an IOC expires.
            block.extend([tag(1, cancel(spend, 11)), tag(2, cancel(spend, 11)),
                          tag(1, place(spend, 0, "Sell", 6, 1)),
                          tag(2, place(taker, 1, "Sell", 4, 1, "Ioc"))])
        else:
            # Disjoint books are eligible again after the cross-book block drains.
            for m in range(4):
                block.append(tag(m, place(next_id, 2*m, "Sell", 3, 1)))
                next_id += 1
        batches.append(block)
    trace = dict(version=2, markets=4, seed=1307, funding=funding, initial=initial, batches=batches)
    _, state, receipts = run(funding, 4, initial, batches, 2)
    return trace, dict(state=state, receipts=receipts)


def check(binary, path, label, trace, expected, methods, report):
    path.write_bytes(encode(trace))
    for method in methods:
        for workers in ([1] if method == "seq" else [1, 2, 4]):
            argv = [str(binary), "replay", str(path), method, str(workers)]
            observed = json.loads(subprocess.check_output(argv))
            if observed["state"] != expected["state"] or observed["receipts"] != expected["receipts"]:
                raise ValueError((label, method, workers, "state or ordered receipt discrepancy"))
            if label == "wide-mixed" and method == "adaptive":
                counters = ("adaptive_direct_blocks", "adaptive_partition_attempts",
                            "owned_partition_blocks", "fallback_commands")
                expected_path = (4, 0, 0, 0) if workers == 1 else (0, 4, 2, 1024)
                actual = tuple(observed["stats"][name] for name in counters)
                if actual != expected_path:
                    raise ValueError(("adaptive ownership/fallback on known blocks", workers, actual))
            report["observations"].append(dict(case=label, method=method, workers=workers,
                trace_sha256=digest(trace), state_sha256=digest(expected["state"]),
                receipts_sha256=digest(expected["receipts"]), commands=len(expected["receipts"]),
                stats=observed["stats"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("methods", nargs="+")
    args = parser.parse_args()
    root = args.checkout.resolve()
    get = lambda *cmd: subprocess.check_output(list(cmd), cwd=root, text=True).strip()
    if get("git", "status", "--porcelain"):
        raise ValueError("use a clean implementation checkout")
    binary = root / "experiments/scheduling/target/release/clob-schedule"
    report = dict(source_sha=get("git","rev-parse","HEAD"), binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
                  invocation=sys.argv, methods=args.methods, observations=[])
    with args.output.open("x") as stream, tempfile.TemporaryDirectory() as td:
        try:
            for seed in (241, 9907, 95811):
                trace, expected = fixture(2, seed)
                check(binary, Path(td)/"trace.json", f"edge-{seed}", trace, expected, args.methods, report)
            trace, expected = wide_blocks()
            check(binary, Path(td)/"trace.json", "wide-mixed", trace, expected, args.methods, report)
            report["status"] = "complete"
        except Exception as exc:
            report.update(status="failed", error=repr(exc))
            raise
        finally:
            json.dump(report, stream, indent=2)
            stream.write("\n")


if __name__ == "__main__":
    main()
