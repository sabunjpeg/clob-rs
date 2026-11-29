"""Exercise the exported C ABI against the independent v2 accounting model."""
import argparse
import ctypes as ct
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "independent"))
from oracle import Model, digest, encode, fixture

ROOTLEN = 32
EMPTY = hashlib.sha256(b"[]").digest()


def load(path):
    lib = ct.CDLL(str(path.resolve()))
    ptr = ct.c_void_p
    span = [ct.c_char_p, ct.c_size_t]
    lib.clob_eval_new.argtypes = [*span, ptr, ptr]
    lib.clob_eval_new.restype = ptr
    lib.clob_eval_validate.argtypes = [ct.c_uint64, *span]
    lib.clob_eval_validate.restype = ct.c_int32
    lib.clob_eval_block.argtypes = [ptr, *span, ptr, ptr, ct.POINTER(ct.c_uint64)]
    lib.clob_eval_block.restype = ct.c_int32
    lib.clob_eval_free.argtypes = [ptr]
    lib.clob_eval_free.restype = None
    return lib


def sentinels():
    return (ct.c_uint8 * ROOTLEN)(*[165]*ROOTLEN), (ct.c_uint8 * ROOTLEN)(*[90]*ROOTLEN)


def new(lib, manifest):
    raw = encode(manifest)
    state, receipts = sentinels()
    handle = lib.clob_eval_new(raw, len(raw), state, receipts)
    return handle, bytes(state), bytes(receipts)


def expect_block(lib, handle, raw, expected):
    a,b = sentinels()
    fillout = ct.c_uint64(121)
    code = lib.clob_eval_block(handle, raw, len(raw), a, b, ct.byref(fillout))
    actual = bytes(a), bytes(b), fillout.value
    if expected is None:
        x,y = sentinels()
        if code == 0 or actual != (bytes(x), bytes(y), 121):
            raise ValueError("bad call changed its output")
    elif code or actual != expected:
        raise ValueError(("block commitment mismatch", code, actual, expected))


def check_seed(lib, seed, initial):
    trace, _ = fixture(2, seed)
    # Keep the original batches and add two valid funded opening orders when requested.
    init = trace["batches"][0][:2] if initial else []
    batches = trace["batches"][1:] if initial else trace["batches"]
    bodies = [encode(batch) for batch in batches]
    manifest = dict(version=1,markets=trace["markets"],funding=trace["funding"],initial=init,
                    payload_sha256=[hashlib.sha256(b).hexdigest() for b in bodies])
    model = Model(trace["funding"],trace["markets"])
    for entry in init:
        model.execute(entry["market"],entry["command"])
    handle, first, empty = new(lib, manifest)
    if not handle or first != bytes.fromhex(digest(model.snapshot(2))) or empty != EMPTY:
        raise ValueError("unexpected genesis")
    position = 0
    fill_count = 0
    per_height = []
    try:
        for raw,batch in zip(bodies,batches):
            if lib.clob_eval_validate(trace["markets"], raw, len(raw)) != 0:
                raise ValueError("expected envelope admission")
            # A valid but wrong body cannot advance the bound height.
            expect_block(lib,handle,b"[]",None)
            rows=[]
            fills=0
            for entry in sorted(batch, key=lambda r: "Place" in r["command"]):
                command=entry["command"]
                result=model.execute(entry["market"], command)
                if isinstance(result,dict) and "Placed" in result:
                    fills+=len(result["Placed"]["fills"])
                rows.append(dict(market=entry["market"], receipt=dict(
                    position=position,id=next(iter(command.values()))["id"],outcome=result)))
                position+=1
            state, receipts = bytes.fromhex(digest(model.snapshot(2))), bytes.fromhex(digest(rows))
            expect_block(lib,handle,raw,(state,receipts,fills))
            per_height.append([state.hex(),receipts.hex(),fills])
            fill_count += fills
        # Trailing bodies are literal empty heartbeats; replays can advance through exactly 12.
        expect_block(lib, handle,b"[ ]",None)
        for _ in range(12):
            expect_block(lib,handle,b"[]",(state,EMPTY,0))
        expect_block(lib,handle,b"[]",None)
    finally:
        lib.clob_eval_free(handle)
    return dict(seed=seed,genesis_orders=len(init),genesis_state=first.hex(),heights=len(per_height),
                per_height_sha256=digest(per_height),commands=position,fills=fill_count,
                heartbeat_checks=12)


def admission(lib):
    valid = {"market":0,"command":{"Cancel":{"id":0,"owner":1}}}
    bad = [b"{}", b"[", encode([dict(valid,unknown=7)]), encode([dict(valid,market=1)]),
           b'[{"market":0,"command":{"Cancel":{"id":1,"owner":1,"x":0}}}]',
           b'[{"market":0,"command":{"Cancel":{"id":true,"owner":1}}}]',
           b'[{"market":0,"market":0,"command":{"Cancel":{"id":0,"owner":1}}}]',
           encode([valid] * 4097), b" "*(4*1024*1024)+b"[]"]
    for raw in bad:
        if lib.clob_eval_validate(1,raw,len(raw)) == 0:
            raise ValueError("accepted malformed or out-of-range body")
    for markets in (0,65):
        if lib.clob_eval_validate(markets,b"[]",2)==0:
            raise ValueError("accepted invalid number of books")
    maximum=encode([valid]*4096)
    assert lib.clob_eval_validate(64,maximum,len(maximum))==0
    assert lib.clob_eval_validate(1,None,100)!=0
    base=dict(version=1,markets=1,funding=[],initial=[],payload_sha256=[])
    cases=[dict(base,version=2), dict(base,markets=65), dict(base,initial=[valid]),
           dict(base,funding=[dict(owner=1,base=1,quote=1)]*2),dict(base,unknown=1),
           dict(base,payload_sha256=["AA"*32]),dict(base,payload_sha256=["aa"*32]*10001)]
    for manifest in cases:
        handle,state,receipts=new(lib,manifest)
        a,b=sentinels()
        if handle or (state,receipts)!=(bytes(a),bytes(b)):
            raise ValueError("invalid manifest accepted or output changed")
    return dict(bad_bodies=len(bad),bad_market_counts=2,bad_manifests=len(cases),max_valid_commands=4096)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("library",type=Path)
    p.add_argument("output",type=Path)
    args=p.parse_args()
    lib=load(args.library)
    report=dict(source_sha=subprocess.check_output(["git","rev-parse","HEAD"],cwd=HERE,text=True).strip(),
                library_sha256=hashlib.sha256(args.library.read_bytes()).hexdigest(),
                reference_sha256=hashlib.sha256((HERE.parents[1]/"independent/oracle.py").read_bytes()).hexdigest(),
                cases=[])
    with args.output.open("x") as out:
        try:
            report["admission"]=admission(lib)
            for i,seed in enumerate((241,9907,95811)):
                report["cases"].append(check_seed(lib,seed,initial=(i==1)))
            report["status"]="complete"
        except Exception as exc:
            report.update(status="failed",error=repr(exc))
            raise
        finally:
            json.dump(report,out,indent=2)
            out.write("\n")


if __name__=="__main__":
    main()
