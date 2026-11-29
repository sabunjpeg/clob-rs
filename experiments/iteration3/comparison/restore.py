"""Validate archived inventory, restore plans, fixtures and public trial trees."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile


def restore_bundle(file, output, key, row):
    """Verify the compressed digest, archive membership and safe extracted paths."""
    with file.open("rb") as stream:
        if row["bytes"] != file.stat().st_size or row["sha256"] != hashlib.file_digest(stream, "sha256").hexdigest():
            raise ValueError(f"Corrupt archive {file.name}")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile() as tmp:
        subprocess.run(["zstd", "-qdc", str(file)], stdout=tmp, check=True)
        tmp.seek(0)
        with tarfile.open(fileobj=tmp) as tar:
            members = tar.getmembers()
            if (len(members) != row["files"] or len({m.name for m in members}) != len(members)
                    or any(not m.name.startswith(key+"/") or not (m.isfile() or m.islnk()) for m in members)
                    or any(m.islnk() and not m.linkname.startswith(key+"/") for m in members)):
                raise ValueError(f"Unexpected contents {file.name}")
            tar.extractall(output, members=members, filter="data")


def restore(archive, output):
    index = json.loads((archive/"inventory.json").read_bytes())
    expected = {}
    for panel in ("calibration", "primary", "repeat"):
        output_dir = output/panel
        output_dir.mkdir(parents=True, exist_ok=False)
        plan = archive/panel/"plan.json"
        shutil.copyfile(plan, output_dir/"plan.json")
        rows = json.loads(plan.read_bytes())["trials"]
        expected[panel] = {row["key"] for row in rows}
        expected.setdefault("inputs", set()).update(row["input"] for row in rows)
    expected["inputs"].add("inputs")  # released 18-height qualification fixture
    expected["diagnostics"] = {f"{case}-{arm}" for arm in ("B","C") for case in ("leader","bandwidth")}
    for row in index:
        group, name = row["group"], row["archive"]
        if group not in expected or not re.fullmatch(r"[\w.-]+\.tar\.zst", name):
            raise ValueError("Invalid indexed archive")
        key = name.removesuffix(".tar.zst")
        expected[group].remove(key)
        file = archive/group/name
        restore_bundle(file,output/group,key,row)
    if any(expected.values()):
        raise ValueError(f"Missing planned evidence {expected}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    restore(args.archive, args.output)
