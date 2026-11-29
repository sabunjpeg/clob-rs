"""Independent executable spot-exchange specification for small differential fixtures.

Keeps total (free + pledged) wealth, deriving collateral from all live orders.
Uses a list sorted at match time. The implementation under test is not imported.
"""
from hashlib import sha256
from pathlib import Path
import argparse
import json
import random

MAX = (1 << 64) - 1

def encode(obj):
    return json.dumps(obj, separators=(",", ":")).encode()

def digest(obj):
    return sha256(encode(obj)).hexdigest()

def place(id_, owner, side, price, qty, tif="Gtc"):
    return {"Place": dict(id=id_, owner=owner, side=side, price=price, quantity=qty, tif=tif)}

def cancel(id_, owner):
    return {"Cancel": dict(id=id_, owner=owner)}

def tag(market, command):
    return dict(market=market, command=command)

class Model:
    def __init__(self, funding, markets):
        self.totals = {row["owner"]: [row["base"], row["quote"]] for row in funding}
        self.supply = [sum(pair[k] for pair in self.totals.values()) for k in (0, 1)]
        self.orders = [{} for _ in range(markets)]
        self.seq = [0] * markets
        self.used = set()

    def holds(self, who):
        buys = sells = 0
        for book in self.orders:
            for item in book.values():
                if item["owner"] == who:
                    if item["side"] == "Sell":
                        sells += item["remaining"]
                    else:
                        buys += item["price"] * item["remaining"]
        return [sells, buys]

    def execute(self, m, cmd):
        book = self.orders[m]
        if "Cancel" in cmd:
            x = cmd["Cancel"]
            order = book.get(x["id"])
            if order is None:
                return {"Rejected": "UnknownOrder"}
            if order["owner"] != x["owner"]:
                return {"Rejected": "Unauthorized"}
            del book[x["id"]]
            return "Cancelled"
        x = cmd["Place"]
        id_, who, price, qty = [x[k] for k in ["id","owner","price","quantity"]]
        if who not in self.totals: return {"Rejected": "UnknownAccount"}
        if id_ in self.used: return {"Rejected": "DuplicateId"}
        if not price: return {"Rejected": "InvalidPrice"}
        if not qty: return {"Rejected": "InvalidQuantity"}
        buy = x["side"] == "Buy"
        obligation = qty * price if buy else qty
        if obligation > MAX: return {"Rejected": "Overflow"}
        if self.totals[who][int(buy)] - self.holds(who)[int(buy)] < obligation:
            return {"Rejected": "InsufficientFunds"}
        candidates = [order for order in book.values() if order["side"] != x["side"]
                      and (order["price"] <= price if buy else order["price"] >= price)]
        candidates.sort(key=lambda o: ((1 if buy else -1)*o["price"], o["sequence"]))
        remaining = qty
        fills = []
        for maker in candidates:
            if not remaining: break
            if maker["owner"] == who: return {"Rejected": "SelfTrade"}
            quantity = min(remaining, maker["remaining"])
            fills.append(dict(maker=maker["id"],price=maker["price"],quantity=quantity))
            remaining -= quantity
        rested = remaining if x["tif"] == "Gtc" else 0
        if rested and self.seq[m] == MAX: return {"Rejected": "Overflow"}
        for fill in fills:
            maker = book[fill["maker"]]
            seller, buyer = (maker["owner"],who) if buy else (who,maker["owner"])
            lot = fill["quantity"]
            cost = fill["price"] * lot
            self.totals[seller][0] -= lot
            self.totals[buyer][0] += lot
            self.totals[buyer][1] -= cost
            self.totals[seller][1] += cost
            maker["remaining"] -= lot
            if maker["remaining"] == 0:
                del book[maker["id"]]
        if rested:
            book[id_] = dict(id=id_,owner=who,side=x["side"],price=price,remaining=rested,sequence=self.seq[m])
            self.seq[m] += 1
        self.used.add(id_)
        return {"Placed": dict(fills=fills, rested=rested, expired=remaining-rested)}

    def snapshot(self, v):
        accounts = {}
        for who, total in sorted(self.totals.items()):
            reserved = self.holds(who)
            accounts[str(who)] = {k: dict(available=total[i]-reserved[i],reserved=reserved[i])
                                  for i,k in enumerate(["base","quote"])}
        books = [dict(next_sequence=self.seq[i],orders=[b[k] for k in sorted(b)])
                 for i,b in enumerate(self.orders)]
        if v == 1:
            return dict(version=1,market=1,base_asset=1,quote_asset=2,base_units_per_lot=1,
                        quote_units_per_tick_lot=1,supply=self.supply,next_sequence=self.seq[0],
                        accounts=accounts,orders=books[0]["orders"],used_ids=sorted(self.used))
        return dict(version=2,supply=self.supply,accounts=accounts,books=books,used_ids=sorted(self.used))

def run(funding, markets, initial, batches, version):
    model = Model(funding, markets)
    receipts = []
    for row in initial:
        model.execute(row["market"],row["command"])
    genesis = digest(model.snapshot(version))
    for batch in batches:
        for row in sorted(batch, key=lambda v: "Cancel" not in v["command"]):
            m,c = row["market"],row["command"]
            id_ = next(iter(c.values()))["id"]
            receipt = dict(position=len(receipts), id=id_, outcome=model.execute(m,c))
            receipts.append(dict(market=m,receipt=receipt) if version == 2 else receipt)
    return genesis,model.snapshot(version),receipts

def fixture(version, seed):
    # market 0 and 1 share maker 1's spendable balance, including just-earned quote.
    funding = [dict(owner=o,base=b,quote=q) for o,b,q in [(0,0,0),(1,5,0),(2,5,20),(3,2,20),(4,0,100),(5,3,80)]]
    markets = 1 if version == 1 else 3
    a, b, c = 0, 1 % markets, 2 % markets
    batches = [
        [tag(a,place(0,1,"Sell",5,2)), tag(a,place(MAX,2,"Sell",5,2)),
         tag(a,place(1,3,"Sell",6,2)), tag(a,place(28,5,"Sell",8,2))],
        [tag(b,place(20,1,"Buy",5,1)), tag(a,place(30,2,"Buy",6,3,"Ioc")),
         tag(a,place(31,4,"Buy",8,1,"Ioc")),tag(b,place(32,1,"Buy",5,1)),
         tag(c,place(0,8,"Sell",0,0)),tag(c,place(0,5,"Sell",0,0)),
         tag(c,place(88,0,"Buy",MAX,2)),tag(c,place(88,0,"Buy",0,0)),
         tag(c,place(88,0,"Buy",1,0))],
        [tag(a,place(33,4,"Buy",6,5,"Ioc")), tag(b,cancel(0,1)),
         tag(a,cancel(MAX,3)),tag(c,cancel(991,99)), tag(b,place(34,4,"Buy",10,3)),
         tag(c,place(35,4,"Buy",8,7)),tag(a,place(0,1,"Sell",99,2))],
        [tag(b,cancel(34,4)),tag(c,place(35,4,"Buy",8,4)),tag(b,place(36,5,"Sell",3,1,"Ioc")),
         tag(c,place(36,1,"Buy",1,1))],
    ]
    rng = random.Random(seed)
    for k in range(50):
        batch = []
        for j in range(7):
            who = rng.choice(range(8))
            id_ = rng.randrange(60) if j%3 else 1000+k*7+j
            side = rng.choice(("Buy","Sell"))
            command = (cancel(id_,who) if rng.randrange(4)==0 else
                       place(id_,who,side,rng.choice([0,1,4,6,10,MAX]),rng.choice([0,1,2,3,MAX]),
                             rng.choice(["Gtc","Ioc"])))
            batch.append(tag(rng.randrange(markets),command))
        batches.append(batch)
    if version == 1:
        batches = [sorted(batch, key=lambda row:"Cancel" not in row["command"]) for batch in batches]
    initial = []
    initial_hash,state,receipts=run(funding,markets,initial,batches,version)
    if version==1:
        trace=dict(version=1,policy="stable-cancels-first/v1",seed=seed,funding=funding,initial_orders=[],
                   initial_state_sha256=initial_hash,batches=[[r["command"] for r in batch] for batch in batches])
    else:
        trace=dict(version=2,markets=markets,seed=seed,funding=funding,batches=batches)
    return trace,{"state":state,"receipts":receipts}

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("out",type=Path)
    args=parser.parse_args()
    args.out.mkdir(exist_ok=True)
    for version in (1,2):
        for seed in (241,9907,95811):
            trace,expected=fixture(version,seed)
            for postfix,data in (("input",trace),("expected",expected)):
                path=args.out/f"v{version}-{seed}-{postfix}.json"
                path.write_bytes(encode(data))
            print(version,seed,len(expected["receipts"]),digest(trace),digest(expected["state"]),digest(expected["receipts"]))
