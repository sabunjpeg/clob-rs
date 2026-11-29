"""Decode read-only snapshots of the C adapter's synced input/fence journal."""

from hashlib import sha256
import struct
import json

from dataclasses import dataclass

HEADER = b"CLOBWAL1"
FRAME = struct.Struct(">4sQBI32s")
FENCE = struct.Struct(">BQ32s")


def require(valid, message):
    if not valid:
        raise ValueError(message)


def complete_jsonl(path):
    raw = path.read_bytes()
    end = raw.rfind(b"\n") + 1
    lines = [json.loads(line) for line in raw[:end].splitlines()]
    # The writer can be killed partway through the final line during shutdown.
    # The incomplete suffix is counted separately, never used as a witness.
    return lines, len(raw) - end


@dataclass(frozen=True)
class Wal:
    events: tuple
    fences: dict
    records: int
    digest: bytes
    incomplete_tail: dict | None


def read_wal(raw, binding, *, allow_short_tail=False):
    require(len(binding) == 32 and raw[:40] == HEADER + binding, "WAL node binding")
    position, count = 40, 0
    previous = sha256(raw[:40]).digest()
    inputs, fences = [], {}
    while position < len(raw):
        prefix = raw[position : position + FRAME.size]
        marker_length = min(4, len(prefix))
        require(prefix[:marker_length] == b"FRM1"[:marker_length], "WAL frame marker")
        if len(prefix) < FRAME.size and allow_short_tail:
            break
        require(len(prefix) == FRAME.size, "partial archived WAL frame")
        marker, sequence, kind, size, ancestor = FRAME.unpack(prefix)
        require(
            (marker, sequence, ancestor) == (b"FRM1", count + 1, previous), "WAL frame sequence or parent"
        )
        require(kind in (1, 2) and (kind != 2 or size == FENCE.size), "WAL frame tag or fence size")
        require(1 <= size <= (64 << 20), "WAL frame payload size out of range")
        start = position + FRAME.size
        header_hash = raw[start : start + 32]
        require(header_hash == sha256(prefix).digest()[: len(header_hash)], "WAL frame-header checksum")
        if len(raw) - position < FRAME.size + 32 + size + 32 and allow_short_tail:
            # Mirror Wal::open at one physical EOF. Every preceding frame remains
            # fully authenticated. No partial event or fence is available as evidence.
            break
        require(len(header_hash) == 32, "partial archived WAL frame checksum")
        start += 32
        payload = raw[start : start + size]
        require(len(payload) == size, "truncated WAL payload")
        digest = sha256(prefix + payload).digest()
        require(raw[start + size : start + size + 32] == digest, "WAL frame checksum")
        position = start + size + 32
        if kind == 1:
            inputs.append((sequence, payload))
        elif kind == 2:
            require(len(payload) == FENCE.size, "WAL fence length")
            domain, round_, signed_digest = FENCE.unpack(payload)
            require(1 <= domain <= 4 and (domain, round_) not in fences, "duplicate or unknown WAL fence")
            fences[domain, round_] = sequence, signed_digest
        else:
            raise ValueError("unknown WAL frame type")
        previous, count = digest, sequence
    tail = raw[position:]
    detail = (
        dict(
            offset=position,
            bytes=len(tail),
            sha256=sha256(tail).hexdigest(),
            last_complete_frame=count,
            last_complete_digest=previous.hex(),
        )
        if tail
        else None
    )
    return Wal(tuple(inputs), fences, count, previous, detail)
