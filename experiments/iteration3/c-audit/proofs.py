"""Independently decode and authenticate pinned Monad RLP headers and messages."""

from collections import Counter
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from blake3 import blake3
from Crypto.Cipher import ChaCha20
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
    require(
        len(signature) == 65 and int.from_bytes(signature[32:64], "big") <= SECPK1_N // 2,
        "malformed recoverable secp signature",
    )
    digest = blake3(domain + encoded).digest()
    return keys.Signature(signature).recover_public_key_from_msg_hash(digest).to_compressed_bytes()


GENESIS = bytes(32)
INFINITY = b"\xc0" + bytes(95)
ENVELOPE = b"\x1amonad/consensus-message/1\n"
TIP = b"\x0cmonad/tip/1\n"


@lru_cache(maxsize=8192)
def leader_index(round_number):
    # rand_core SeedableRng::seed_from_u64 expands the round with PCG32. For
    # four unit stakes, weighted selection reduces to two ChaCha20 stream bits.
    key = bytearray()
    state = round_number
    for _ in range(8):
        state = (state * 6364136223846793005 + 11634580027462260723) & ((1 << 64) - 1)
        word = (((state >> 18) ^ state) >> 27) & 0xFFFFFFFF
        rotation = state >> 59
        key.extend((((word >> rotation) | (word << ((-rotation) & 31))) & 0xFFFFFFFF).to_bytes(4, "little"))
    return ChaCha20.new(key=bytes(key), nonce=bytes(8)).encrypt(bytes(32))[0] & 3


def rank(high_qc, high_tip):
    return (high_tip, 0, high_qc) if high_tip else (high_qc, 1, 0)


class Proofs:
    def __init__(self, roster, check_leaders=False):
        self.check_leaders = check_leaders
        members = sorted(roster, key=lambda row: bytes.fromhex(row["node_id"].removeprefix("0x")))
        self.identities = [bytes.fromhex(row["node_id"].removeprefix("0x")) for row in members]
        self.bls = [bytes.fromhex(row["bls_pubkey"].removeprefix("0x")) for row in members]
        require(
            len(set(self.identities)) == len(set(self.bls)) == len(members) == 4,
            "four independent identities",
        )
        require(
            all(len(k) == 33 for k in self.identities) and all(len(k) == 48 for k in self.bls), "key sizes"
        )
        require(all(int(row["stake"]) == 1 for row in members), "equal stake epoch-one roster")
        self.checks = set()
        self.headers = {}
        self.votes = {}
        self.packets = {}

    def add_bls(self, kind, mask, value, sig):
        require(0 < mask < 16 and len(sig) == 96, "unsupported BLS signer or signature size")
        self.checks.add((kind, mask, rlp.encode(value), sig))

    def qc(self, value):
        vote, (signers, signature) = value
        block, rd, epoch = vote
        rd = number(rd)
        require(len(block) == 32 and number(epoch) == 1, "QC subject/epoch")
        if rd == 0:
            require(
                block == GENESIS and signers == [b"", b""] and signature == INFINITY,
                "noncanonical genesis QC",
            )
        else:
            n, bits = signers
            require(
                number(n) == 4 and len(bits) == 1 and bits[0] < 16 and bits[0].bit_count() >= 3,
                "QC lacks quorum in the configured population",
            )
            self.add_bls("qc", bits[0], vote, signature)
        return block, rd

    def header(self, hdr):
        require(len(hdr) == 13 and number(hdr[1]) == 1, "pinned header shape or epoch")
        raw = rlp.encode(hdr)
        block = blake3(raw).digest()
        if block not in self.headers:
            author = self.identities.index(hdr[3])
            if self.check_leaders:
                require(
                    author == leader_index(number(hdr[0])),
                    "original header author differs from elected leader",
                )
            self.add_bls("round", 8 >> author, hdr[0], hdr[6])
            self.qc(hdr[2])
            self.headers[block] = hdr
        return block

    def tip(self, tip):
        hdr, signature = tip[:2]
        require(
            secp_author(TIP, hdr, signature) == hdr[3], "tip signature differs from original elected author"
        )
        self.header(hdr)
        rd, qr = number(hdr[0]), number(hdr[2][0][1])
        if rd == qr + 1:
            require(len(tip) == 2, "unexpected fresh-proposal certificate")
        else:
            require(len(tip) == 3, "skipped header round lacks fresh-proposal certificate")
            tag, cert = tip[2]
            if number(tag) == 1:
                msg, (bitmap, sig) = cert
                require([number(x) for x in msg] == [1, rd, qr], "no-endorsement certificate subject")
                n, bits = bitmap
                require(
                    number(n) == 4 and len(bits) == 1 and bits[0] < 16 and bits[0].bit_count() >= 3,
                    "no-endorsement quorum",
                )
                self.add_bls("nec", bits[0], msg, sig)
            else:
                require(number(tag) == 2, "unexpected fresh certificate")
                epoch, round_raw, groups, qc = cert
                require(
                    number(qc[0][1]) == qr and self.tc([epoch, round_raw, groups, [b"\x02", qc]]) + 1 == rd,
                    "fresh header no-tip certificate",
                )
        return hdr

    def high_rank(self, high):
        if number(high[0]) == 2:
            _, rd = self.qc(high[1])
            return rank(rd, 0)
        require(number(high[0]) == 1, "unknown high-extend type")
        hdr = self.tip(high[1])
        return rank(number(hdr[2][0][1]), number(hdr[0]))

    def round_certificate(self, certificate):
        tag, cert = certificate
        if number(tag) == 1:
            return self.qc(cert)[1]
        require(number(tag) == 2, "unknown round certificate")
        return self.tc(cert)

    def tc(self, tc):
        epoch, rd, groups, high = tc
        require(number(epoch) == 1 and 0 < len(groups) <= 4, "bad timeout certificate group")
        used, ranks = 0, set()
        for high_qc, high_tip, (bitmap, sig) in groups:
            size, bits = bitmap
            require(number(size) == 4 and len(bits) == 1, "TC bitmap size")
            mask = bits[0]
            pair = (number(high_qc), number(high_tip))
            require(
                0 < mask <= 15 and not (mask & used) and pair not in ranks and pair[0] < number(rd),
                "TC shares/rounds overlap",
            )
            self.add_bls("tc_group", mask, [epoch, rd, high_qc, high_tip], sig)
            used |= mask
            ranks.add(pair)
        require(used.bit_count() >= 3, "insufficient independent TC members")
        require(self.high_rank(high) == max(rank(*r) for r in ranks), "TC reported wrong highest rank")
        return number(rd)

    def packet(self, raw):
        digest = sha256(raw).digest()
        if digest in self.packets:
            return self.packets[digest]
        version, family, signed = wire(raw)
        require([number(x) for x in version] == [1, 0, 1, 1, 1], "unexpected public Monad envelope version")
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
        fence_kind, rd = None, None
        if kind == 1:
            rd = number(contents[0])
            require(number(contents[1]) == 1, "proposal epoch")
            if self.check_leaders:
                require(index == leader_index(rd), "proposal signer differs from elected round leader")
            tip, body = contents[2:4]
            hdr = self.tip(tip)
            require(blake3(rlp.encode(body)).digest() == hdr[9], "proposal body ID mismatch")
            fence_kind = 1
            parent_round = number(hdr[2][0][1])
            if rd == parent_round + 1:
                require(len(contents) == 4, "consecutive proposal carries unexpected TC")
            else:
                require(len(contents) == 5 and self.tc(contents[4]) + 1 == rd, "proposal previous TC round")
                high = contents[4][3]
                if number(high[0]) == 2:
                    require(
                        number(high[1][0][1]) == parent_round, "proposal and previous TC disagree on QC round"
                    )
                elif high[1] != tip:
                    require(
                        rd == number(hdr[0]) and number(high[1][0][2][0][1]) == parent_round,
                        "unexpected tip substitution in reproposal",
                    )
        elif kind == 2:
            vote, individual = contents
            subject, round_raw, epoch = vote
            rd = number(round_raw)
            require(number(epoch) == 1 and len(subject) == 32, "individual vote domain")
            self.add_bls("vote", 8 >> index, vote, individual)
            prior = self.votes.setdefault((author, rd), subject)
            require(prior == subject, "one identity recorded different vote subjects in a round")
            fence_kind = 2
        elif kind == 3:
            info, signature = contents[:2]
            require(number(info[0]) == 1, "timeout epoch")
            rd = number(info[1])
            self.add_bls("timeout", 8 >> index, info, signature)
            high_qc, high_tip = map(number, info[2:])
            high = contents[2]
            require(rank(high_qc, high_tip) == self.high_rank(high), "claimed timeout rank")
            if number(high[0]) == 1 and len(high) == 3:
                block = self.header(high[1][0])
                self.add_bls("vote", 8 >> index, [block, info[1], info[0]], high[2])
            if high_qc + 1 == rd:
                require(len(contents) == 3, "unexpected preceding timeout evidence")
            else:
                require(
                    len(contents) == 4 and self.round_certificate(contents[3]) + 1 == rd,
                    "timeout previous round",
                )
            fence_kind = 3
        elif kind == 4:
            round_raw, epoch, tc = contents
            fence_kind, rd = 5, number(round_raw)
            require(
                number(epoch) == 1 and self.tc(tc) + 1 == number(round_raw) and number(tc[3][0]) == 1,
                "round recovery witness",
            )
        elif kind == 5:
            info, signature = contents
            require(number(info[0]) == 1, "no-endorsement epoch")
            rd = number(info[1])
            self.add_bls("noendorse", 8 >> index, info, signature)
            fence_kind = 4
        elif kind == 6:
            (certificate,) = contents
            fence_kind, rd = 6, self.round_certificate(certificate)
        else:
            raise ValueError("unknown protocol message")
        return author, fence_kind, rd

    def verify_signatures(self, checker):
        records = [json.dumps([k.hex() for k in self.bls])]
        for kind, mask, message, signature in sorted(self.checks):
            records.append(
                json.dumps(dict(kind=kind, mask=mask, payload=message.hex(), signature=signature.hex()))
            )
        count = subprocess.check_output([Path(checker).resolve()], input="\n".join(records) + "\n", text=True)
        require(int(count) == len(self.checks), "BLS check count mismatch")
        return Counter(row[0] for row in self.checks)
