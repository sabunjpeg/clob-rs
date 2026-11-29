"""Run the pinned four-process CLOB validator experiment and retain local telemetry."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import signal
import socket
import sqlite3
import shutil
from contextlib import closing
import subprocess
import tempfile
import threading
import time

CLOCK = time.monotonic_ns
QUORUM = 3


def write(path, obj):
    path.write_text(json.dumps(obj, indent=2)+"\n")


def limit(name):
    path=Path("/sys/fs/cgroup")/name
    return path.read_text().strip() if path.exists() else None


def bind_endpoints():
    sockets=[]
    try:
        for _ in range(4):
            sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
            sockets.append(sock)
            sock.bind(("127.0.0.1",0))
        return [f"127.0.0.1:{s.getsockname()[1]}" for s in sockets]
    finally:
        for s in sockets:
            s.close()


class Nodes:
    def __init__(self, root, binary, mode, manifest, network_delay, worker_delay_us=0):
        self.root=root
        self.env={k:v for k,v in os.environ.items() if not k.startswith("CLOB_")}
        self.env.update(TOKIO_WORKER_THREADS="1", RUST_LOG="warn", CLOB_APP_MODE=mode,
                        CLOB_EXEC_DELAY_US=str(worker_delay_us))
        self.binary=binary
        self.delay=network_delay
        self.processes={}
        self.launches=[]
        subprocess.run([binary,"generate","-d",root,"-n","4"],check=True,capture_output=True)
        self.address=bind_endpoints()
        (root/"peers").write_text("\n".join(self.address)+"\n")
        for i in range(4):
            a=self.app(i)
            (a/"inbox").mkdir(parents=True)
            (a/"manifest.json").write_bytes(manifest)

    def app(self,i):
        return self.root/f"app{i}"

    def start(self,i):
        args=["-i",f"node{i}","run","-l",self.address[i],"-d",f"node{i}","-k",f"{i}.key",
              "-p","public_keys","--peer-list","peers","--network-delay",self.delay]
        with (self.root/f"node{i}.log").open("ab") as log:
            self.processes[i]=subprocess.Popen([self.binary,*args],cwd=self.root,stdout=log,stderr=log,
                env={**self.env,"CLOB_APP_DIR":str(self.app(i))})
        self.launches.append(dict(node=i,mono_ns=CLOCK(),args=args))

    def stop(self):
        for proc in self.processes.values():
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
        for proc in self.processes.values():
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def body_release(nodes,bodies,h,scheduled):
    before=CLOCK()
    delivered=[]
    for node in range(4):
        path=nodes.app(node)/"inbox"/f"{h}.json"
        tmp=path.with_suffix(".tmp")
        tmp.write_bytes(bodies[h-1])
        os.replace(tmp,path)
        delivered.append(CLOCK())
    return dict(height=h,scheduled_ns=scheduled,started_ns=before,delivered_ns=delivered)


class Observer:
    """Observe fresh events as they become readable. Restart duplicates stay in raw data."""
    def __init__(self,nodes,expected):
        self.nodes=nodes
        self.expected=expected
        self.offset=[0]*4
        self.rows=[]
        self.seen={}
        self.quorum={}

    def poll(self):
        for i in range(4):
            path=self.nodes.app(i)/"events.jsonl"
            if not path.exists():
                continue
            with path.open("rb") as fd:
                if fd.seek(0,2)<self.offset[i]:
                    raise ValueError("Validator telemetry was truncated over restart")
                fd.seek(self.offset[i])
                for line in fd:
                    if not line.endswith(b"\n"):
                        break
                    self.offset[i]+=len(line)
                    observed=CLOCK()
                    row=json.loads(line)
                    self.rows.append(dict(node=i,observed_ns=observed,event=row))
                    kind,h=row["kind"],row.get("height")
                    if kind not in ("ordered","executed","verified"):
                        continue
                    if type(h) is not int or not 0 <= h < len(self.expected):
                        raise ValueError("Unexpected telemetry height")
                    target=self.expected[h]
                    if row["block_id"] != target["block_id"]:
                        raise ValueError(f"Unexpected {kind} block at {h} on validator {i}")
                    if kind!="ordered" and any(row[k]!=target[k] for k in ("state_root","receipts_root","fills")):
                        raise ValueError(f"Wrong application result at {h} on validator {i}")
                    if kind=="verified" and (row["anchor_height"]!=h+3 or
                            row["anchor_id"]!=self.expected[h+3]["block_id"]):
                        raise ValueError(f"Wrong certified ancestor at {h} on validator {i}")
                    if row["mono_ns"]>observed:
                        raise ValueError("Validator timestamps exceed observer monotonic clock")
                    by_node=self.seen.setdefault((kind,h),{})
                    by_node.setdefault(i,row["mono_ns"])
                    if len(by_node)>=QUORUM:
                        self.quorum.setdefault((kind,h),observed)


def archive_certificates(nodes, out):
    """Keep only public verification material. Backup also includes committed WAL pages."""
    out.mkdir()
    shutil.copyfile(nodes.root / "public_keys", out / "public_keys")
    for i in range(4):
        original = nodes.root / f"node{i}" / "history.db"
        if not original.is_file():
            continue
        snapshot = nodes.root / f"snapshot-{i}.sqlite"
        with closing(sqlite3.connect(original.as_uri()+"?mode=ro",uri=True)) as source:
            with closing(sqlite3.connect(snapshot)) as dest:
                source.backup(dest)
        with snapshot.open("rb") as inp, gzip.open(out / f"node{i}.sqlite.gz","wb") as packed:
            shutil.copyfileobj(inp,packed)


def run(args,root,out,report, *, node_factory=Nodes, archive=archive_certificates):
    inputs=args.inputs.resolve()
    config=json.loads((inputs/"config.json").read_bytes())
    manifest=(inputs/"manifest.json").read_bytes()
    expected_raw=(inputs/"oracle.json").read_bytes()
    if (hashlib.sha256(manifest).hexdigest()!=config["manifest_sha256"] or
            hashlib.sha256(expected_raw).hexdigest()!=config["oracle_sha256"]):
        raise ValueError("Prepared inputs changed")
    n=config["heights"]
    if not 6<=args.prelude<n-1 or args.rate<=0:
        raise ValueError("Need a positive rate and at least two measured heights after a six-block prelude")
    bodies=[(inputs/"bodies"/f"{h}.json").read_bytes() for h in range(1,n+1)]
    if [hashlib.sha256(x).hexdigest() for x in bodies]!=json.loads(manifest)["payload_sha256"]:
        raise ValueError("Input bytes differ from frozen manifest")
    expected=json.loads(expected_raw)
    nodes=node_factory(root,args.binary.resolve(),args.mode,manifest,args.network_delay,args.worker_delay_us)
    obs=Observer(nodes,expected)
    stop=threading.Event()
    pub_error=[]
    releases=[]
    fault=[]
    publisher=None
    report.update(input=config,mode=args.mode,offered_blocks_s=args.rate,prelude=args.prelude,
                  network_delay=args.network_delay, worker_delay_us=args.worker_delay_us, restart=args.restart,
                  public_keys_sha256=hashlib.sha256((root/"public_keys").read_bytes()).hexdigest())
    def healthy(excluded=()):
        for i,proc in nodes.processes.items():
            if i not in excluded and proc.poll() is not None:
                raise RuntimeError(f"Validator {i} exited unexpectedly ({proc.returncode})")

    try:
        for i in range(4):
            nodes.start(i)
        for h in range(1,args.prelude+1):
            releases.append(body_release(nodes,bodies,h,CLOCK()))
        deadline=CLOCK()+int(args.timeout*1e9)
        prelude_target = args.prelude - 5
        while ("verified",prelude_target) not in obs.quorum:
            obs.poll()
            healthy()
            if CLOCK()>deadline: raise TimeoutError("Prelude did not reach its quorum-verified readiness height")
            time.sleep(.001)
        start=CLOCK()+20_000_000
        period=1e9/args.rate
        horizon=start+round((n-args.prelude)*period)
        report.update(start_ns=start,horizon_ns=horizon,prelude_verified_target=prelude_target,
                      prelude_observed={k:max((h for (kind,h) in obs.quorum if kind==k),default=0)
                                          for k in ("ordered","executed","verified")})
        def publish():
            try:
                for h in range(args.prelude+1,n+1):
                    scheduled=start+round((h-args.prelude-1)*period)
                    if stop.wait(max(0,(scheduled-CLOCK())/1e9)):
                        return
                    releases.append(body_release(nodes,bodies,h,scheduled))
            except Exception as err:
                pub_error.append(repr(err))
        publisher=threading.Thread(target=publish)
        publisher.start()
        stop_at=start+(horizon-start)//3
        restart_at=stop_at+int(args.outage*1e9)
        down=False
        while True:
            obs.poll()
            now=CLOCK()
            if args.restart and not fault and now>=stop_at:
                nodes.processes[3].kill()
                nodes.processes[3].wait(timeout=3)
                fault.append(dict(kind="stopped",node=3,mono_ns=CLOCK()))
                down=True
            if down and now>=restart_at:
                nodes.start(3)
                fault.append(dict(kind="restarted",node=3,mono_ns=CLOCK()))
                down=False
            healthy({3} if down else ())
            if pub_error: raise RuntimeError(pub_error[0])
            if not publisher.is_alive() and len(obs.seen.get(("verified",n),{}))==4 and (not args.restart or len(fault)==2):
                break
            if now>horizon+int(args.timeout*1e9):
                raise TimeoutError("Final workload height did not obtain four validated executions by drain deadline")
            time.sleep(.0005)
        for h in range(1,n+1):
            for kind in ("ordered","executed","verified"):
                if len(obs.seen.get((kind,h),{}))!=4:
                    raise ValueError(f"Incomplete replica event set at {kind} height {h}")
        report["status"]="complete"
    finally:
        stop.set()
        if publisher: publisher.join()
        nodes.stop()
        report.update(launches=nodes.launches, fault=fault, end_ns=CLOCK())
        write(out/"arrivals.json",releases)
        with gzip.open(out/"events.jsonl.gz","wt") as log:
            for item in obs.rows:
                log.write(json.dumps(item,separators=(",",":"))+"\n")
        write(out/"quorum.json",[{ "kind":k,"height":h,"observed_ns":v} for (k,h),v in obs.quorum.items()])
        archive(nodes,out/"certificates")
        if report["status"]!="complete":
            for i in range(4):
                p=root/f"node{i}.log"
                if p.exists(): (out/f"node{i}-tail.log").write_text("\n".join(p.read_text(errors="replace").splitlines()[-12:])+"\n")


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("binary",type=Path)
    ap.add_argument("inputs",type=Path)
    ap.add_argument("out",type=Path)
    ap.add_argument("mode",choices=["gated","overlap"])
    ap.add_argument("--study",choices=["RQ3A","RQ3B"],default="RQ3A")
    ap.add_argument("--rate",type=float,required=True,help="offered blocks/second after warm-up")
    ap.add_argument("--prelude",type=int,default=8)
    ap.add_argument("--timeout",type=float,default=20)
    ap.add_argument("--network-delay",default="50ms")
    ap.add_argument("--worker-delay-us",type=int,default=0,help="sleep before each native worker job")
    ap.add_argument("--restart",action="store_true")
    ap.add_argument("--outage",type=float,default=1)
    ap.add_argument("--protocol-revision",required=True)
    ap.add_argument("--native-revision",required=True)
    ap.add_argument("--library",type=Path,required=True,help="verified native application shared library")
    args=ap.parse_args()
    if not 0 <= args.worker_delay_us <= 1_000_000:
        ap.error("--worker-delay-us must be between 0 and 1000000")
    args.out.mkdir(parents=True,exist_ok=False)
    git=lambda *s:subprocess.check_output(["git","-C",Path(__file__).parent,*s],text=True).strip()
    if args.library:
        libdir=str(args.library.resolve().parent)
        os.environ["LD_LIBRARY_PATH"]=os.pathsep.join([libdir,os.environ.get("LD_LIBRARY_PATH","")]).rstrip(os.pathsep)
    report=dict(status="incomplete",panel=args.study,issue=84 if args.study=="RQ3B" else 64,argv=os.sys.argv,platform=platform.platform(),
                affinity=sorted(os.sched_getaffinity(0)),cpu_max=limit("cpu.max"),memory_max=limit("memory.max"),
                driver_sha=git("rev-parse","HEAD"),driver_dirty=git("status","--porcelain"),
                upstream_revision="9c0694bae302c062609e425436fad4cf710b7fd7",
                protocol_revision=args.protocol_revision,native_revision=args.native_revision,
                cpu=next((line.split(":",1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name")),None),
                binary_sha256=hashlib.sha256(args.binary.read_bytes()).hexdigest(),
                library_sha256=hashlib.sha256(args.library.read_bytes()).hexdigest() if args.library else None)
    write(args.out/"run.json",report)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            run(args,Path(tmp),args.out,report)
    except Exception as err:
        report.update(status="failed",error=repr(err))
        raise
    finally:
        write(args.out/"run.json",report)


if __name__=="__main__": main()
