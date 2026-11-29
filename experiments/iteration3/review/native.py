"""Reconstruct held sensitivity inputs, then check every native state and receipt root."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

BASE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE/"consensus"/"native-evaluator"))
from check import expect_block, load, new

sys.path.insert(0, str(BASE/"consensus"))
from verify_delayed import expected_chain

sys.path.insert(0, str(BASE/"iteration2"/"pipeline"))
from workload import prepare

SEEDS = (809, 811, 821)
SIZES = (32, 256, 1024)
HEIGHTS = 144


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def check_input(lib, directory):
    manifest = json.loads((directory/"manifest.json").read_bytes())
    cfg = json.loads((directory/"config.json").read_bytes())
    chain = expected_chain(directory, HEIGHTS+12, body_directory="bodies")
    offered = json.loads((directory/"oracle.json").read_bytes())
    if len(chain) != len(offered):
        raise ValueError("different prepared/independent chain extent")
    for expected, prepared in zip(chain, offered):
        if any(expected[k] != prepared[k] for k in ("height","block_id","state_root","receipts_root","fills")):
            raise ValueError(("mismatched reference chain", expected["height"]))
    handle, state, receipts = new(lib, manifest)
    if not handle or (state.hex(),receipts.hex()) != (chain[0]["state_root"],chain[0]["receipts_root"]):
        raise ValueError("native genesis differs")
    try:
        for row in chain[1:]:
            h = row["height"]
            raw = (directory/"bodies"/f"{h}.json").read_bytes() if h<=HEIGHTS else b"[]"
            if lib.clob_eval_validate(manifest["markets"], raw, len(raw)) != 0:
                raise ValueError(("unexpected native rejection", h))
            expect_block(lib, handle, raw, (bytes.fromhex(row["state_root"]),
                                            bytes.fromhex(row["receipts_root"]),row["fills"]))
        expect_block(lib, handle, b"[]", None)
    finally:
        lib.clob_eval_free(handle)
    return dict(**cfg, total_commands=sum(r["commands"] for r in chain), total_fills=sum(r["fills"] for r in chain),
                tail_blocks_checked=12, final_state=chain[HEIGHTS]["state_root"],
                final_receipts=chain[HEIGHTS]["receipts_root"], final_block=chain[HEIGHTS]["block_id"])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("library",type=Path)
    p.add_argument("fresh_inputs",type=Path)
    p.add_argument("report",type=Path)
    a=p.parse_args()
    a.fresh_inputs.mkdir(parents=True,exist_ok=False)
    lib=load(a.library)
    report={"source":subprocess.check_output(["git","rev-parse","HEAD"],cwd=BASE,text=True).strip(),
            "native_library_sha256":sha(a.library.read_bytes()),"cases":[],"status":"incomplete"}
    with a.report.open("x") as out:
        try:
            for n in SIZES:
                for seed in (*SEEDS, 827) if n in (32, 1024) else SEEDS:
                    directory=a.fresh_inputs/f"{seed}-{HEIGHTS}-{n}"
                    prepare(directory,seed,HEIGHTS,n)
                    report["cases"].append(check_input(lib,directory))
            report["status"]="complete"
        except Exception as e:
            report["error"]=repr(e)
            raise
        finally:
            json.dump(report,out,indent=2)
            out.write("\n")
if __name__=="__main__":
    main()
