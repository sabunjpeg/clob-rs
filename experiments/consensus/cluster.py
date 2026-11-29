#!/usr/bin/env python3
"""Exercise four dshulyak/hotstuff2 example processes on loopback."""
import argparse
import gzip
import hashlib
import json
import os
import signal
import socket
import sqlite3
import subprocess
import tempfile
import time
from contextlib import closing
from pathlib import Path

SOURCE = '9c0694bae302c062609e425436fad4cf710b7fd7'


def committed_prefix(db, height):
    if not db.exists():
        return None
    with closing(sqlite3.connect(f'{db.as_uri()}?mode=ro', uri=True, timeout=1)) as con:
        con.execute('BEGIN')
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='safety'").fetchone():
            return None
        tip = con.execute('SELECT commit_height FROM safety').fetchone()
        if not tip or tip[0] < height:
            return None
        rows = con.execute('SELECT height, hex(block_id), hex(block_prev) FROM history WHERE height <= ? ORDER BY height', (height,)).fetchall()
        if len(rows) != height + 1 or any(row[0] != i for i, row in enumerate(rows)):
            raise ValueError('incomplete prefix')
        if any(rows[i][2] != rows[i - 1][1] for i in range(1, len(rows))):
            raise ValueError('parent hash mismatch')
        digest = hashlib.sha256(json.dumps(rows, separators=(',', ':')).encode()).hexdigest()
        return {'tip': tip[0], 'prefix_height': height, 'block_id': rows[-1][1], 'prefix_sha256': digest}


def observe_trace(path, digest, bench, expected, evidence):
    observations = []
    for i in range(4):
        db = path / f'node{i}' / 'history.db'
        with closing(sqlite3.connect(f'{db.as_uri()}?mode=ro', uri=True)) as con:
            row = con.execute('SELECT height FROM history WHERE hex(block_id) = ? AND height <= (SELECT commit_height FROM safety)', (digest.upper(),)).fetchone()
        if row is None:
            raise ValueError(f'node {i} never committed the trace ID')
        prefix = committed_prefix(db, row[0])
        if prefix['block_id'].lower() != digest:
            raise ValueError('committed block identity changed')
        # Fresh engine and input file for each replica observation.
        trace = path / f'node{i}' / 'trace.json'
        trace.write_bytes((path / 'trace.json').read_bytes())
        result = json.loads(subprocess.check_output([bench, '--replay', trace]))
        for key, value in expected.items():
            if result[key] != value:
                raise ValueError(f'node {i}: {key} did not match the archived expectation')
        observations.append({'node': i, 'commit': prefix, 'replay': result})
    if len({(obs['commit']['prefix_height'], obs['commit']['prefix_sha256']) for obs in observations}) != 1:
        raise ValueError('replicas disagree on trace commitment')
    evidence['post_commit_observers'] = observations


def run(binary, path, timeout, evidence, bench, archive):
    processes = {}
    environment = {**os.environ, 'TOKIO_WORKER_THREADS': '1', 'RUST_LOG': 'warn'}
    digest = None
    if bench:
        raw = gzip.decompress((archive / 'trace-41.json.gz').read_bytes())
        digest = hashlib.sha256(raw).hexdigest()
        seed = json.loads((archive / 'run.json').read_bytes())['seeds'][0]
        expected = {key: seed['runs'][0][key] for key in ('final_state_sha256', 'receipts_sha256', 'counts', 'final_resting_orders')}
        expected.update(trace_sha256=seed['trace_sha256'], initial_state_sha256=seed['initial_state_sha256'], invariants_passed=True)
        if expected['trace_sha256'] != digest:
            raise ValueError('input byte digest differs from archive')
        (path / 'trace.json').write_bytes(raw)
        evidence.update(trace_sha256=digest, observer_binary_sha256=hashlib.sha256(bench.read_bytes()).hexdigest())
    subprocess.run([binary, 'generate', '-d', path, '-n', '4'], check=True, env=environment)
    evidence['public_keys_sha256'] = hashlib.sha256((path / 'public_keys').read_bytes()).hexdigest()
    sockets = [socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(4)]
    try:
        for sock in sockets:
            sock.bind(('127.0.0.1', 0))
        endpoints = [f'127.0.0.1:{s.getsockname()[1]}' for s in sockets]
    finally:
        for sock in sockets:
            sock.close()
    (path / 'peers').write_text('\n'.join(endpoints) + '\n')
    evidence['endpoints'] = endpoints

    def start(i):
        command = [str(binary), '-i', f'node{i}', 'run', '-l', endpoints[i], '-d', f'node{i}', '-k', f'{i}.key', '-p', 'public_keys', '--peer-list', 'peers']
        evidence.setdefault('launches', []).append(command[1:])
        node_env = environment.copy()
        node_env.pop('CLOB_FIRST_PROPOSAL_SHA256', None)
        if i == 0 and digest:
            node_env['CLOB_FIRST_PROPOSAL_SHA256'] = digest
        with (path / f'node{i}.log').open('ab') as log:
            processes[i] = subprocess.Popen(command, cwd=path, env=node_env, stdout=log, stderr=subprocess.STDOUT)

    def wait_for(label, active, height):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            observations = []
            for i in active:
                if processes[i].poll() is not None:
                    raise RuntimeError(f'node {i} exited {processes[i].returncode}')
                row = committed_prefix(path / f'node{i}' / 'history.db', height)
                if row is not None:
                    observations.append({'node': i, **row})
            if len(observations) == len(active):
                if len({o['prefix_sha256'] for o in observations}) != 1:
                    raise ValueError(f'{label}: differing committed histories')
                evidence.setdefault('checkpoints', {})[label] = observations
                return max(o['tip'] for o in observations)
            time.sleep(.03)
        raise TimeoutError(f'{label}: no common committed prefix of height {height}')

    try:
        for i in range(4):
            start(i)
        tip = wait_for('healthy', range(4), 5)
        processes[3].kill()
        processes[3].wait(timeout=5)
        evidence['interrupted_node'] = 3
        # Take a post-stop upper bound so progress cannot be credited to old blocks.
        tip = max(tip, *(committed_prefix(path / f'node{i}' / 'history.db', 5)['tip'] for i in range(4)))
        evidence['max_tip_after_stop'] = tip
        tip = wait_for('one_offline', range(3), tip + 5)
        start(3)
        wait_for('recovered', range(4), tip + 5)
        if bench:
            observe_trace(path, digest, bench, expected, evidence)
    finally:
        for p in processes.values():
            if p.poll() is None:
                p.send_signal(signal.SIGINT)
        for p in processes.values():
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('binary', type=Path)
    cli.add_argument('output', type=Path)
    cli.add_argument('--timeout', type=int, default=60, help='seconds per checkpoint')
    cli.add_argument('--observer', type=Path, help='pinned clob-rs-bench binary; requires an instrumented proposal source')
    cli.add_argument('--archive', type=Path, default=Path('results/examples/native-smoke'))
    args = cli.parse_args()
    binary = args.binary.resolve()
    evidence = {'expected_upstream_revision': SOURCE, 'binary_sha256': hashlib.sha256(binary.read_bytes()).hexdigest(), 'timeout_seconds_per_phase': args.timeout, 'scope': 'consensus block identity, four local QUIC processes, random proposal IDs' if not args.observer else 'consensus with an application input ID; independent post-commit observers'}
    with args.output.open('x') as output, tempfile.TemporaryDirectory(prefix='clob-quic-') as tmp:
        try:
            run(binary, Path(tmp), args.timeout, evidence, args.observer.resolve() if args.observer else None, args.archive)
            evidence['status'] = 'complete'
        except Exception as exc:
            evidence.update(status='failed', error=str(exc))
            evidence['log_tails'] = {p.name: p.read_text(errors='replace').splitlines()[-5:] for p in Path(tmp).glob('node*.log')}
            raise
        finally:
            json.dump(evidence, output, indent=2)
            output.write('\n')


if __name__ == '__main__':
    main()
