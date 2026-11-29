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
    # At EOF, recovery may discard only the incomplete frame, even if a
    # full-looking partial fence would otherwise be tempting to use as evidence.
    for length in (1, FRAME.size - 1, FRAME.size, FRAME.size + 8, len(fence) - 1):
        suffix = fence[:length]
        bounded = read_wal(header + event + suffix, binding, allow_short_tail=True)
        require(
            bounded.events == ((1, b"event"),)
            and bounded.fences == {}
            and bounded.incomplete_tail["offset"] == len(header + event)
            and bounded.incomplete_tail["sha256"] == sha256(suffix).hexdigest(),
            "recovered prefix evidence",
        )
    bad = list(cases.values())[1:] + [
        (header + event + b"WR", binding),
        (header + event + fence[: FRAME.size] + bytes([fence[FRAME.size] ^ 1]), binding),
    ]
    for raw, key in bad:
        try:
            read_wal(raw, key, allow_short_tail=True)
        except ValueError:
            continue
        raise ValueError("damaged header or complete WAL checksum accepted as truncated EOF")
    print(json.dumps(dict(valid_samples=1, rejected=list(cases))))


if __name__ == "__main__":
    main()
