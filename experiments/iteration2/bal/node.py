"""Loopback-only pinned Reth process and matched block operations."""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "experiments/parallel-evm"))
from bal_probe import EXCHANGE, ZERO, fc, rpc, unused_port


class Node:
    def __init__(self, proc, http, auth, metrics, secret, fork):
        self.proc, self.http, self.auth, self.metrics = proc, http, auth, metrics
        self.secret, self.amsterdam = secret, fork == "amsterdam"

    def eth(self, method, params):
        return rpc(self.http, method, params)

    def engine(self, method, params):
        return rpc(self.auth, method, params, self.secret)

    def build(self, parent, timestamp, txs, extra):
        attrs = {"timestamp": hex(timestamp), "prevRandao": ZERO, "suggestedFeeRecipient": "0x"+"34"*20,
                 "withdrawals": [], "parentBeaconBlockRoot": ZERO, "targetGasLimit": hex(500_000_000)}
        if self.amsterdam:
            attrs["slotNumber"] = hex(timestamp - 1)
        result = self.eth("testing_buildBlockV1", [parent, attrs, txs, extra])
        payload = result["executionPayload"]
        if payload["transactions"] != txs or ("blockAccessList" in payload) != self.amsterdam:
            raise ValueError("builder dropped/reordered transactions or returned unexpected BAL")
        return result

    def submit(self, envelope):
        payload = envelope["executionPayload"]
        status = self.engine("engine_newPayloadV5" if self.amsterdam else "engine_newPayloadV4",
                             [payload, [], ZERO, envelope["executionRequests"]])
        if status["status"] != "VALID" or status["latestValidHash"] != payload["blockHash"]:
            raise ValueError(status)
        return status

    def adopt(self, head, finalized):
        state = {**fc(finalized), "headBlockHash": head}
        method, params = ("engine_forkchoiceUpdatedV4", [state, None, None]) if self.amsterdam else (
            "engine_forkchoiceUpdatedV3", [state, None])
        result = self.engine(method, params)
        if result["payloadStatus"]["status"] != "VALID":
            raise ValueError(result)

    def counters(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.metrics}/metrics",timeout=8) as response:
            body = response.read().decode()
        terms = ("execution_histogram", "block_access_list", "post_execution_validation",
                 "block_validation_total", "state_root_histogram", "block_insert_total_duration")
        counters = {}
        for line in body.splitlines():
            if line.startswith("#") or not any(t in line for t in terms):
                continue
            key, value = line.rsplit(" ", 1)
            if "_count" in key or "_sum" in key or key.endswith("_total"):
                counters[key] = float(value)
        return counters

    def measured(self, fn):
        before = self.counters()
        status = Path(f"/proc/{self.proc.pid}/status")
        def rss():
            return {k: int(v) for k,v in re.findall(r"^(VmRSS|VmHWM):\s+([0-9]+)", status.read_text(), re.M)}
        clock = (~self.proc.pid << 3) | 2
        resource_before = rss()
        cpu = time.clock_gettime_ns(clock)
        start = time.perf_counter_ns()
        value = fn()
        wall = time.perf_counter_ns()-start
        cpu = time.clock_gettime_ns(clock)-cpu
        after = self.counters()
        metrics = {k: v-before.get(k,0) for k,v in after.items() if v != before.get(k,0)}
        return value, {"wall_ns": wall, "node_cpu_ns":cpu, "before_kib":resource_before,
                       "after_kib":rss(), "reth_metric_deltas":metrics}


@contextmanager
def node(reth, base, chain, label, fork, serial=False):
    datadir = base / label
    datadir.mkdir()
    secret = os.urandom(32)
    jwt = datadir / "jwt"
    jwt.write_text(secret.hex())
    ports = set()
    while len(ports) < 3:
        ports.add(unused_port())
    http, auth, metrics = sorted(ports)
    cmd = [reth,"node","--datadir",str(datadir),"--chain",str(chain),"--disable-discovery","--trusted-only",
           "--max-outbound-peers","0","--addr","127.0.0.1","--port","0","--ipcdisable",
           "--http","--http.addr","127.0.0.1","--http.port",str(http),"--http.api","eth,testing",
           "--authrpc.port",str(auth),"--authrpc.jwtsecret",str(jwt),"--metrics",f"127.0.0.1:{metrics}",
           "--log.file.directory",str(datadir/"logs")]
    if serial:
        cmd.append("--engine.disable-bal-parallel-execution")
    log_path = datadir/"node.log"
    with log_path.open("w") as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
        try:
            n = Node(proc,http,auth,metrics,secret,fork)
            for _ in range(250):
                if proc.poll() is not None:
                    raise RuntimeError(log_path.read_text()[-4000:])
                try:
                    n.eth("eth_chainId", [])
                    break
                except OSError:
                    time.sleep(.05)
            else:
                raise TimeoutError(label)
            yield n
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
