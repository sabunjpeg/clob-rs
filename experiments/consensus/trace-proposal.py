#!/usr/bin/env python3
"""Instrument only the example's proposal source at the pinned upstream revision."""
import argparse
import hashlib
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('upstream', type=Path)
args = parser.parse_args()
target = args.upstream / 'example/src/protocol.rs'
source = target.read_bytes()
if hashlib.sha256(source).hexdigest() != 'e18d82a04a545e2a854aee55f19428321e539588ddacd8b010f40814979d9151':
    raise SystemExit('example driver does not match the pinned source')
text = source.decode()
text = text.replace('    let mut average_latency: f64 = 0.0;', '''    let mut first_id: Option<[u8; 32]> = std::env::var("CLOB_FIRST_PROPOSAL_SHA256")
        .ok()
        .map(|s| hex::decode(s).expect("invalid digest").try_into().expect("expected 32 bytes"));
    let mut average_latency: f64 = 0.0;''')
text = text.replace('consensus.propose(thread_rng().gen::<[u8; 32]>().into())', 'consensus.propose(first_id.take().unwrap_or_else(|| thread_rng().gen()).into())')
target.write_text(text)
