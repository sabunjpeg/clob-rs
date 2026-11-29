"""Audit four genuine Monad validators' public per-node ledgers, signed packets and synced journals."""

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import sys

from blake3 import blake3
from eth_account import Account
import rlp

from chronology import verify_measurement, verify_qualifier
from proofs import GENESIS, Proofs, number, wire
from wal import complete_jsonl, read_wal, require

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "consensus"))
from verify_delayed import check_events, expected_chain


def named_files(directory, digest):
    for entry in sorted(directory.iterdir()):
        raw = entry.read_bytes()
        require(entry.name == digest(raw).hexdigest(), f"content address of {entry}")
        yield raw


def roots(rec, expected):
    require(
        bytes(rec["state"]).hex() == expected["state_root"]
        and bytes(rec["receipts"]).hex() == expected["receipts_root"]
        and rec["fills"] == expected["fills"],
        f"durable execution roots at {expected['height']}",
    )


def native_journal(raw, manifest_bytes, chain, bodies):
    p, assigned, executed = 0, 0, 0
    kinds = Counter()
    branches = {GENESIS: (0, GENESIS)}
    finals = [GENESIS]
    while p < len(raw):
        length = int.from_bytes(raw[p : p + 4], "big")
        data = raw[p + 4 : p + 4 + length]
        require(
            length and len(data) == length and sha256(data).digest() == raw[p + 4 + length : p + 36 + length],
            "native record checksum",
        )
        p += length + 36
        [(kind, r)] = json.loads(data).items()
        kinds[kind] += 1
        if kind == "Genesis":
            require(
                sum(kinds.values()) == 1
                and bytes(r["domain"]) == sha256(manifest_bytes).digest()
                and bytes(r["protocol_id"]) == GENESIS,
                "native genesis binding",
            )
        elif kind == "Admission":
            up, parent, h = bytes(r["protocol_id"]), bytes(r["parent"]), r["height"]
            require(
                up not in branches
                and parent in branches
                and h == branches[parent][0] + 1
                and h < len(chain)
                and bytes(r["id"]).hex() == chain[h]["block_id"],
                "native admission identity",
            )
            if r["body"] is not None:
                require(h == assigned + 1 and h - executed <= 3, "native execution capacity/admission gap")
                expected = bodies[h - 1] if h <= len(bodies) else b"[]"
                require(r["body"].encode() == expected, "persisted body differs from frozen workload")
                assigned = h
            else:
                require(h <= assigned, "sibling alias lacks canonical body")
            branches[up] = (h, parent)
        elif kind == "Execution":
            h = r["height"]
            require(h == executed + 1 and h <= assigned, "nonsequential native application")
            roots(r["roots"], chain[h])
            executed = h
        elif kind == "Finalization":
            up = bytes(r["protocol_id"])
            reverse = []
            while branches[up][0] >= len(finals):
                reverse.append(up)
                up = branches[up][1]
            require(finals[branches[up][0]] == up, "native branch replaced a finalized ancestor")
            finals.extend(reversed(reverse))
        else:
            raise ValueError("unexpected native record")
    require(kinds["Genesis"] == 1, "missing native genesis")
    return branches, finals, dict(kinds)


def is_qc(x):
    return (
        isinstance(x, list)
        and len(x) == 2
        and isinstance(x[0], list)
        and len(x[0]) == 3
        and isinstance(x[0][0], bytes)
        and len(x[0][0]) == 32
        and isinstance(x[0][1], bytes)
        and isinstance(x[1], list)
        and len(x[1]) == 2
        and isinstance(x[1][0], list)
        and len(x[1][0]) == 2
        and isinstance(x[1][1], bytes)
        and len(x[1][1]) == 96
    )


def is_header(x):
    return (
        isinstance(x, list)
        and len(x) == 13
        and isinstance(x[0], bytes)
        and is_qc(x[2])
        and isinstance(x[3], bytes)
        and len(x[3]) == 33
        and isinstance(x[9], bytes)
        and len(x[9]) == 32
    )


def evidence_tree(x, facts, proofs, ordinal):
    if not isinstance(x, list):
        return
    if is_header(x):
        block = proofs.header(x)
        facts["header"][block] = min(facts["header"].get(block, ordinal), ordinal)
    if is_qc(x):
        subject = proofs.qc(x)
        facts["qc"][subject] = min(facts["qc"].get(subject, ordinal), ordinal)
        return
    for item in x:
        evidence_tree(item, facts, proofs, ordinal)


@lru_cache(maxsize=8192)
def carrier_sender(tx):
    return Account.recover_transaction(tx)


def body_bytes(body, height):
    [eth] = body
    txs, ommers, withdrawals = eth
    require(
        not ommers and not withdrawals and len(txs) == 1 and txs[0][:1] == b"\x02",
        "one signed EIP-1559 carrier",
    )
    tx = wire(txs[0][1:])
    require(
        len(tx) == 12
        and number(tx[0]) == 1337
        and number(tx[1]) == height - 1
        and number(tx[2]) == 0
        and number(tx[3]) == 1_000_000_000_000
        and number(tx[4]) == max(2_000_000, 21_000 + 40 * len(tx[7]))
        and tx[5] == b"\x42" * 20
        and number(tx[6]) == 0
        and tx[8] == [],
        "wrong synthetic carrier fields",
    )
    sender = carrier_sender(txs[0])
    require(sender == "0xAAA3C0327909767637A9537DA9cEb2757b1B0DBE", "unexpected research carrier signer")
    return tx[7], sender


def check_block(hdr, body, expected_data, chain):
    h = number(hdr[4])
    require(0 < h < len(chain), "header outside manifest/drain limit")
    batch, sender = body_bytes(body, h)
    expected = expected_data[h - 1] if h <= len(expected_data) else b"[]"
    require(batch == expected, f"signed body differs at {h}")
    delayed = hdr[7]
    require(len(delayed) == int(h >= 3), f"delayed anchor cardinality at {h}")
    if h >= 3:
        target = h - 3
        ref = chain[target]
        (anchor,) = delayed
        require(
            number(anchor[8]) == target
            and anchor[12].hex() == ref["block_id"]
            and anchor[3].hex() == ref["state_root"]
            and anchor[5].hex() == ref["receipts_root"],
            f"wrong signed H-3 result at {h}",
        )
    return sender


def check_frontiers(logs, chain, signed_votes):
    assigned = executed = ordered = maximum = ahead = 0
    restarts = 0
    prev = -1
    vote_times = []
    votes = []
    for e in logs:
        kind, h, t = e["kind"], e["height"], e["mono_ns"]
        require(t >= prev, "nonmonotonic local event")
        prev = t
        if kind == "native_ready":
            restored = e["replayed_executions"]
            restored_tip = restored + e["resumed_jobs"]
            require(
                assigned <= restored_tip
                and executed <= e["executed_height"] <= restored_tip
                and ordered <= h,
                "native durable checkpoint regressed",
            )
            assigned, executed, ordered = restored_tip, e["executed_height"], h
            restarts += 1
        elif kind == "admitted":
            require(
                h == assigned + 1
                and e["block_id"] == chain[h]["block_id"]
                and e["outstanding"] == h - executed,
                "admission contradicts local execution frontier",
            )
            assigned = h
            require(1 <= assigned - executed <= 3, "three-height work bound exceeded")
            maximum = max(maximum, assigned - executed)
        elif kind == "branch_admitted":
            require(
                h <= assigned and e["block_id"] == chain[h]["block_id"],
                "branch admission changed normalized state",
            )
        elif kind == "executed":
            require(h == executed + 1 and h <= assigned, "nonconsecutive work completion")
            executed = h
        elif kind == "ordered":
            require(h == ordered + 1 and h <= assigned, "nonconsecutive order observation")
            ordered = h
        elif kind == "verified":
            require(
                h <= executed and h + 3 <= ordered, "verified result before local execution and final anchor"
            )
        elif kind == "vote_dispatch":
            require(
                h <= assigned and h <= executed + 3 and e["executed_height"] == executed,
                "vote frontier contradicts native work events",
            )
            vote_times.append(t)
            votes.append(bytes.fromhex(e["upstream_id"]))
            ahead += h > executed
    matched = set()
    for t, up in signed_votes:
        i = bisect_right(vote_times, t) - 1
        require(i >= 0 and i not in matched and votes[i] == up, "signed vote not linked to local native gate")
        matched.add(i)
    require(len(matched) > 0, "no independently matched signed native vote")
    return dict(
        votes=len(votes),
        matched_fenced_votes=len(matched),
        votes_before_execution=ahead,
        max_native_outstanding=maximum,
        process_starts=restarts,
    )


def verify_node(index, base, roster_bytes, manifest_bytes, chain, bodies, proofs, required, shared_final):
    member = json.loads(roster_bytes)[index]
    require(member["index"] == index, "physical node/roster mismatch")
    own = bytes.fromhex(member["node_id"].removeprefix("0x"))
    binding = sha256(
        b"clob-rs/monad-wal/1\0"
        + index.to_bytes(8, "big")
        + sha256(roster_bytes).digest()
        + sha256(manifest_bytes).digest()
    ).digest()
    wal = read_wal((base / "wal.bin").read_bytes(), binding, allow_short_tail=True)
    branches, native_final, native_counts = native_journal(
        (base / "app/native.wal").read_bytes(), manifest_bytes, chain, bodies
    )
    sources = {"header": {}, "qc": {}}
    local_votes = defaultdict(dict)
    frames = [0] + [seq for seq, _ in wal.events]
    transcript, protocol_partial_bytes = complete_jsonl(base / "protocol.jsonl")
    signed_bodies = {}
    signed = {}
    for raw in named_files(base / "wire", sha256):
        decoded = proofs.packet(raw)
        if decoded:
            author, kind, rd = decoded
            require(author == own, "egress author does not match local identity")
            signed[sha256(raw).digest()] = (raw, kind, rd)
    source_for_fence = {}
    for key, (frame, digest) in wal.fences.items():
        require(
            digest in signed and signed[digest][1:] == key, "fence must bind a stored authentic signature"
        )
        source_for_fence[key] = bisect_right(frames, frame) - 1
    published_fences = set()
    previous_ordinal, previous_time = 0, 0
    checked_dispatch = Counter()
    sent_votes = []
    for e in transcript:
        kind = e["kind"]
        require(
            previous_ordinal <= e["wal_event"] < len(frames) and previous_time <= e["mono_ns"],
            "protocol journal chronology",
        )
        previous_ordinal, previous_time = e["wal_event"], e["mono_ns"]
        if kind not in ("Proposal", "Vote", "Timeout", "NoEndorsement", "RoundRecovery", "AdvanceRound"):
            continue
        ordinal = e["wal_event"]
        require(0 <= ordinal < len(frames), "dispatch claims absent durable input")
        digest = bytes.fromhex(e["wire_sha256"])
        raw, k, rd = signed[digest]
        require(len(raw) == e["wire_len"], "dispatch wire length")
        require(
            e["round"] == rd
            and k
            == {
                "Proposal": 1,
                "Vote": 2,
                "Timeout": 3,
                "NoEndorsement": 4,
                "RoundRecovery": 5,
                "AdvanceRound": 6,
            }[kind],
            "signed message kind or round mismatch",
        )
        if k <= 4:
            published_fences.add((k, rd))
            require(source_for_fence[k, rd] <= ordinal, "publication preceded durable originating input")
            frame, stored = wal.fences[k, rd]
            limit = frames[ordinal + 1] if ordinal + 1 < len(frames) else wal.records + 1
            require(stored == digest and frame < limit, "missing pre-send safety fence")
        message = wire(raw)
        if k == 1:
            body = message[2][0][1][2][3]
            signed_bodies[blake3(rlp.encode(body)).digest()] = body
        if k == 2:
            sent_votes.append((e["mono_ns"], message[2][0][1][2][0][0]))
        evidence_tree(message, sources, proofs, ordinal)
        checked_dispatch[kind] += 1
    for ordinal, (_, raw) in enumerate(wal.events, 1):
        event = wire(raw)
        evidence_tree(event, sources, proofs, ordinal)
        if number(event[0]) == 1 and number(event[1][0]) == 1:
            _, sender, wrapped = event[1]
            author, kind, rd = proofs.signed(wrapped)
            require(author == sender, "WAL sender disagrees with authenticated envelope")
            contents = wrapped[0][1][2]
            if kind == 1:
                body = contents[3]
                signed_bodies[blake3(rlp.encode(body)).digest()] = body
            elif kind == 2:
                local_votes[contents[0][0], rd].setdefault(author, ordinal)
            elif kind == 3 and contents[2][0] == b"\x01" and len(contents[2]) == 3:
                # The pinned pacemaker can build a QC from actual Vote-domain
                # signatures attached to timeouts, before any aggregate arrives.
                tip = contents[2][1][0]
                local_votes[proofs.header(tip), rd].setdefault(author, ordinal)
    for target, signers in local_votes.items():
        if len(signers) >= 3:
            ordinal = sorted(signers.values())[2]
            sources["qc"][target] = min(sources["qc"].get(target, ordinal), ordinal)
    ledger = base / "ledger"
    payloads = {blake3(raw).digest(): wire(raw) for raw in named_files(ledger / "bodies", blake3)}
    local_headers = {proofs.header(wire(raw)) for raw in named_files(ledger / "headers", blake3)}
    senders = set()
    recovered_bodies, unfinished_headers = 0, set()
    for block in local_headers:
        hdr = proofs.headers[block]
        parent = hdr[2][0][0]
        require(
            (parent == GENESIS and number(hdr[4]) == 1)
            or (parent in proofs.headers and number(proofs.headers[parent][4]) + 1 == number(hdr[4])),
            "real header height or parent",
        )
        body = payloads.get(hdr[9])
        if body is None:
            unfinished_headers.add(block)
            body = signed_bodies.get(hdr[9])
            if body is None:
                continue
            recovered_bodies += 1
        senders.add(check_block(hdr, body, bodies, chain))
    require(len(senders) == 1, "carrier account changed in this fixed workload")
    # For each actual finalization boundary, reconstruct prior local certificates
    # rather than assuming finality from height, age, or the public commit cursor.
    covered = {}
    for (child, rd), known in sources["qc"].items():
        if child not in sources["header"]:
            continue
        hdr = proofs.headers[child]
        parent, pr = hdr[2][0][:2]
        if rd != number(pr) + 1 or parent == GENESIS:
            continue
        known = max(known, sources["header"][child])
        while parent != GENESIS and parent in sources["header"]:
            known = max(known, sources["header"][parent])
            if covered.get(parent, known + 1) <= known:
                break
            covered[parent] = known
            parent = proofs.headers[parent][2][0][0]
    markers = sorted(
        (json.loads(f.read_bytes()) for f in (ledger / "finalized").glob("*.json")), key=lambda x: x["height"]
    )
    require(
        len(markers) >= required + 3 and len(markers) == len(native_final) - 1,
        "incomplete durable finalization",
    )
    parent = GENESIS
    for h, m in enumerate(markers, 1):
        block = bytes.fromhex(m["block_id"])
        hdr = proofs.headers[block]
        require(
            shared_final.setdefault(h, block) == block, "conflicting actual finalized ID across validators"
        )
        require(
            block in local_headers
            and block not in unfinished_headers
            and native_final[h] == block
            and m["height"] == number(hdr[4]) == h
            and bytes.fromhex(m["parent_id"]) == hdr[2][0][0] == parent
            and bytes.fromhex(m["body_id"]) == hdr[9]
            and m["block_round"] == number(hdr[0]),
            "durable finalized lineage",
        )
        require(
            covered.get(block, len(frames)) <= m["wal_event"] < len(frames),
            f"finalized H{h} without available consecutive-round QC ancestry at cited input",
        )
        parent = block
    logs, app_partial_bytes = complete_jsonl(base / "app/events.jsonl")
    event_summary = check_events(logs, chain, required)
    frontier = check_frontiers(logs, chain, sent_votes)
    for e in logs:
        kind, h = e["kind"], e["height"]
        if kind in ("ordered", "verified"):
            marker = markers[h - 1]
            require(
                e["upstream_id"] == marker["block_id"] and e["mono_ns"] >= marker["mono_ns"],
                "local ordering identity/timing contradicts durable evidence",
            )
            if kind == "verified":
                anchor = markers[h + 2]
                require(
                    e["anchor_upstream_id"] == anchor["block_id"] and e["mono_ns"] >= anchor["mono_ns"],
                    "local verified record lacks durable H+3",
                )
    vote_rounds = {rd for kind, rd in wal.fences if kind == 2}
    return dict(
        node=index,
        unique_fenced_vote_rounds=len(vote_rounds),
        input_events=len(wal.events),
        **({"incomplete_wal_tail": wal.incomplete_tail} if wal.incomplete_tail else {}),
        wal_frames=wal.records,
        signing_fences=len(wal.fences),
        fenced_without_dispatch=len(wal.fences) - len(published_fences),
        nonfinal_headers_without_ledger_body=len(unfinished_headers),
        recovered_nonfinal_bodies_from_local_proposals=recovered_bodies,
        unfinished_protocol_trace_bytes=protocol_partial_bytes,
        unfinished_application_trace_bytes=app_partial_bytes,
        fenced_or_authenticated_dispatches=dict(checked_dispatch),
        final_height=len(markers),
        native=native_counts,
        events=event_summary,
        frontiers=frontier,
        local_headers=len(local_headers),
        carrier=next(iter(senders)),
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("certificates", type=Path)
    p.add_argument("inputs", type=Path)
    p.add_argument("bls_checker", type=Path)
    p.add_argument("--through", type=int)
    args = p.parse_args()
    roster = (args.certificates / "roster.json").read_bytes()
    manifest = (args.inputs / "manifest.json").read_bytes()
    m = json.loads(manifest)
    bodies = [
        (args.inputs / "bodies" / f"{i}.json").read_bytes() for i in range(1, len(m["payload_sha256"]) + 1)
    ]
    chain = expected_chain(args.inputs, len(bodies) + 12, body_directory="bodies")
    proofs = Proofs(json.loads(roster), check_leaders=True)
    required = len(bodies) if args.through is None else args.through
    require(1 <= required <= len(bodies), "required height outside supplied data")
    shared_final = {}
    audited = [
        verify_node(
            i, args.certificates / f"node{i}", roster, manifest, chain, bodies, proofs, required, shared_final
        )
        for i in range(4)
    ]
    cryptographic = proofs.verify_signatures(args.bls_checker)
    hashes = dict(roster_sha256=sha256(roster).hexdigest(), manifest_sha256=sha256(manifest).hexdigest())
    print(
        json.dumps(
            dict(
                **hashes,
                measurement=verify_measurement(args.certificates, hashes, chain),
                required=required,
                signatures=cryptographic,
                nodes=audited,
                qualification=verify_qualifier(args.certificates, sha256(manifest).hexdigest(), audited),
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
