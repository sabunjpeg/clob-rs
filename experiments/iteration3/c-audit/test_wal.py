"""Exercise the public frame reader on an offline two-frame integrity fixture."""

from hashlib import sha256
import json

from wal import FENCE, FRAME, HEADER, read_wal, require


def frame(sequence, kind, payload, previous):
    prefix = FRAME.pack(b"FRM1", sequence, kind, len(payload), previous)
    digest = sha256(prefix + payload).digest()
    return prefix + sha256(prefix).digest() + payload + digest, digest


def main():
    binding = sha256(b"offline journal integrity fixture").digest()
    header = HEADER + binding
    event, prev = frame(1, 1, b"event", sha256(header).digest())
    signed = sha256(b"offline signed transcript fixture").digest()
    fence, _ = frame(2, 2, FENCE.pack(2, 5, signed), prev)
    correct = header + event + fence
    decoded = read_wal(correct, binding)
    require(
        decoded.events == ((1, b"event"),) and decoded.fences == {(2, 5): (2, signed)}, "fixture coverage"
    )
    empty, _ = frame(1, 1, b"", sha256(header).digest())
    cases = {
        "tail_truncation": (correct[:-1], binding),
        "different_binding": (correct, bytes(32)),
        "wrong_checksum": (correct[:-1] + bytes([correct[-1] ^ 1]), binding),
        "empty_frame": (header + empty, binding),
        "duplicate_sequence": (correct + fence, binding),
    }
    for name, (raw, key) in cases.items():
        try:
            read_wal(raw, key)
        except ValueError:
            continue
        raise ValueError(f"incorrect offline fixture accepted: {name}")
    print(json.dumps(dict(valid_samples=1, rejected=list(cases))))


if __name__ == "__main__":
    main()
