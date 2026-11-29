"""Account for bytes successfully submitted to each roster UDP address."""
import argparse
from decimal import Decimal
import json
from pathlib import Path
import re

SEND = re.compile(r"^(\d+\.\d+) (sendto|sendmsg|sendmmsg)\(\d+<UDP:")
OUTCOME = re.compile(r" = (-?\d+) .*?<(\d+\.\d+)>$")
DEST = r'sin_port=htons\((\d+)\), sin_addr=inet_addr\("127\.0\.0\.1"\)'
NANO = 10**9


def count(directory):
    report = json.loads((directory/"diagnostic.json").read_bytes())
    if report["case"] != "bandwidth" or report["status"] != "complete":
        raise ValueError("A complete bandwidth diagnostic is required")
    phases = {p["name"]: p["unix_ns"] for p in report["phases"]}
    begin, end = phases["begin_workload"], phases["all_verified_last_height"]
    node_for = {int(v.rsplit(":",1)[1]): i for i, v in enumerate(report["peers"])}
    matrix = [[0]*4 for _ in range(4)]
    for file in (directory/"trace").glob("udp.*.*"):
        source = int(file.name.split(".")[1])
        for line in file.read_text().splitlines():
            m = SEND.match(line)
            if not m:
                if re.search(r"\b(sendto|sendm?msg)\(",line):
                    raise ValueError(f"Unclassified socket send in {file.name}: {line[:120]}")
                continue
            result = OUTCOME.search(line)
            if not result:
                raise ValueError(f"Unrecognized syscall result: {line[:120]}")
            completed = int((Decimal(m[1])+Decimal(result[2]))*NANO)
            value = int(result[1])
            if value <= 0 or not begin <= completed < end:
                continue
            if m[2] == "sendmmsg":
                entries = re.findall(DEST+r'.*?\bmsg_len=(\d+)\}',line)
                if len(entries) < value:
                    raise ValueError("Partial decoding of batch UDP sends")
                entries = entries[:value]
            else:
                ports = re.findall(DEST,line)
                if len(ports) != 1:
                    raise ValueError("Unexpected UDP destination")
                entries = [(ports[0], value)]
            for port, size in entries:
                matrix[source][node_for[int(port)]] += int(size)
    if any(sum(row) == 0 for row in matrix):
        raise ValueError("No outbound UDP sends on one or more replicas")
    peers = sum(v for i,row in enumerate(matrix) for j,v in enumerate(row) if i!=j)
    return dict(arm=report["arm"],unix_window_ns=[begin,end],udp_payload_bytes=matrix,
                remote_peer_bytes=peers,self_addressed_bytes=sum(matrix[i][i] for i in range(4)),
                remote_peer_bytes_per_nonempty_block=peers/report["input"]["heights"],
                remote_peer_bytes_per_s=peers*NANO/(end-begin))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    print(json.dumps(count(parser.parse_args().directory), indent=2))
