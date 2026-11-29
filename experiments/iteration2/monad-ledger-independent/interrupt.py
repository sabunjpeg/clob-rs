"""Replay a retained fixture with a real worker interruption after a strict published prefix."""
import argparse
import base64
import gzip
import hashlib
import json
from pathlib import Path
import re
import signal
import subprocess
from tempfile import TemporaryDirectory
import time


def require(ok, description):
    if not ok:
        raise ValueError(description)


def wire(value):
    return json.dumps(value, separators=(",", ":")).encode()


def sha(bytes_):
    return hashlib.sha256(bytes_).hexdigest()


def restore(files, ledger):
    for sub in ("headers", "bodies"):
        (ledger/sub).mkdir(parents=True)
    for name, item in files.items():
        require(re.fullmatch(r"(headers|bodies)/[0-9a-f]{64}|headers/(proposed|voted|finalized)_head", name), "unexpected fixture path")
        dest = ledger/name
        if "target" in item:
            require(name.endswith("_head") and re.fullmatch("[0-9a-f]{64}", item["target"]), "unexpected head")
            dest.symlink_to(item["target"])
        else:
            require(not name.endswith("_head"), "expected a symlink head")
            dest.write_bytes(base64.b64decode(item["bytes_base64"], validate=True))


def records(cache):
    return {p.name: p.read_bytes() for p in sorted(cache.glob("*.json"))}


def run(worker, archived, temp):
    data = json.loads(gzip.decompress(archived.read_bytes()))
    expected = data["report"]["blocks"]
    ledger, partial, clean = (temp/name for name in ("ledger","partial","clean"))
    restore(data["files"], ledger)
    manifest_path = temp/"manifest.json"
    manifest_path.write_bytes(wire(data["manifest"]))
    def args(cache):
        return [worker, "worker", ledger, manifest_path, cache, "finalized"]
    # The immutable finalized head exists before launching this local child.
    # Sample the number of atomically published files; unpublished temps do not count.
    cutoff = max(1,len(expected)//3)
    child = subprocess.Popen(args(partial), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        deadline = time.monotonic() + 30
        while sum(1 for _ in partial.glob("*.json")) < cutoff:
            require(child.poll() is None, "child exited before the interruption point")
            require(time.monotonic() < deadline, "did not publish enough block results")
            time.sleep(.0001)
        child.kill()
        child.communicate(timeout=10)
        require(child.returncode == -signal.SIGKILL, "worker completed before actual SIGKILL")
    finally:
        if child.poll() is None:
            child.kill()
            child.communicate(timeout=10)
    before = records(partial)
    expected_names = [r["upstream_id"][2:] + ".json" for r in expected]
    require(cutoff <= len(before) < len(expected) and set(before) == set(expected_names[:len(before)]), "not an exact strict prefix")
    partial_result = json.loads(subprocess.check_output(args(partial)))
    clean_result = json.loads(subprocess.check_output(args(clean)))
    after, baseline = records(partial), records(clean)
    require(partial_result == clean_result == data["report"]["recovered"], "recovered tip")
    require(after == baseline and set(after) == set(expected_names), "replayed record bytes")
    for k,v in before.items():
        require(after[k] == v, "changed published record")
    for name, expected_row in zip(expected_names, expected, strict=True):
        require(json.loads(after[name]) == expected_row, "record differed from archived operation")
    return {"input_archive":archived.name, "archive_sha256":sha(archived.read_bytes()),"manifest_sha256":sha(manifest_path.read_bytes()),
            "sigkill_returncode":child.returncode,"cutoff":cutoff,"complete_files_after_kill":len(before),
            "finalized_height":len(expected),"tip":partial_result["upstream_id"],"last_application_id":partial_result["application_id"],
            "matching_original_files":len(after),"cold_and_resumed_record_sha256":{name:sha(value) for name,value in after.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("worker", type=Path)
    parser.add_argument("archive", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    outputs = []
    for archive in args.archive:
        with TemporaryDirectory() as directory:
            outputs.append(run(args.worker, archive, Path(directory)))
    with args.out.open("x") as f:
        json.dump({"worker_sha256":sha(args.worker.read_bytes()),"cases":outputs}, f, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
