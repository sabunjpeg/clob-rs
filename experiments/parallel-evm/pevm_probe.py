"""Compare native v1 canonical output with the pinned PEVM sequential/parallel pair."""

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

from trace_inputs import artifact, calldata, file_sha256, inputs

REASONS = ['UnknownAccount', 'DuplicateId', 'InvalidPrice', 'InvalidQuantity', 'Overflow',
           'InsufficientFunds', 'SelfTrade', 'UnknownOrder', 'Unauthorized']
# First four bytes of keccak256('Rejected(uint8)').
REJECT_SELECTOR = 'f73a052c'


def digest(value):
    return hashlib.sha256(json.dumps(value, separators=(',', ':')).encode()).hexdigest()


def words(data, count):
    assert len(data) == count * 64
    out = [int(data[i:i+64], 16) for i in range(0, len(data), 64)]
    assert all(v < 2**64 for v in out)
    return out


def canonical(command, position, line):
    status, body, _, *logs = line.split(' ')
    name, fields = next(iter(command.items()))
    order_id = fields['id']
    if status == '0':
        assert not logs and body.startswith(REJECT_SELECTOR)
        [reason] = words(body[8:], 1)
        outcome = {'Rejected': REASONS[reason]}
    elif name == 'Cancel':
        assert status == '1' and not logs and words(body, 1) == [order_id]
        outcome = 'Cancelled'
    else:
        assert status == '1'
        echoed, rested, expired = words(body, 3)
        assert echoed == order_id
        fills = [dict(zip(('maker','price','quantity'), words(log, 3), strict=True)) for log in logs]
        outcome = {'Placed': {'fills': fills, 'rested': rested, 'expired': expired}}
    return {'position': position, 'id': order_id, 'outcome': outcome}


def queries(trace, selectors):
    owners = sorted(f['owner'] for f in trace['funding'])
    ids = sorted({p['id'] for p in trace['initial_orders']} |
                 {next(iter(c.values()))['id'] for b in trace['batches'] for c in b})
    args = [('baseSupply()',[]),('quoteSupply()',[]),('nextSequence()',[])]
    args.extend(('balances(uint64)', [owner]) for owner in owners)
    args.extend((name,[i]) for i in ids for name in ['used(uint64)','orders(uint64)'])
    return owners, ids, [calldata(selectors, name, arg) for name, arg in args]


def snapshot(lines, owners, ids):
    it = iter(lines)
    def take(count):
        status, data, _ = next(it).split(' ')
        assert status == '1'
        return words(data,count)
    supply = take(1) + take(1)
    [seq] = take(1)
    accounts = {}
    for owner in owners:
        ba,br,qa,qr,exists = take(5)
        assert exists == 1
        accounts[owner] = {'base': {'available':ba,'reserved':br},'quote':{'available':qa,'reserved':qr}}
    used, orders = [], []
    for oid in ids:
        [flag] = take(1)
        assert flag in (0,1)
        if flag:
            used.append(oid)
        owner,price,remaining,sequence,buy = take(5)
        assert buy in (0,1)
        if remaining:
            orders.append({'id':oid,'owner':owner,'side':'Buy' if buy else 'Sell','price':price,
                           'remaining':remaining,'sequence':sequence})
    assert next(it, None) is None
    return {'version':1,'market':1,'base_asset':1,'quote_asset':2,'base_units_per_lot':1,
            'quote_units_per_tick_lot':1,'supply':supply,'next_sequence':seq,'accounts':accounts,
            'orders':orders,'used_ids':used}


def chunks(items, n):
    return [items[i:i+n] for i in range(0,len(items),n)]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('binary')
    parser.add_argument('native')
    parser.add_argument('compiled')
    parser.add_argument('trace')
    parser.add_argument('workers', type=int, choices=(1,2,4))
    args = parser.parse_args()
    src = json.loads(Path(args.trace).read_bytes())
    code = artifact(args.compiled)
    calls = inputs(args.trace, code)
    native = json.loads(subprocess.check_output([args.native, '--replay', args.trace]))
    assert native['invariants_passed'] and native['trace_sha256'] == calls['trace_sha256']
    owners, ids, getters = queries(src, code['hashes'])
    setup = chunks(calls['setup'], 128)
    query = chunks(getters, 128)
    # Getters execute in separate blocks and only advance the replay sender's nonce.
    batches = [b for b in calls['batches'] if b]
    sections = [setup, query, batches, query]
    all_blocks = [b for section in sections for b in section]
    with tempfile.TemporaryDirectory() as temp:
        plan = Path(temp) / 'calldata.txt'
        plan.write_text(calls['runtime'] + '\n' + '\n\n'.join('\n'.join(b) for b in all_blocks))
        run = subprocess.run([args.binary, plan, str(args.workers)], capture_output=True, text=True)
        if run.returncode or run.stderr:
            raise RuntimeError(f'PEVM status {run.returncode}, diagnostic: {run.stderr[-1500:]}')
    blocks = [b.splitlines() for b in run.stdout.rstrip('\n').split('\n\n')]
    assert list(map(len, all_blocks)) == list(map(len, blocks))
    data = []
    for section in sections:
        data.append([line for b in blocks[:len(section)] for line in b])
        del blocks[:len(section)]
    funding, before, commands, after = data
    assert all(line.startswith('1 ') for line in funding)
    results = [canonical(command, pos, line) for pos,(command,line) in enumerate(zip(
        (c for b in src['batches'] for c in b), commands, strict=True))]
    actual = {'initial_state_sha256':digest(snapshot(before, owners, ids)),
              'receipts_sha256':digest(results), 'final_state_sha256':digest(snapshot(after,owners,ids))}
    for field, observed in actual.items():
        assert native[field] == observed, (field,native[field],observed)
    print(json.dumps({'probe':'E05','expected_pevm_commit':'e94b0e3df9c0c1b983ed3e4d78b3aefb0b5b7cc0',
                      'binary_sha256':file_sha256(args.binary),'native_sha256':file_sha256(args.native),
                      'solar_artifact_sha256':file_sha256(args.compiled),'fork':'Cancun','workers':args.workers,'setup_commands':len(funding),'commands':len(commands),
                      'blocks':len(batches),'state_getters_per_checkpoint':len(getters),
                      'trace_sha256':calls['trace_sha256'],'runtime_sha256':calls['runtime_sha256'],
                      **actual,'native_counts':native['counts'],'per_transaction_evm_transitions_checked':sum(map(len,all_blocks)),
                      'sequential_fallback':False}, indent=2))


if __name__ == '__main__':
    main()
