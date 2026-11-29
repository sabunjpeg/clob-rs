"""Independently decode and authenticate pinned Monad RLP headers and messages."""
from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from blake3 import blake3
from eth_keys import keys
from eth_keys.constants import SECPK1_N
import rlp

from wal import require


def number(raw):
    require(isinstance(raw, bytes) and not raw.startswith(b"\0") and len(raw) <= 16, "noncanonical integer")
    return int.from_bytes(raw, "big")


def wire(raw):
    value = rlp.decode(raw, strict=True)
    require(rlp.encode(value) == raw, "noncanonical RLP")
    return value


def secp_author(domain, message, signature):
    return secp_recover(domain, rlp.encode(message), signature)


@lru_cache(maxsize=65536)
def secp_recover(domain, encoded, signature):
    require(len(signature) == 65 and int.from_bytes(signature[32:64],"big") <= SECPK1_N//2,
            "malformed recoverable secp signature")
    digest = blake3(domain+encoded).digest()
    return keys.Signature(signature).recover_public_key_from_msg_hash(digest).to_compressed_bytes()


GENESIS = bytes(32)
INFINITY = b"\xc0" + bytes(95)
ENVELOPE = b"\x1amonad/consensus-message/1\n"
TIP = b"\x0cmonad/tip/1\n"


class Proofs:
    def __init__(self, roster):
        members = sorted(roster, key=lambda row: bytes.fromhex(row["node_id"].removeprefix("0x")))
        self.identities = [bytes.fromhex(row["node_id"].removeprefix("0x")) for row in members]
        self.bls = [bytes.fromhex(row["bls_pubkey"].removeprefix("0x")) for row in members]
        require(len(set(self.identities)) == len(set(self.bls)) == len(members) == 4, "four independent identities")
        require(all(len(k)==33 for k in self.identities) and all(len(k)==48 for k in self.bls), "key sizes")
        require(all(int(row["stake"]) == 1 for row in members), "equal stake epoch-one roster")
        self.checks = set()
        self.headers = {}
        self.certs = defaultdict(set)
        self.votes = {}
        self.packets = {}
        self.message_types = Counter()
        self.seen_timeouts = set()

    def add_bls(self, kind, mask, value, sig):
        require(0 < mask < 16 and len(sig) == 96, "unsupported BLS signer or signature size")
        self.checks.add((kind, mask, rlp.encode(value), sig))

    def qc(self, value):
        vote, (signers, signature) = value
        block, rd, epoch = vote
        rd = number(rd)
        require(len(block) == 32 and number(epoch) == 1, "QC subject/epoch")
        if rd == 0:
            require(block == GENESIS and signers == [b"",b""] and signature == INFINITY, "noncanonical genesis QC")
        else:
            n, bits = signers
            require(number(n) == 4 and len(bits) == 1 and bits[0] < 16 and bits[0].bit_count() >= 3,
                    "QC lacks quorum in the configured population")
            self.add_bls("qc",bits[0],vote,signature)
            self.certs[block].add(rd)
        return block,rd

    def header(self, hdr):
        require(len(hdr) == 13 and number(hdr[1]) == 1, "pinned header shape or epoch")
        raw = rlp.encode(hdr)
        block = blake3(raw).digest()
        if block not in self.headers:
            author = self.identities.index(hdr[3])
            self.add_bls("round", 8 >> author, hdr[0], hdr[6])
            self.qc(hdr[2])
            self.headers[block] = hdr
        return block

    def anchored_prefix(self, target, covered):
        """Return whether an exact branch from a certified parent covers target."""
        seen = set()
        while covered != GENESIS:
            if covered == target:
                return True
            require(covered not in seen, "certificate ancestry cycle")
            seen.add(covered)
            hdr = self.headers.get(covered)
            if hdr is None:
                return False
            covered = hdr[2][0][0]
        return target == GENESIS

    def direct_witnesses(self):
        # The sig vote's round can differ from the header's original block_round.
        # The parent to be committed is the ID in this header's embedded QC.
        return [(hdr[2][0][0], block, rd) for block, hdr in self.headers.items()
                for rd in self.certs.get(block, ()) if rd == number(hdr[2][0][1])+1]

    def tc(self, tc):
        epoch, rd, groups, high = tc
        require(number(epoch) == 1 and 0 < len(groups) <= 4, "bad timeout certificate group")
        used, ranks = 0, set()
        for high_qc, high_tip, (bitmap, sig) in groups:
            size, bits = bitmap
            require(number(size) == 4 and len(bits) == 1, "TC bitmap size")
            mask = bits[0]
            pair = (number(high_qc), number(high_tip))
            require(0 < mask <= 15 and not (mask & used) and pair not in ranks and pair[0] < number(rd),
                    "TC shares/rounds overlap")
            self.add_bls("tc_group", mask, [epoch, rd, high_qc, high_tip], sig)
            used |= mask
            ranks.add(pair)
        require(used.bit_count() >= 3, "insufficient independent TC members")
        self.seen_timeouts.add(number(rd))
        if number(high[0]) == 2:
            self.qc(high[1])
        elif number(high[0]) == 1:
            self.header(high[1][0])
        else:
            raise ValueError("unknown high-extend type")


    def packet(self, raw):
        digest = sha256(raw).digest()
        if digest in self.packets:
            return self.packets[digest]
        version, family, signed = wire(raw)
        if number(family) != 1:
            return None  # Block sync envelopes have their own wire discriminator.
        result = self.signed(signed)
        self.packets[digest] = result
        return result

    def signed(self, signed):
        message, sig = signed
        author = secp_author(ENVELOPE, message, sig)
        index = self.identities.index(author)
        _, (marker, kind, contents) = message
        require(marker == b"ProtocolMessage", "protocol tag")
        kind = number(kind)
        self.message_types[kind] += 1
        fence_kind, rd = None, None
        if kind == 1:
            rd = number(contents[0])
            require(number(contents[1]) == 1, "proposal epoch")
            tip, body = contents[2:4]
            hdr, tip_sig = tip[:2]
            require(secp_author(TIP, hdr, tip_sig) == hdr[3], "tip signature does not bind the original author")
            self.header(hdr)
            require(blake3(rlp.encode(body)).digest() == hdr[9], "proposal body ID mismatch")
            fence_kind = 1
            if len(contents) == 5:
                self.tc(contents[4])
        elif kind == 2:
            vote, individual = contents
            subject, round_raw, epoch = vote
            rd = number(round_raw)
            require(number(epoch)==1 and len(subject)==32, "individual vote domain")
            self.add_bls("vote",8 >> index,vote,individual)
            prior = self.votes.setdefault((author,rd),subject)
            require(prior == subject, "one identity recorded different vote subjects in a round")
            fence_kind = 2
        elif kind == 3:
            info, signature = contents[:2]
            require(number(info[0]) == 1, "timeout epoch")
            rd = number(info[1])
            self.add_bls("timeout", 8 >> index, info, signature)
            fence_kind = 3
        elif kind == 5:
            info, signature = contents
            require(number(info[0]) == 1, "no-endorsement epoch")
            rd = number(info[1])
            self.add_bls("noendorse", 8 >> index, info, signature)
            fence_kind = 4
        elif kind == 6:
            (certificate,) = contents
            tag, cert = certificate
            if number(tag) == 1:
                self.qc(cert)
            elif number(tag) == 2:
                self.tc(cert)
            else:
                raise ValueError("unknown advance-round certificate")
        elif kind != 4:
            raise ValueError("unknown protocol message")
        return author, fence_kind, rd

    def verify_signatures(self, checker):
        records = [json.dumps([k.hex() for k in self.bls])]
        for kind, mask, message, signature in sorted(self.checks):
            records.append(json.dumps(dict(kind=kind, mask=mask, payload=message.hex(), signature=signature.hex())))
        count = subprocess.check_output([Path(checker).resolve()], input="\n".join(records)+"\n", text=True)
        require(int(count)==len(self.checks), "BLS check count mismatch")
        return Counter(row[0] for row in self.checks)
