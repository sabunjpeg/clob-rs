"""Shared v2 ABI codec for sequential and parallel EVM correctness checks."""
from itertools import chain

REJECTED = ["UnknownAccount", "DuplicateId", "InvalidPrice", "InvalidQuantity", "Overflow",
            "InsufficientFunds", "SelfTrade", "UnknownOrder", "Unauthorized"]


def require(test, message):
    if not test:
        raise ValueError(message)


def uint64(v):
    # bool subclasses int in Python. Rust serde rejects JSON booleans at numeric fields.
    return type(v) is int and 0 <= v < 2**64


def ordered(trace):
    return [sorted(batch, key=lambda entry: "Place" in entry["command"]) for batch in trace["batches"]]


def fields(entry):
    name, args = next(iter(entry["command"].items()))
    require(len(entry["command"]) == 1 and name in ("Cancel", "Place"), "invalid command")
    return name, args


def domains(trace):
    owners = sorted(f["owner"] for f in trace["funding"])
    ids = sorted({fields(i)[1]["id"] for i in chain(trace.get("initial", []), *trace["batches"])})
    return owners, ids


def prepare(trace, contract):
    require(uint64(trace["version"]) and trace["version"] == 2 and uint64(trace["seed"])
            and uint64(trace["markets"]) and trace["markets"] > 0 and trace["batches"] and all(trace["batches"]),
            "invalid v2 header or batches")
    def call(sig, *args):
        require(all(uint64(v) for v in args), "invalid uint64 argument")
        return contract["hashes"][sig] + "".join(int(v).to_bytes(32, "big").hex() for v in args)

    def command(entry):
        market = entry["market"]
        require(0 <= market < trace["markets"], "invalid market index")
        name, f = fields(entry)
        if name == "Cancel":
            return call("cancel(uint64,uint64,uint64)", market, f["id"], f["owner"])
        require(f["side"] in ("Buy", "Sell") and f["tif"] in ("Gtc", "Ioc"), "invalid side/tif")
        return call("place(uint64,uint64,uint64,bool,uint64,uint64,bool)", market, f["id"], f["owner"],
                    int(f["side"] == "Buy"), f["price"], f["quantity"], int(f["tif"] == "Gtc"))

    owners, ids = domains(trace)
    setup = [call("fund(uint64,uint64,uint64)", f["owner"], f["base"], f["quote"]) for f in trace["funding"]]
    setup.extend(command(entry) for entry in trace.get("initial", []))
    queries = [call("baseSupply()"), call("quoteSupply()")]
    queries.extend(call("nextSequence(uint64)", m) for m in range(trace["markets"]))
    queries.extend(call("balances(uint64)", owner) for owner in owners)
    queries.extend(call(sig, id_) for id_ in ids for sig in ["used(uint64)", "orders(uint64)"])
    return {
        "creation": contract["bin"], "runtime": contract["bin-runtime"], "setup": setup,
        "batches": [[command(entry) for entry in batch] for batch in ordered(trace)], "queries": queries,
    }


def words(data, count):
    require(len(data) == count * 64, "wrong ABI word count")
    result = [int(data[i:i+64], 16) for i in range(0, len(data), 64)]
    require(all(x < 2**64 for x in result), "ABI word exceeds v2 integer range")
    return result


def snapshot(trace, rows):
    rows = iter(rows)
    def getter(n):
        row = next(rows)
        require(row["ok"] and not row["logs"], "failed getter or unexpected event")
        return words(row["output"], n)
    supply = getter(1) + getter(1)
    books = [{"next_sequence": getter(1)[0], "orders": []} for _ in range(trace["markets"])]
    accounts = {}
    owners, ids = domains(trace)
    for owner in owners:
        ba, br, qa, qr, exists = getter(5)
        require(exists == 1, "missing genesis account")
        accounts[str(owner)] = {"base": {"available": ba, "reserved": br},
                                "quote": {"available": qa, "reserved": qr}}
    used_ids = []
    for id_ in ids:
        [used] = getter(1)
        require(used in (0, 1), "invalid used flag")
        if used:
            used_ids.append(id_)
        owner, price, remaining, sequence, buy, market = getter(6)
        if remaining:
            require(buy in (0, 1) and market < len(books), "invalid resting order")
            books[market]["orders"].append({"id": id_, "owner": owner, "side": "Buy" if buy else "Sell",
                                            "price": price, "remaining": remaining, "sequence": sequence})
    require(next(rows, None) is None, "extra getter return data")
    return {"version": 2, "supply": supply, "accounts": accounts, "books": books, "used_ids": used_ids}


def receipts(trace, rows):
    result = []
    for position, (entry, row) in enumerate(zip(chain.from_iterable(ordered(trace)), rows, strict=True)):
        name, f = fields(entry)
        id_ = f["id"]
        if not row["ok"]:
            require(not row["logs"] and row["output"].startswith("f73a052c"), "non-business revert")
            [reason] = words(row["output"][8:], 1)
            require(reason < len(REJECTED), "unknown rejection")
            outcome = {"Rejected": REJECTED[reason]}
        elif name == "Cancel":
            require(words(row["output"], 1) == [id_] and not row["logs"], "cancel id/log mismatch")
            outcome = "Cancelled"
        else:
            echo, rested, expired = words(row["output"], 3)
            require(echo == id_, "wrong placement echo")
            fills = [dict(zip(("maker", "price", "quantity"), words(log, 3), strict=True)) for log in row["logs"]]
            outcome = {"Placed": {"fills": fills, "rested": rested, "expired": expired}}
        result.append({"market": entry["market"], "receipt": {"position": position, "id": id_, "outcome": outcome}})
    return result
