"""Read the actual Monad file-ledger RLP, its hashes and the D=3 commitment chain independently."""
import argparse
import base64
import gzip
import hashlib
import json
from pathlib import Path
from blake3 import blake3
from eth_account import Account
import rlp


def require(ok, message):
    if not ok:
        raise ValueError(message)


def wire(value):
    return json.dumps(value, separators=(",", ":")).encode()


def h(value):
    return hashlib.sha256(value).digest()


def unhex(value):
    return bytes.fromhex(value.removeprefix("0x"))


def num(value):
    return int.from_bytes(value,"big")


def check(archive):
    raw = json.loads(gzip.decompress(archive.read_bytes()))
    m, report, files = raw["manifest"],raw["report"],raw["files"]
    headers, bodies = {}, {}
    for path, record in files.items():
        if "target" in record:
            continue
        data = base64.b64decode(record["bytes_base64"], validate=True)
        directory, name = path.split("/")
        require(blake3(data).hexdigest() == name, "BLAKE3 filename and RLP bytes")
        tree = rlp.decode(data)
        require(rlp.encode(tree) == data, "noncanonical outer RLP")
        (headers if directory=="headers" else bodies)[bytes.fromhex(name)] = tree
    manifest = h(wire(m))
    genesis = h(b"clob-rs/genesis/1\x00"+manifest)
    rows = report["blocks"]
    require(len(headers)==len(rows)+1 and len(bodies)==len(rows) and len(rows)==len(m["payload_sha256"])+3, "archive coverage")
    body_ids, real_ids = set(), [bytes(32)]
    app_ids, states, receipts = [genesis], [], [h(b"[]")]
    count, signature_addresses = 0, set()
    for height,row in enumerate(rows, 1):
        block = unhex(row["upstream_id"])
        header = headers[block]
        require(len(header)==13 and num(header[0]) == num(header[4]) == height, "round and height")
        require(num(header[1])==1 and num(header[5])==height*10**9, "epoch and timestamp")
        qc, delayed, body_id = header[2], header[7], header[9]
        vote = qc[0]
        require(vote[0]==real_ids[-1] and num(vote[1])==height-1 and unhex(row["upstream_parent"])==real_ids[-1], "QC parent and round")
        body_ids.add(body_id)
        [eth_body] = bodies[body_id]
        [tx_raw],ommers,withdrawals = eth_body
        require(not ommers and not withdrawals and tx_raw[0]==2, "signed body layout")
        tx = rlp.decode(tx_raw[1:])
        require(num(tx[0])==1337 and num(tx[1])==height-1 and tx[5]==bytes([0x42])*20 and num(tx[6])==0, "carrier fields")
        signature_addresses.add(Account.recover_transaction(tx_raw))
        batch = tx[7]
        require(h(batch) == unhex(row["body_sha256"]), "payload digest")
        if height<=len(m["payload_sha256"]):
            require(h(batch).hex()==m["payload_sha256"][height-1] and wire(raw["trace"]["batches"][height-1])==batch, "manifest admission")
        else:
            require(batch==b"[]", "drain body")
        count+=len(json.loads(batch))
        require(count==row["total_commands"], "prefix command count")
        anchor=b"\x00"
        if height<3:
            require(delayed==[], "early delayed result")
        else:
            [witness]=delayed
            target=height-3
            require(num(witness[8])==target and witness[12]==app_ids[target] and witness[5]==receipts[target], "anchor height/id/receipts")
            if target:
                require(witness[3] == states[target-1], "ancestor state root")
            anchor=b"\x01"+target.to_bytes(8,"big")+witness[12]+witness[3]+witness[5]
        app=h(b"clob-rs/block/1\x00"+manifest+height.to_bytes(8,"big")+app_ids[-1]+h(batch)+anchor)
        require(app==unhex(row["application_id"])==unhex(row["result"]["extraData"]), "normalized header identity")
        real_ids.append(block);app_ids.append(app)
        states.append(unhex(row["result"]["stateRoot"]));receipts.append(unhex(row["result"]["receiptsRoot"]))
    require(len(signature_addresses)==1 and len(body_ids)==len(rows), "signed carriers")
    sibling=unhex(report["sibling"]["upstream_id"])
    first, side=headers[real_ids[1]],headers[sibling]
    require([i for i,(a,b) in enumerate(zip(first,side,strict=True)) if a!=b]==[5] and num(side[5])==num(first[5])+1, "ordinary same-body sibling")
    require(all(files[f"headers/{k}_head"]["target"]==real_ids[-1].hex() for k in ("proposed","voted","finalized")), "all three ledger heads")
    return {"archive":archive.name,"archive_sha256":h(archive.read_bytes()).hex(),"headers":len(headers),"bodies":len(bodies),
            "carrier_transactions":len(rows),"commands":count,"carrier_signer":signature_addresses.pop(),"genesis_application_id":genesis.hex(),
            "last_upstream_id":real_ids[-1].hex(),"last_application_id":app_ids[-1].hex(),"delayed_headers":len(rows)-2}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archives", type=Path,nargs="+")
    p.add_argument("--out", type=Path, required=True)
    args=p.parse_args()
    with args.out.open("x") as f:
        json.dump([check(a) for a in args.archives],f,indent=2)
        f.write("\n")


if __name__=="__main__":
    main()
