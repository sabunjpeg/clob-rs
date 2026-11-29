"""Verify public keys and actual archived signed headers from the prior file-ledger component."""

import argparse
import base64
import gzip
import json
from pathlib import Path
import subprocess

from blake3 import blake3
from proofs import Proofs, wire
from wal import require

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("checker", type=Path)
    args = p.parse_args()
    roster = json.loads((HERE / "prior-fixture-roster.json").read_bytes())
    signed = Proofs(roster)
    files = 0
    for path in sorted((ROOT / "results/iteration2/monad-ledger").glob("*.json.gz")):
        sample = json.loads(gzip.decompress(path.read_bytes()))
        for name, record in sample["files"].items():
            if not name.startswith("headers/") or "bytes_base64" not in record:
                continue
            raw = base64.b64decode(record["bytes_base64"], validate=True)
            require(blake3(raw).hexdigest() == name.split("/")[-1], "archived header ID")
            signed.header(wire(raw))
            files += 1
    counts = signed.verify_signatures(args.checker)
    require(files == 117 and counts["qc"] > 0 and counts["round"] > 0, "fixture coverage")
    # One locally changed input to the offline reader must fail its original signature.
    kind, mask, payload, sig = next(row for row in signed.checks if row[0] == "qc")
    signed.checks = {(kind, mask, payload + b"\x00", sig)}
    try:
        signed.verify_signatures(args.checker)
    except subprocess.CalledProcessError:
        pass
    else:
        raise ValueError("changed certificate bytes were accepted")
    print(json.dumps(dict(archived_headers=files, valid=dict(counts), incorrect_message_rejected=True)))


if __name__ == "__main__":
    main()
