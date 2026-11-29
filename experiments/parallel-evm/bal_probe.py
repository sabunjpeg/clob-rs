"""Build an Amsterdam block and validate it on fresh Reth peers with separate databases."""

import argparse
import base64
import hashlib
import hmac
import json
import os
import socket
import subprocess
import tempfile
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from eth_account import Account
from trace_inputs import artifact, file_sha256, inputs

CHAIN_ID = 733177
ZERO = '0x' + '00' * 32
EXCHANGE = '0x' + '12' * 20
# Identical disposable, synthetic genesis and transactions for every invocation.
SIGNER = Account.from_key(hashlib.sha256(b'clob-rs offline synthetic BAL fixture').digest())
COMMIT = 'b9abbcc1b982755baa9021e6874e2e58936ca65f'


def rpc(port, method, params, secret=None):
    headers = {'Content-Type': 'application/json'}
    if secret:
        def enc(raw):
            return base64.urlsafe_b64encode(raw).rstrip(b'=')
        claims = enc(b'{"alg":"HS256","typ":"JWT"}') + b'.' + enc(json.dumps({'iat': int(time.time())}).encode())
        headers['Authorization'] = 'Bearer ' + (claims + b'.' + enc(hmac.digest(secret, claims, 'sha256'))).decode()
    data = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params}).encode()
    req = urllib.request.Request(f'http://127.0.0.1:{port}', data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as response:
        result = json.load(response)
    if 'error' in result:
        raise RuntimeError(f'{method}: {result["error"]}')
    return result['result']


def unused_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


@contextmanager
def node(reth, base, chain, label, serial=False):
    datadir = base / label
    datadir.mkdir()
    secret = os.urandom(32)
    jwt = datadir / 'jwt'
    jwt.write_text(secret.hex())
    http, auth = unused_port(), unused_port()
    while auth == http:
        auth = unused_port()
    cmd = [reth, 'node', '--datadir', str(datadir), '--chain', str(chain), '--disable-discovery',
           '--trusted-only', '--max-outbound-peers', '0',
           '--addr', '127.0.0.1', '--port', '0', '--ipcdisable', '--http', '--http.port', str(http),
           '--authrpc.port', str(auth), '--authrpc.jwtsecret', str(jwt), '--log.file.directory', str(datadir / 'logs')]
    if serial:
        cmd += ['--engine.disable-bal-parallel-execution']
    with (datadir / 'node.log').open('w') as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(200):
                if proc.poll() is not None:
                    raise RuntimeError((datadir / 'node.log').read_text()[-4000:])
                try:
                    rpc(http, 'eth_chainId', [])
                    break
                except OSError:
                    time.sleep(.1)
            else:
                raise TimeoutError(f'{label} failed to start in 20 seconds')
            yield lambda m, p: rpc(http, m, p), lambda m, p: rpc(auth, m, p, secret)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def genesis(reth, runtime):
    obj = json.loads(subprocess.check_output([reth, 'dump-genesis', '--chain', 'dev']))
    config = obj['config']
    config.update(chainId=CHAIN_ID, terminalTotalDifficulty='0x0', terminalTotalDifficultyPassed=True)
    for name in ('homesteadBlock eip150Block eip155Block eip158Block byzantiumBlock constantinopleBlock '
                 'petersburgBlock istanbulBlock muirGlacierBlock berlinBlock londonBlock arrowGlacierBlock '
                 'grayGlacierBlock shanghaiTime cancunTime pragueTime osakaTime amsterdamTime').split():
        config[name] = 0
    config['blobSchedule'] = {fork: {'target': n, 'max': m, 'baseFeeUpdateFraction': f} for fork,n,m,f in
                              [('cancun',3,6,3338477),('prague',6,9,5007716),('osaka',6,9,5007716)]}
    obj['alloc'][SIGNER.address] = {'balance': hex(10**24)}
    obj['alloc'][EXCHANGE] = {'balance': '0x0', 'nonce':'0x1','code':'0x' + runtime}
    obj['timestamp'] = '0x1'
    return obj


def fc(block):
    return {key: block for key in ('headBlockHash','safeBlockHash','finalizedBlockHash')}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('reth')
    parser.add_argument('compiled')
    parser.add_argument('trace')
    parser.add_argument('--save-payload', type=Path, help='Write exact payload and execution requests for inspection')
    args = parser.parse_args()
    version = subprocess.check_output([args.reth, '--version'], text=True)
    assert COMMIT in version, version
    trace = inputs(args.trace, artifact(args.compiled))
    calls = trace['setup'] + [v for batch in trace['batches'] for v in batch]
    with tempfile.TemporaryDirectory(prefix='clob-bal-') as d:
        base = Path(d)
        chain = base / 'chain.json'
        chain.write_text(json.dumps(genesis(args.reth, trace['runtime'])))
        with node(args.reth, base, chain, 'builder') as (eth, engine):
            genesis_hash = eth('eth_getBlockByNumber',['0x0',False])['hash']
            tx_hashes = []
            for nonce,data in enumerate(calls):
                tx = Account.sign_transaction({'chainId':CHAIN_ID,'nonce':nonce,'gas':1_000_000,'gasPrice':2_000_000_000,
                                               'to':EXCHANGE,'data':bytes.fromhex(data),'value':0}, SIGNER.key)
                tx_hashes.append(eth('eth_sendRawTransaction',['0x' + bytes(tx.raw_transaction).hex()]))
            attrs = {'timestamp':'0x2','prevRandao':ZERO,'suggestedFeeRecipient':'0x'+'34'*20,'withdrawals':[],
                     'parentBeaconBlockRoot':ZERO,'slotNumber':'0x1'}
            started = engine('engine_forkchoiceUpdatedV4', [fc(genesis_hash), attrs, None])
            assert started['payloadStatus']['status'] == 'VALID', started
            time.sleep(1.5)
            envelope = engine('engine_getPayloadV6', [started['payloadId']])
            payload = envelope['executionPayload']
            assert len(payload['transactions']) == len(calls), (len(payload['transactions']),len(calls))
            bal = bytes.fromhex(payload['blockAccessList'][2:])
            if args.save_payload:
                args.save_payload.write_text(json.dumps({'payload': payload, 'executionRequests': envelope['executionRequests']}, indent=2) + '\n')
        rows = []
        for label,serial in [('receiver_parallel',False),('receiver_serial',True)]:
            with node(args.reth, base, chain, label, serial) as (eth,engine):
                status = engine('engine_newPayloadV5', [payload, [], ZERO, envelope['executionRequests']])
                assert status['status'] == 'VALID' and status['latestValidHash'] == payload['blockHash'], status
                adopted = engine('engine_forkchoiceUpdatedV4', [fc(payload['blockHash']), None, None])
                assert adopted['payloadStatus']['status'] == 'VALID', adopted
                block = eth('eth_getBlockByHash', [payload['blockHash'],False])
                receipts = [eth('eth_getTransactionReceipt',[tx]) for tx in tx_hashes]
                assert block['transactions'] == tx_hashes and all(r['blockHash'] == block['hash'] for r in receipts)
                rows.append({'path':label,'status':status,'state_root':block['stateRoot'],'receipts_root':block['receiptsRoot'],
                             'block_access_list_hash':block['blockAccessListHash'],'receipt_statuses':[int(r['status'],16) for r in receipts],
                             'logs':sum(len(r['logs']) for r in receipts)})
        assert {k:v for k,v in rows[0].items() if k != 'path'} == {k:v for k,v in rows[1].items() if k != 'path'}
        print(json.dumps({'probe':'E06','binary_sha256':file_sha256(args.reth),'solar_artifact_sha256':file_sha256(args.compiled),
                          'client':version.splitlines()[:2], 'chain_id':CHAIN_ID,'genesis_hash':genesis_hash,
                          'trace_sha256':trace['trace_sha256'],'runtime_sha256':trace['runtime_sha256'],
                          'setup_commands':len(trace['setup']),'replay_commands':len(calls)-len(trace['setup']),
                          'transactions':tx_hashes,'bal_bytes':len(bal),'bal_sha256':hashlib.sha256(bal).hexdigest(),
                          'payload':payload['blockHash'],'receivers':rows}, indent=2))


if __name__ == '__main__':
    main()
