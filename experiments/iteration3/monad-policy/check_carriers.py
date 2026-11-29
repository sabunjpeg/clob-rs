"""Re-sign every finalized carrier and reconstruct its one-leaf Ethereum transaction trie."""
import argparse
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import re

from eth_account import Account
from eth_utils import keccak
import rlp


def require(condition, message):
    if not condition:
        raise ValueError(message)


def signed(key, height, body):
    fields = dict(type=2, chainId=1337, nonce=height - 1, gas=max(2_000_000, 21_000 + 40 * len(body)),
                  maxFeePerGas=10**12, maxPriorityFeePerGas=0, to="0x" + "42"*20, value=0,
                  data=body, accessList=[])
    return bytes(Account.sign_transaction(fields, key).raw_transaction)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("certificates", type=Path)
    args = parser.parse_args()
    # This is the public S1 key published by upstream in its test utilities.
    source = (args.upstream / "monad-eth-testutil/src/lib.rs").read_text()
    key = bytes.fromhex(re.search(r'pub const S1: B256\s*=\s*B256::new\(hex!\(\s*"([0-9a-f]{64})"', source)[1])
    manifest_bytes = (args.inputs / "manifest.json").read_bytes()
    input_hashes = json.loads(manifest_bytes)["payload_sha256"]
    oracle = json.loads((args.inputs / "oracle.json").read_bytes())
    agreed = {}
    members = []
    for node in range(4):
        ledger = args.certificates / f"node{node}/ledger"
        markers = sorted((json.loads(f.read_bytes()) for f in (ledger/"finalized").glob("*.json")),
                         key=lambda m: m["height"])
        require(len(markers) >= len(input_hashes) + 3, "finalized output lacks filled-height horizon")
        previous = bytes(32)
        for height, m in enumerate(markers, 1):
            hdr = rlp.decode((ledger/"headers"/m["block_id"]).read_bytes())
            body = rlp.decode((ledger/"bodies"/m["body_id"]).read_bytes())
            require(int.from_bytes(hdr[4],"big") == m["height"] == height, "height")
            require(hdr[2][0][0] == bytes.fromhex(m["parent_id"]) == previous, "lineage")
            require(hdr[9].hex() == m["body_id"], "header does not identify stored body")
            payload = (args.inputs/f"bodies/{height}.json").read_bytes() if height <= len(input_hashes) else b"[]"
            if height <= len(input_hashes):
                require(hashlib.sha256(payload).hexdigest() == input_hashes[height-1], "manifest body")
            carrier = signed(key, height, payload)
            require(body == [[[carrier], [], []]], "signed transaction envelope or extra body fields")
            # Single transaction key RLP(0) is 0x80; even terminal hex-prefix encoding is 0x2080.
            require(keccak(rlp.encode([b"\x20\x80", carrier])) == hdr[8][2], "signed transaction root")
            require(len(hdr[7]) == int(height >= 3), "delayed result cardinality")
            if height >= 3:
                anchor, = hdr[7]
                ref = oracle[height-3]
                require(int.from_bytes(anchor[8], "big") == ref["height"] == height-3
                        and anchor[3].hex() == ref["state_root"] and anchor[5].hex() == ref["receipts_root"]
                        and anchor[12].hex() == ref["block_id"], "delayed commitment")
            previous = bytes.fromhex(m["block_id"])
            require(agreed.setdefault(height, previous) == previous, "nodes disagree on committed header")
        members.append({"node":node,"finalized_carriers":len(markers),"delayed_anchors":len(markers)-2})
    print(json.dumps(dict(manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest(),
                          eth_account=version("eth-account"), carrier=Account.from_key(key).address,
                          filled_heights=len(input_hashes), members=members), indent=2))


if __name__ == "__main__":
    main()
