"""Generate v2 pilot inputs; costs and canonicalization are outside timing."""
import argparse
from collections import deque
import json
import random
from pathlib import Path

SCENARIOS = {
    "uniform": (64, 0, 0),
    "hot": (64, 90, 0),
    "shared": (64, 0, 50),
    "small-block": (16, 0, 0),
    "large-block": (256, 0, 0),
}
SEEDS = [41, 43, 47, 53, 59, 61]
COMMANDS = 1536


def make_trace(scenario, seed):
    rng = random.Random(seed)
    size, hot_percent, shared_percent = SCENARIOS[scenario]
    markets = 4
    funding = [{"owner": i, "base": 350, "quote": 6000} for i in range(36)]
    cancellable = [deque() for _ in range(markets)]
    next_id = 0

    def place(m, owner, side, price, quantity, tif):
        nonlocal next_id
        next_id += 1
        fields = dict(id=next_id, owner=owner, side=side, price=price, quantity=quantity, tif=tif)
        return {"market": m, "command": {"Place": fields}}

    initial = []
    for m in range(markets):
        for i in range(16):
            owner = 8*m + i % 8
            initial.append(place(m, owner, "Buy", 1, 1, "Gtc"))
            cancellable[m].append((next_id, owner))
        for i in range(8):
            initial.append(place(m, 8*m+i, "Sell", 100+i%3, 3, "Gtc"))

    batches = []
    for _ in range(COMMANDS//size):
        batch = []
        new_cancels = []
        for _ in range(size):
            m = (0 if rng.randrange(100) < hot_percent else rng.randrange(1, markets)) if hot_percent else rng.randrange(markets)
            owner = rng.randrange(32,36) if rng.randrange(100) < shared_percent else 8*m + rng.randrange(8)
            roll = rng.randrange(100)
            if roll < 19 and cancellable[m]:
                order_id, original_owner = cancellable[m].popleft()
                c = {"market": m, "command": {"Cancel": {"id": order_id, "owner": original_owner}}}
            elif roll < 41:
                c = place(m, owner, "Buy", 1, 1, "Gtc")
                new_cancels.append((m, next_id, owner))
            elif roll < 70:
                c = place(m, owner, "Sell", rng.randrange(100,103), rng.randrange(1,5), "Gtc")
            else:
                c = place(m, owner, "Buy", rng.randrange(100,104), rng.randrange(1,5), "Ioc")
            batch.append(c)
        for m, order_id, owner in new_cancels:
            cancellable[m].append((order_id,owner))
        batches.append(batch)
    return dict(version=2, markets=markets, seed=seed, funding=funding, initial=initial, batches=batches)


def write_trace(path, scenario, seed):
    path.write_text(json.dumps(make_trace(scenario,seed), separators=(",", ":")) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("scenario",choices=SCENARIOS)
    p.add_argument("seed",type=int)
    p.add_argument("output",type=Path)
    args = p.parse_args()
    write_trace(args.output,args.scenario,args.seed)
