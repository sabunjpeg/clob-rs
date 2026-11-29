"""Translate prevalidated canonical v1 input to ordinary Ethereum ABI call data."""

import hashlib
import json
from pathlib import Path

if not __debug__:
    raise RuntimeError("Run without Python -O so that all validation checks execute")


def file_sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def artifact(path):
    contracts = json.loads(Path(path).read_bytes())['contracts']
    return next(v for k, v in contracts.items() if k.endswith(':Exchange'))


def calldata(selectors, signature, values):
    return selectors[signature] + ''.join(int(v).to_bytes(32, 'big').hex() for v in values)


def inputs(trace_path, code):
    source = Path(trace_path).read_bytes()
    trace = json.loads(source)
    assert trace['policy'] == 'stable-cancels-first/v1' and trace['version'] == 1
    selectors = code['hashes']

    def place(p):
        return calldata(selectors, 'place(uint64,uint64,bool,uint64,uint64,bool)', [
            p['id'], p['owner'], p['side'] == 'Buy', p['price'], p['quantity'], p['tif'] == 'Gtc'])

    setup = [calldata(selectors, 'fund(uint64,uint64,uint64)', [f['owner'], f['base'], f['quote']])
             for f in trace['funding']] + [place(p) for p in trace['initial_orders']]
    batches = []
    for batch in trace['batches']:
        encoded = []
        saw_place = False
        for command in batch:
            if 'Place' in command:
                saw_place = True
                encoded.append(place(command['Place']))
            else:
                assert not saw_place, 'noncanonical cancellation'
                cancel = command['Cancel']
                encoded.append(calldata(selectors, 'cancel(uint64,uint64)', [cancel['id'], cancel['owner']]))
        batches.append(encoded)
    return {'runtime': code['bin-runtime'], 'setup': setup, 'batches': batches,
            'trace_sha256': hashlib.sha256(source).hexdigest(),
            'runtime_sha256': hashlib.sha256(bytes.fromhex(code['bin-runtime'])).hexdigest()}
