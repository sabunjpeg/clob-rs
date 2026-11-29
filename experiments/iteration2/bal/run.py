"""Paired, valid fork-specific Reth flow and isolated Amsterdam generation experiment."""
import argparse
import gzip
import hashlib
import itertools
import json
import os
import platform
import random
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True
from node import ROOT, EXCHANGE, ZERO, node
from bal_probe import CHAIN_ID, SIGNER, COMMIT, genesis
from eth_account import Account
from eth_utils import keccak
import rlp

sys.path.insert(0, str(ROOT/"experiments/scheduling"))
from generate import make_trace, SEEDS
sys.path.insert(0, str(ROOT/"experiments/evm/markets"))
from adapter import prepare, receipts, snapshot

RETH_BIN = "4e3aa95116f3556d6d714c5ec823ea4aa7ab7975b7d01451b6275c6808257a64"
RUNTIME = "542bce3d18e2cd3d38702c0b47bf9ac3c73af3716c0358e229ffa99e9b1a1945"
TRADE = "0x"+keccak(text="Trade(uint64,uint64,uint64)").hex()
CACHES = ["first", "repeat"]


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def compact(obj):
    return json.dumps(obj, separators=(",",":"), sort_keys=True).encode()


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def digest(path):
    with open(path,"rb") as handle:
        return hashlib.file_digest(handle,"sha256").hexdigest()


def signed(calls):
    return ["0x"+bytes(Account.sign_transaction(
        {"chainId":CHAIN_ID, "nonce":nonce, "gas":1_000_000, "gasPrice":2_000_000_000,
         "to": EXCHANGE,"data":bytes.fromhex(call),"value":0}, SIGNER.key).raw_transaction).hex()
        for nonce,call in enumerate(calls)]


def fixture(seed, size, contract, native, tmp):
    trace = make_trace("uniform",seed)
    n = 0
    batches = []
    for batch in trace["batches"]:
        chunk = batch[:size-n]
        batches.append(chunk)
        n += len(chunk)
        if n == size:
            break
    trace["batches"] = batches
    path = tmp/"trace.json"
    path.write_bytes(compact(trace))
    expected = json.loads(subprocess.check_output([native,"replay",path,"seq","1"]))
    plan = prepare(trace,contract)
    plan["measured"] = list(itertools.chain.from_iterable(plan.pop("batches")))
    plan.update(caller=SIGNER.address, contract=EXCHANGE)
    tx = signed(plan["setup"]+plan["measured"])
    return trace,plan,expected,tx[:len(plan["setup"])],tx[len(plan["setup"]):]


def check_chain(node, payload, bal, trace, plan, expected):
    h = payload["blockHash"]
    block = node.eth("eth_getBlockByHash",[h,False])
    require(block["hash"] == h and block.get("blockAccessListHash") == bal["keccak"], "header BAL mismatch")
    signed_hashes = ["0x"+keccak(bytes.fromhex(tx[2:])).hex() for tx in payload["transactions"]]
    chain_receipts = node.eth("eth_getBlockReceipts",[h])
    require(signed_hashes == block["transactions"] == [r["transactionHash"] for r in chain_receipts],"chain order")
    semantic = []
    for row, matched in zip(chain_receipts,expected["receipts"],strict=True):
        require(row["blockHash"] == h, "receipt provenance")
        outcome = matched["receipt"]["outcome"]
        ok = not (isinstance(outcome,dict) and "Rejected" in outcome)
        logs = [log for log in row["logs"] if log["address"].lower()==EXCHANGE]
        trades = []
        for log in logs:
            require(log["topics"]==[TRADE], "event identity")
            raw = log["data"][2:]
            require(len(raw)==192, "trade data")
            trades.append(dict(zip(("maker","price","quantity"),
                                   [int(raw[i:i+64],16) for i in range(0,192,64)],strict=True)))
        exp_trades = outcome.get("Placed",{}).get("fills",[]) if isinstance(outcome,dict) else []
        require(bool(int(row["status"],16))==ok and trades==exp_trades, "full-node status/fills differ")
        semantic.append([ok,trades])
    getters = []
    for i in range(0,len(plan["queries"]),48):
        batch = [{"jsonrpc":"2.0","id":j,"method":"eth_call","params":[{"to":EXCHANGE,"data":"0x"+q},
                  {"blockHash":h}]} for j,q in enumerate(plan["queries"][i:i+48])]
        req = urllib.request.Request(f"http://127.0.0.1:{node.http}",data=compact(batch),
                                     headers={"Content-Type":"application/json"})
        with urllib.request.urlopen(req,timeout=30) as response:
            response_rows = sorted(json.load(response),key=lambda r:r["id"])
        getters.extend({"ok":True,"logs":[],"output":r["result"][2:]} for r in response_rows)
    require(snapshot(trace,getters)==expected["state"], "full-node exchange state differs")
    return {"ordered_status_fills_sha256":sha(compact(semantic)),"state_root":block["stateRoot"],
            "receipts_root":block["receiptsRoot"],"state_sha256":expected["state_sha256"],
            "gas_used":int(block["gasUsed"],16),"base_fee_wei":int(block["baseFeePerGas"],16),
            "gas_limit":int(block["gasLimit"],16),"receipt_gas_sum":sum(int(r["gasUsed"],16) for r in chain_receipts)}


def bal_info(payload):
    if "blockAccessList" not in payload:
        return {"bytes":0,"keccak":None,"accounts":0,"storage_changesets":0,"storage_reads":0}
    raw = bytes.fromhex(payload["blockAccessList"][2:])
    accounts = rlp.decode(raw)
    return {"bytes":len(raw),"keccak":"0x"+keccak(raw).hex(),"accounts":len(accounts),
            "storage_changesets":sum(len(a[1]) for a in accounts),"storage_reads":sum(len(a[2]) for a in accounts)}


def core_run(args, tmp, trace, plan, expected, enabled):
    path = tmp/"core-input.json"
    path.write_bytes(compact(plan))
    with (tmp/"core-result.json").open("wb") as dest:
        child = subprocess.Popen([args.core,path,enabled], stdout=dest)
        _, status, usage = os.wait4(child.pid,0)
        child.returncode = os.waitstatus_to_exitcode(status)
        require(child.returncode==0, "core process failed")
    cpu_user,cpu_sys,peak = usage.ru_utime,usage.ru_stime,usage.ru_maxrss
    rows = []
    for cache, row in zip(CACHES,json.loads((tmp/"core-result.json").read_bytes()),strict=True):
        commands = row.pop("rows")
        require(receipts(trace,commands)==expected["receipts"] and snapshot(trace,row.pop("queries"))==expected["state"],
                "core did not produce oracle state and complete receipts")
        row.update(cache=cache, process_user_s=float(cpu_user), process_system_s=float(cpu_sys),
                   process_peak_kib=int(peak), gas_sum=sum(r["gas"] for r in commands),
                   state_sha256=expected["state_sha256"],receipts_sha256=expected["receipts_sha256"])
        require((row["bal_bytes"]>0)==(enabled=="on"),"BAL recording toggle")
        rows.append(row)
    return rows


def full_node(args, fork, base, trace, plan, expected, setup_txs, measured_txs, store, rng):
    chain = genesis(args.reth,plan["runtime"])
    chain["gasLimit"] = hex(500_000_000)
    if fork=="osaka":
        del chain["config"]["amsterdamTime"]
    chain_path = base/(fork+".json")
    chain_path.write_bytes(compact(chain))
    rows, siblings = [], []
    with node(args.reth,base,chain_path,f"{fork}-builder",fork) as builder:
        genesis_h = builder.eth("eth_getBlockByNumber",["0x0",False])["hash"]
        setup = builder.build(genesis_h,2,setup_txs,"0x00")
        parent = setup["executionPayload"]["blockHash"]
        builder.submit(setup)
        builder.adopt(parent,parent)
        for cache, extra in zip(CACHES,["0x01","0x02"],strict=True):
            e,measurement = builder.measured(lambda: builder.build(parent,3,measured_txs,extra))
            siblings.append(e)
            p = e["executionPayload"]
            bal = bal_info(p)
            rows.append({"cache":cache,"builder":measurement,"bal":bal,"payload_hash":p["blockHash"],
                "payload_json_bytes":len(compact(p)),"receivers":{}})
    modes = ["default","serial"] if fork=="amsterdam" else ["serial"]
    rng.shuffle(modes)
    for mode in modes:
        with node(args.reth,base,chain_path,f"{fork}-{mode}",fork,mode=="serial") as receiver:
            receiver.submit(setup)
            receiver.adopt(parent,parent)
            for row,e in zip(rows,siblings,strict=True):
                _,m = receiver.measured(lambda: receiver.submit(e))
                delta = m["reth_metric_deltas"]
                require(delta.get("reth_sync_execution_execution_histogram_count")==1
                        and delta.get("reth_sync_block_validation_total_duration_count")==1,
                        f"missing fresh execution/validation observation: {delta}")
                row["receivers"][mode] = {"validation":m,"builder_plus_receiver_ns":row["builder"]["wall_ns"]+m["wall_ns"],
                                          "builder_plus_receiver_cpu_ns":row["builder"]["node_cpu_ns"]+m["node_cpu_ns"]}
            for row,e in zip(rows,siblings,strict=True):
                p = e["executionPayload"]
                receiver.adopt(p["blockHash"],parent)
                row["receivers"][mode]["verified"] = check_chain(receiver,p,row["bal"],trace,plan,expected)
    blob = gzip.compress(compact({"genesis":chain,"setup":setup,"siblings":siblings}),mtime=0)
    store.write_bytes(blob)
    return {"fork":fork,"genesis":genesis_h,"parent":parent,"archive_sha256":sha(blob),"rows":rows}


def main():
    p = argparse.ArgumentParser()
    for arg in ("reth","core","compiled","native","out"):
        p.add_argument("--"+arg,required=True,type=Path)
    p.add_argument("--order",type=int,required=True)
    p.add_argument("--qualify",action="store_true",help="One untimed gate, diagnostic readings discarded")
    args = p.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    rng = random.Random(args.order)
    bins = {k:digest(getattr(args,k)) for k in ("compiled","native","core","reth")}
    ver = subprocess.check_output([args.reth,"--version"],text=True)
    require(bins["reth"]==RETH_BIN and COMMIT in ver,"Reth release identity")
    contracts = json.loads(args.compiled.read_bytes())["contracts"]
    [contract] = [v for k,v in contracts.items() if k.endswith(":ExchangeV2")]
    require(sha(bytes.fromhex(contract["bin-runtime"]))==RUNTIME,"contract identity")
    matrix = list(itertools.product(SEEDS,[32,128]))
    rng.shuffle(matrix)
    if args.qualify:
        matrix = [(41,32)]
    sha_repo = subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
    manifest = {"commit":sha_repo,"source_status":subprocess.check_output(["git","status","--porcelain",
         "--untracked-files=no"],cwd=ROOT,text=True).strip(),"binary_sha256":bins,"reth":ver.splitlines(),
        "evm2_commit":"66687c18b34d3bdbb899f5eb7605070615c03475","runtime_sha256":RUNTIME,
        "order":args.order,"matrix":matrix,"affinity":sorted(os.sched_getaffinity(0)),"command":sys.argv,
        "platform":platform.platform(),"python":platform.python_version(),
        "cpu_model":next(x.split(":",1)[1].strip() for x in Path("/proc/cpuinfo").read_text().splitlines() if x.startswith("model name")),
        "cpu_quota":Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
        "memory_limit":Path("/sys/fs/cgroup/memory.max").read_text().strip(),"status":"started"}
    mpath = args.out/"manifest.json"
    mpath.write_text(json.dumps(manifest,indent=2)+"\n")
    with (args.out/"observations.jsonl").open("w") as output:
        for seed,size in matrix:
            with tempfile.TemporaryDirectory(prefix="clob-dsr2-bal-") as path:
                tmp = Path(path)
                trace,plan,expected,setup,measured = fixture(seed,size,contract,args.native,tmp)
                observation = {"seed":seed,"size":size,"trace_sha256":sha(compact(trace)),"setup_count":len(setup),
                    "setup_signed_sha256":sha(compact(setup)),"measured_signed_sha256":sha(compact(measured)),
                    "native_counts":expected["counts"],"native_state_sha256":expected["state_sha256"],
                    "native_receipts_sha256":expected["receipts_sha256"],"core":{},"nodes":[]}
                modes = ["on","off"]
                rng.shuffle(modes)
                for mode in modes:
                    observation["core"][mode]=core_run(args,tmp,trace,plan,expected,mode)
                forks = ["osaka","amsterdam"]
                rng.shuffle(forks)
                for fork in forks:
                    store = args.out/f"{seed}-{size}-{fork}.json.gz"
                    observation["nodes"].append(full_node(args,fork,tmp,trace,plan,expected,setup,measured,store,rng))
                hashes = [r["verified"]["ordered_status_fills_sha256"] for n in observation["nodes"]
                          for row in n["rows"] for r in row["receivers"].values()]
                require(len(set(hashes))==1,"cross-fork receipts")
                output.write(json.dumps(observation,separators=(",",":"))+"\n")
                output.flush()
    manifest["status"]="complete"
    mpath.write_text(json.dumps(manifest,indent=2)+"\n")


if __name__=="__main__":
    main()
