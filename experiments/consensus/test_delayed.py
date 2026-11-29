"""Check the independent D=3 oracle against an archived v2 state and ordered receipts."""
import ctypes
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
import unittest

from verify_delayed import check_events, expected_chain, u64
from verify_trial import check_dispatch, delivery_floors

ROOT = Path(__file__).resolve().parents[2]


def compact(value):
    return json.dumps(value, separators=(",", ":")).encode()


def canonical_receipt(row):
    # The archived report sorts JSON object keys; the v2 interchange uses struct order.
    receipt = row["receipt"]
    outcome = receipt["outcome"]
    if isinstance(outcome, dict) and "Placed" in outcome:
        fields = outcome["Placed"]
        fills = [{k: fill[k] for k in ("maker", "price", "quantity")} for fill in fields["fills"]]
        outcome = {"Placed": {"fills": fills, "rested": fields["rested"], "expired": fields["expired"]}}
    return {"market": row["market"], "receipt": {"position": receipt["position"], "id": receipt["id"], "outcome": outcome}}


class DelayedCommitmentTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = Path(directory.name)
        inbox = self.app / "inbox"
        inbox.mkdir()
        fixture = json.loads((ROOT / "experiments/evm/markets/max-cross.json").read_bytes())
        self.reference = json.loads((ROOT / "results/evm/markets/independent/max-cross-native.json").read_bytes())
        self.bodies = [compact(batch) for batch in fixture["batches"]]
        self.manifest = {
            "version": 1, "markets": fixture["markets"], "funding": fixture["funding"],
            "initial": fixture["initial"], "payload_sha256": [sha256(body).hexdigest() for body in self.bodies],
        }
        (self.app / "manifest.json").write_bytes(compact(self.manifest))
        for h, body in enumerate(self.bodies, start=1):
            (inbox / f"{h}.json").write_bytes(body)

    def test_independent_state_and_receipts_at_each_block(self):
        tip = len(self.bodies)
        chain = expected_chain(self.app, tip + 4)
        self.assertEqual(self.reference["initial_state_sha256"], chain[0]["state_root"])
        self.assertEqual(self.reference["state_sha256"], chain[tip]["state_root"])
        canonical = [canonical_receipt(row) for row in self.reference["receipts"]]
        self.assertEqual(sha256(compact(canonical)).hexdigest(), self.reference["receipts_sha256"])
        pos = 0
        for h, body in enumerate(self.bodies, start=1):
            end = pos + len(json.loads(body))
            receipts = canonical[pos:end]
            self.assertEqual(chain[h]["receipts_root"], sha256(compact(receipts)).hexdigest())
            pos = end
        for empty in chain[tip+1:]:
            self.assertEqual(empty["state_root"], self.reference["state_sha256"])
            self.assertEqual(empty["receipts_root"], sha256(b"[]").hexdigest())
        self.assertEqual(len({r["block_id"] for r in chain}), len(chain))

    @unittest.skipUnless(os.environ.get("CLOB_REVIEW_EVALUATOR"), "native evaluator path is optional")
    def test_native_abi_including_crossed_genesis(self):
        # Expose each raw C ABI call independently of the application wrapper.
        lib = ctypes.CDLL(os.environ["CLOB_REVIEW_EVALUATOR"])
        ptr, span = ctypes.c_void_p, [ctypes.c_char_p, ctypes.c_size_t]
        lib.clob_eval_new.argtypes = span + [ptr, ptr]
        lib.clob_eval_new.restype = ptr
        lib.clob_eval_block.argtypes = [ptr] + span + [ptr, ptr, ctypes.POINTER(ctypes.c_uint64)]
        lib.clob_eval_block.restype = ctypes.c_int32
        lib.clob_eval_free.argtypes = [ptr]
        lib.clob_eval_free.restype = None
        maker = json.loads(self.bodies[0])[0]
        taker = json.loads(self.bodies[2])[0]
        for initial in ([], [maker, taker]):
            manifest = compact(dict(self.manifest, initial=initial))
            (self.app / "manifest.json").write_bytes(manifest)
            chain = expected_chain(self.app, len(self.bodies)+12)
            state, receipts = (ctypes.c_uint8 * 32)(), (ctypes.c_uint8 * 32)()
            fills = ctypes.c_uint64()
            handle = lib.clob_eval_new(manifest, len(manifest), state, receipts)
            self.assertTrue(handle)
            try:
                self.assertEqual(bytes(state).hex(), chain[0]["state_root"])
                self.assertEqual(bytes(receipts).hex(), chain[0]["receipts_root"])
                for h, body in enumerate(self.bodies + [b"[]"] * 12, 1):
                    self.assertEqual(lib.clob_eval_block(handle, body, len(body), state,
                                                         receipts, ctypes.byref(fills)), 0)
                    self.assertEqual((bytes(state).hex(), bytes(receipts).hex(), fills.value),
                                     tuple(chain[h][k] for k in ("state_root", "receipts_root", "fills")))
                self.assertNotEqual(lib.clob_eval_block(handle, b"[]", 2, state, receipts, ctypes.byref(fills)), 0)
            finally:
                lib.clob_eval_free(handle)

    def test_first_anchor_encodes_genesis_exactly_once(self):
        m = sha256(compact(self.manifest)).digest()
        genesis_id = sha256(b"clob-rs/genesis/1\0" + m).digest()
        ids = [genesis_id]
        chain = expected_chain(self.app, 4)
        for h in range(1, 5):
            if h < 3:
                suffix = b"\x00"
            else:
                t = h - 3
                suffix = (b"\x01" + u64(t) + ids[t] + bytes.fromhex(chain[t]["state_root"])
                          + bytes.fromhex(chain[t]["receipts_root"]))
            expected = sha256(b"clob-rs/block/1\0" + m + u64(h) + ids[-1]
                              + sha256(self.bodies[h-1]).digest() + suffix).digest()
            self.assertEqual(expected.hex(), chain[h]["block_id"])
            ids.append(expected)

    def test_frontiers_and_per_validator_release_across_restart(self):
        chain = expected_chain(self.app, 2)
        def event(height, kind, t, **fields):
            return dict(height=height, kind=kind, mono_ns=t, block_id=chain[height]["block_id"], **fields)
        log = [event(1, "admitted", 11, outstanding=1),
               event(1, "vote_dispatch", 12, executed_height=0),
               event(1, "executed", 13),
               event(2, "admitted", 14, outstanding=1),
               event(2, "executed", 15),
               event(2, "vote_dispatch", 16, executed_height=2),
               event(1, "admitted", 20, outstanding=1),
               event(1, "executed", 21),
               event(1, "vote_dispatch", 22, executed_height=1)]
        floor = delivery_floors([dict(height=1, started_ns=8, delivered_ns=[9,10,11,12])], 3)
        report = check_dispatch(log, chain, "overlap", floor, 2)
        self.assertEqual((report["before_current_execution"], report["max_outstanding"]), (1,1))
        with self.assertRaises(ValueError):
            check_dispatch(log, chain, "overlap", {1:12}, 2)
        with self.assertRaises(ValueError):
            check_dispatch(log, chain, "overlap", floor, 1)
        for index, field, value in [(0,"outstanding",2), (1,"executed_height",1), (2,"mono_ns",9)]:
            changed = log.copy()
            changed[index] = dict(changed[index], **{field:value})
            with self.assertRaises(ValueError):
                check_dispatch(changed, chain, "overlap", floor, 2)

    def test_root_alone_does_not_confirm_execution(self):
        chain = expected_chain(self.app, 4)
        execution = dict(chain[1], kind="executed", mono_ns=1)
        order = dict(chain[1], kind="ordered", mono_ns=2)
        anchor = dict(chain[4], kind="ordered", mono_ns=3)
        verified = dict(chain[1], kind="verified", mono_ns=4, anchor_height=4, anchor_id=anchor["block_id"])
        check_events([execution, order, anchor, verified], chain, 1)
        for rows in ([execution, order, verified], [execution, anchor, verified],
                     [order, anchor, verified], [execution, order, anchor, dict(verified, anchor_height=3)],
                     [execution, order, anchor, dict(verified, anchor_id=execution["block_id"])]):
            with self.assertRaises(ValueError):
                check_events(rows, chain, 1)


if __name__ == "__main__":
    unittest.main()
