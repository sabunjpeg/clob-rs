"""Check the native and deployed Solidity v2 state at every independent fixture batch."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from oracle import Model, digest, encode, fixture


def sha_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_seed(seed, adapter, contract, vm, native, tmp, report):
    trace, expected = fixture(2, seed)
    prepared = adapter.prepare(trace, contract)
    groups = [{"calls": prepared["setup"], "query": False},
              {"calls": prepared["queries"], "query": True}]
    for batch in prepared["batches"]:
        groups.extend([{"calls": batch, "query": False},
                       {"calls": prepared["queries"], "query": True}])
    input_file = tmp / "input.json"
    input_file.write_bytes(encode({"creation": prepared["creation"], "runtime": prepared["runtime"], "groups": groups}))
    outputs = [json.loads(line) for line in subprocess.check_output([vm,input_file]).splitlines()]
    if len(groups) != len(outputs) or any(len(r) != len(g["calls"]) for g,r in zip(groups,outputs)):
        raise ValueError("missing EVM calls or batches")
    if not all(r["ok"] for r in outputs[0]):
        raise ValueError("genesis rejected")
    model = Model(trace["funding"], trace["markets"])
    assert adapter.snapshot(trace, outputs[1]) == model.snapshot(2)
    all_rows = []
    row = {"seed": seed, "trace_sha256": digest(trace), "prefixes": []}
    report["cases"].append(row)
    consumed = 0
    for index,batch in enumerate(trace["batches"]):
        for item in sorted(batch,key=lambda e:"Place" in e["command"]):
            model.execute(item["market"],item["command"])
        consumed += len(batch)
        prefix = {**trace, "batches": trace["batches"][:index+1]}
        input_file.write_bytes(encode(prefix))
        nr = json.loads(subprocess.check_output([native,"replay",input_file,"seq","1"]))
        sr = adapter.snapshot(trace,outputs[3+index*2])
        all_rows.extend(outputs[2+index*2])
        receipts = adapter.receipts(prefix,all_rows)
        oracle_state = model.snapshot(2)
        oracle_receipts = expected["receipts"][:consumed]
        if sr != oracle_state or nr["state"] != oracle_state:
            raise ValueError(f"state mismatch at seed {seed} batch {index}")
        if receipts != oracle_receipts or nr["receipts"] != oracle_receipts:
            raise ValueError(f"receipt mismatch at seed {seed} batch {index}")
        row["prefixes"].append({"through_batch":index+1,"commands":consumed,
                                "state_sha256":digest(oracle_state),"receipts_sha256":digest(oracle_receipts)})


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("evm_checkout",type=Path)
    p.add_argument("native_checkout",type=Path)
    p.add_argument("result",type=Path)
    args=p.parse_args()
    evm=args.evm_checkout.resolve()
    nroot=args.native_checkout.resolve()
    vm=evm/"target/evm-build/release/examples/market_replay"
    native=nroot/"experiments/scheduling/target/release/clob-schedule"
    compiled=evm/"target/evm-tools/v2/compiled.json"
    sol=evm/"target/evm-tools/v2/ExchangeV2.sol"
    sys.path.insert(0,str(evm/"experiments/evm/markets"))
    import adapter
    compiled_json=json.loads(compiled.read_text())
    compiler=evm/"target/evm-tools/solar-x86_64-unknown-linux-gnu/solar"
    regenerated=json.loads(subprocess.check_output([compiler,"-j","1","--evm-version","cancun","-O","gas",
            "--emit","abi,bin,bin-runtime,hashes","target/evm-tools/v2/ExchangeV2.sol"],cwd=evm))
    if regenerated != compiled_json:
        raise ValueError("recompiled ABI, bytecode or selectors differ")
    contract=next(v for name,v in compiled_json["contracts"].items() if name.endswith(":ExchangeV2"))
    report={"status":"running","cases":[],"evm_revision":subprocess.check_output(["git","-C",evm,"rev-parse","HEAD"],text=True).strip(),
            "native_revision":subprocess.check_output(["git","-C",nroot,"rev-parse","HEAD"],text=True).strip(),
            "vm_binary_sha256":sha_file(vm),"native_binary_sha256":sha_file(native),"solidity_sha256":sha_file(sol),
            "runtime_sha256":hashlib.sha256(bytes.fromhex(contract["bin-runtime"])).hexdigest(),
            "model_sha256":sha_file(Path(__file__).with_name("oracle.py")),
            "solar_binary_sha256":sha_file(compiler),"recompiled_artifact_matches":True}
    with args.result.open("x") as out, tempfile.TemporaryDirectory() as tmp:
        try:
            source,_ = fixture(2,241)
            source["batches"][0][0]["command"]["Place"]["id"] = True
            malformed = Path(tmp)/"boolean-id.json"
            malformed.write_bytes(encode(source))
            rejected = subprocess.run([native,"replay",malformed,"seq","1"],capture_output=True).returncode != 0
            if not rejected:
                raise ValueError("native admitted a boolean order ID")
            try:
                adapter.prepare(source,contract)
            except ValueError:
                report["boolean_order_id_rejected_by_both"] = True
            else:
                raise ValueError("EVM adapter admitted a boolean order ID")
            for seed in (241,9907,95811):
                check_seed(seed,adapter,contract,vm,native,Path(tmp),report)
            report["status"]="complete"
        except Exception as err:
            report.update(status="failed",error=repr(err))
            raise
        finally:
            json.dump(report,out,indent=2)
            out.write("\n")


if __name__=="__main__":
    main()
