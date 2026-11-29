"""Write reproducible, per-trial public evidence bundles, with duplicate files as tar links."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile


PUBLIC = re.compile(
    r"(?:run\.json|arrivals\.json|quorum\.json|events\.jsonl\.gz|diagnostic\.json|udp\.json|node[0-3](?:-tail)?\.log"
    r"|trace/(?:udp|sync)\.[0-3]\.\d+|certificates/(?:public_keys|roster\.json|peers\.json|node[0-3]\.sqlite\.gz"
    r"|node[0-3]/(?:wal\.bin|app/(?:native\.wal|events\.jsonl)|network\.bin|protocol\.jsonl"
    r"|wire/[0-9a-f]{64}|ledger/(?:headers|bodies)/[0-9a-f]{64}|ledger/finalized/\d+\.json)))"
)
INPUT = re.compile(r"(?:manifest\.json|config\.json|oracle\.json|bodies/\d+\.json)")


def write_bundle(directory, output, inputs, member_pattern=None):
    allowed = member_pattern or (INPUT if inputs else PUBLIC)
    seen = {}
    files = 0
    with output.open("xb") as out, subprocess.Popen(
            ["zstd", "-q", "-T1", "-3", "-c"], stdin=subprocess.PIPE, stdout=out) as zstd:
        try:
            with tarfile.open(fileobj=zstd.stdin, mode="w|") as tar:
                for path in sorted(directory.rglob("*")):
                    if path.is_dir() and not path.is_symlink():
                        continue
                    relative = path.relative_to(directory).as_posix()
                    if not path.is_file() or path.is_symlink() or not allowed.fullmatch(relative):
                        raise ValueError(f"Unexpected evidence file: {relative}")
                    raw = path.read_bytes()
                    info = tarfile.TarInfo(f"{directory.name}/{relative}")
                    info.mode = 0o644
                    digest = hashlib.sha256(raw).digest()
                    if digest in seen:
                        info.type = tarfile.LNKTYPE
                        info.linkname = seen[digest]
                        tar.addfile(info)
                    else:
                        seen[digest] = info.name
                        info.size = len(raw)
                        tar.addfile(info, io.BytesIO(raw))
                    files += 1
        finally:
            zstd.stdin.close()
            if zstd.wait():
                raise RuntimeError("zstd compressor failed")
    return files, len(seen)


def pack(directory, output, inputs=False, member_pattern=None):
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        completed = Path(tmp) / "archive.tar.zst"
        files, unique = write_bundle(directory, completed, inputs, member_pattern)
        with completed.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        os.link(completed, output)
    return dict(archive=output.name, files=files, unique_files=unique,
                bytes=output.stat().st_size, sha256=digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--inputs", action="store_true")
    args = parser.parse_args()
    print(json.dumps(pack(args.directory, args.output, args.inputs)))
