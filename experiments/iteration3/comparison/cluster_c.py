"""Launch a pinned four-process MonadBFT native research deployment on loopback."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
PIPELINE = ROOT / "experiments/iteration2/pipeline"
sys.path.insert(0, str(PIPELINE))
import cluster as common


class MonadNodes(common.Nodes):
    def __init__(self, root, binary, mode, manifest, network_delay, worker_delay_us=0):
        if mode != "overlap":
            raise ValueError("C must use the asynchronous execution policy")
        if network_delay not in ("50ms", "150ms"):
            raise ValueError("Supported Monad pacemaker deltas are 50ms and 150ms")
        self.root = root
        self.binary = binary
        self.processes = {}
        self.launches = []
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("CLOB_")}
        self.env.update(TOKIO_WORKER_THREADS="1", RAYON_NUM_THREADS="1", RUST_LOG="warn",
                        CLOB_EXEC_DELAY_US=str(worker_delay_us), CLOB_MONAD_DELTA_MS=network_delay[:-2])
        subprocess.run([binary, "keygen", root], check=True, capture_output=True)
        self.address = common.bind_endpoints()
        common.write(root / "peers.json", self.address)
        # The shared controller hashes the published roster before launching processes.
        (root / "public_keys").write_bytes((root / "roster.json").read_bytes())
        for node in range(4):
            path = self.app(node)
            (path / "inbox").mkdir(parents=True)
            (path / "manifest.json").write_bytes(manifest)

    def app(self, node):
        return self.root / f"node{node}" / "app"

    def start(self, node):
        cmd = [str(self.binary), "run", str(self.root), str(node)]
        with (self.root / f"node{node}.log").open("ab") as log:
            self.processes[node] = subprocess.Popen(cmd, env=self.env, stdout=log, stderr=log)
        self.launches.append(dict(node=node, mono_ns=common.CLOCK(), args=cmd))


def archive_public(nodes, out):
    """Whitelist public reconstruction material. A node's identity file is private."""
    out.mkdir()
    for f in ("roster.json", "peers.json"):
        shutil.copyfile(nodes.root / f, out / f)
    for i in range(4):
        base = nodes.root / f"node{i}"
        dest = out / base.name
        dest.mkdir()
        for name in ("wal.bin", "app/native.wal", "app/events.jsonl", "network.bin", "protocol.jsonl"):
            source = base / name
            if source.is_file():
                dst = dest / name
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, dst)
        if (base / "wire").is_dir():
            shutil.copytree(base / "wire", dest / "wire", ignore=shutil.ignore_patterns(".writing"))
        for part in ("headers", "bodies", "finalized"):
            source = base / "ledger" / part
            if source.is_dir():
                shutil.copytree(source, dest / "ledger" / part,
                                ignore=shutil.ignore_patterns(".writing"))


def run(args):
    args.out.mkdir(parents=True, exist_ok=False)
    binary, library = args.binary.resolve(), args.library.resolve()
    os.environ["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None, [str(library.parent),
                                                                   os.environ.get("LD_LIBRARY_PATH")]))
    source = lambda *x: subprocess.check_output(["git", "-C", str(ROOT), *x], text=True).strip()
    report = dict(status="incomplete", issue=84, panel="RQ3B", implementation="C",
                  platform=platform.platform(), affinity=sorted(os.sched_getaffinity(0)),
                  cpu_max=common.limit("cpu.max"), memory_max=common.limit("memory.max"),
                  driver_sha=source("rev-parse","HEAD"), driver_dirty=source("status","--porcelain"),
                  upstream_revision="4d03eac861510cb0c09f80221e55b5ac430d09d0",
                  protocol_revision=args.protocol_revision, native_revision=args.native_revision,
                  binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
                  library_sha256=hashlib.sha256(library.read_bytes()).hexdigest(), argv=sys.argv)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            common.run(args, Path(tmp), args.out, report, node_factory=MonadNodes, archive=archive_public)
    except Exception as exc:
        report.update(status="failed", error=repr(exc))
        raise
    finally:
        common.write(args.out / "run.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("binary","inputs","out"):
        parser.add_argument(name,type=Path)
    parser.add_argument("mode",choices=["overlap"])
    parser.add_argument("--rate",type=float,required=True)
    parser.add_argument("--library",type=Path,required=True)
    parser.add_argument("--protocol-revision",required=True)
    parser.add_argument("--native-revision",required=True)
    parser.add_argument("--timeout",type=float,default=60)
    parser.add_argument("--prelude",type=int,default=8)
    parser.add_argument("--worker-delay-us",type=int,default=0)
    parser.add_argument("--network-delay",default="monad-delta-50ms",help="metadata for the pinned C pacemaker delta")
    parser.add_argument("--restart",action="store_true")
    parser.add_argument("--outage",type=float,default=1.0)
    run(parser.parse_args())
