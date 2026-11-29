"""Prepare independently checkable filled batches for the local consensus A/B panel."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "independent"))
from oracle import Model, digest, encode, place, tag


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def u64(number):
    return number.to_bytes(8, "big")


def prepare(directory, seed, heights, batch_size):
    if not 1 <= heights <= 10_000 or not 2 <= batch_size <= 4096 or batch_size % 2:
        raise ValueError("Require 1–10000 heights and an even batch size of 2–4096")
    directory.mkdir(parents=True, exist_ok=False)
    body_dir = directory / "bodies"
    body_dir.mkdir()
    rng = random.Random(seed)
    funding = [dict(owner=i, base=50_000_000, quote=5_000_000_000) for i in range(16)]
    model = Model(funding, 4)
    hashes = []
    rows = [dict(height=0, state_root=digest(model.snapshot(2)), receipts_root=digest([]), fills=0)]
    position = 0
    for h in range(1, heights + 1):
        body, receipts = [], []
        for _ in range(batch_size // 2):
            market = rng.randrange(4)
            maker, taker = rng.sample(range(16), 2)
            price, lots = rng.randrange(5, 51), rng.randrange(1, 5)
            sides = ("Buy", "Sell") if rng.getrandbits(1) else ("Sell", "Buy")
            for who, side, tif in zip((maker, taker), sides, ("Gtc", "Ioc")):
                cmd = place(position + 1, who, side, price, lots, tif)
                body.append(tag(market, cmd))
                receipts.append(dict(market=market, receipt=dict(
                    position=position, id=position + 1, outcome=model.execute(market, cmd))))
                position += 1
        raw = encode(body)
        (body_dir / f"{h}.json").write_bytes(raw)
        hashes.append(sha(raw))
        fills = sum(len(r["receipt"]["outcome"]["Placed"]["fills"]) for r in receipts)
        if fills != batch_size // 2:
            raise ValueError("Generated workload lost an intended fill")
        rows.append(dict(height=h,state_root=digest(model.snapshot(2)),receipts_root=digest(receipts),fills=fills))
    manifest = encode(dict(version=1, markets=4, funding=funding, initial=[], payload_sha256=hashes))
    (directory / "manifest.json").write_bytes(manifest)
    chain = hashlib.sha256(manifest).digest()
    rows[0]["block_id"] = sha(b"clob-rs/genesis/1\0" + chain)
    for h in range(1, heights + 13):
        if h > heights:
            rows.append(dict(height=h,state_root=rows[-1]["state_root"],receipts_root=digest([]),fills=0))
        body_hash = hashes[h-1] if h <= heights else sha(b"[]")
        anchor = b"\x00"
        if h >= 3:
            prior = rows[h-3]
            anchor = b"\x01" + u64(h-3) + b"".join(bytes.fromhex(prior[k])
                for k in ("block_id","state_root","receipts_root"))
        rows[h]["block_id"] = sha(b"clob-rs/block/1\0" + chain + u64(h)
            + bytes.fromhex(rows[h-1]["block_id"]) + bytes.fromhex(body_hash) + anchor)
    (directory/"oracle.json").write_bytes(encode(rows))
    (directory/"config.json").write_bytes(encode(dict(seed=seed, heights=heights, batch_size=batch_size,
        manifest_sha256=sha(manifest), oracle_sha256=sha(encode(rows)))))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("output",type=Path)
    ap.add_argument("--seed",type=int,required=True)
    ap.add_argument("--heights",type=int,required=True)
    ap.add_argument("--batch-size",type=int,required=True)
    args=ap.parse_args()
    prepare(args.output,args.seed,args.heights,args.batch_size)
