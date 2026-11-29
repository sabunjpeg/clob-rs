"""Compare native market partitioning and PEVM on identical four-book shared-collateral traces."""

import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import sys
import tempfile

from one_book import ROOT, call, measured_call, sha, v1_receipts
from pevm_probe import chunks, digest

CASES = ('uniform', 'hot', 'shared')
SEEDS = (41,43,47,53,59,61)
METHODS = (('native','seq',1),('native','static',2),('native','static',4),('native','dag',4),
           ('evm','seq',1),('evm','parallel',2),('evm','parallel',4))
ORDER_SEED = 366142


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


def pevm_rows(out):
    blocks = []
    for block in out.rstrip('\n').split('\n\n'):
        rows = []
        previous = 0
        for line in block.splitlines():
            status, data, cumulative, *logs = line.split(' ')
            gas = int(cumulative)
            assert status in ('0','1') and gas >= previous
            rows.append({'ok':status=='1','output':data,'gas':gas-previous,'logs':logs})
            previous = gas
        blocks.append(rows)
    return blocks


def sender(entry):
    args = next(iter(entry['command'].values()))
    return '0x' + '42'*12 + args['owner'].to_bytes(8,'big').hex()


def check_transitions(trace, payload, sdk, oracle, binary, folder):
    initial = trace.get('initial',[])
    setup = list(payload['setup'])
    for i,entry in enumerate(initial, start=len(trace['funding'])):
        setup[i] = sender(entry) + ' ' + setup[i]
    commands = [[sender(e)+' '+call_data for e,call_data in zip(batch,encoded,strict=True)]
                for batch,encoded in zip(sdk.ordered(trace),payload['batches'],strict=True)]
    query = chunks(payload['queries'],128)
    sections = [chunks(setup,128),query,commands,query]
    all_blocks = [b for section in sections for b in section]
    input_path = folder/'pevm-calldata.txt'
    input_path.write_text(payload['runtime']+'\n'+'\n\n'.join('\n'.join(b) for b in all_blocks))
    proc = subprocess.run([binary,str(input_path),'4'],capture_output=True,text=True)
    if proc.returncode or proc.stderr:
        raise RuntimeError(f'PEVM status {proc.returncode}, diagnostic: {proc.stderr[-1500:]}')
    rows = pevm_rows(proc.stdout)
    assert list(map(len,rows)) == list(map(len,all_blocks))
    sections_out=[]
    for section in sections:
        sections_out.append([line for block in rows[:len(section)] for line in block])
        del rows[:len(section)]
    setup_rows, genesis, command_rows, final = sections_out
    assert all(r['ok'] for r in setup_rows)
    state = sdk.snapshot(trace,final)
    receipts = sdk.receipts(trace,command_rows)
    assert digest(sdk.snapshot(trace,genesis)) == oracle['initial_state_sha256']
    assert state == oracle['state'] and receipts == oracle['receipts']
    assert digest(state) == oracle['state_sha256'] and digest(receipts) == oracle['receipts_sha256']
    return {'transactions_checked':sum(map(len,all_blocks)),'gas':sum(v['gas'] for v in command_rows),
            'fallback':False,'workers':4}


def observation(trace, payload, sdk, oracle, path, plan, bins, method):
    runtime, name, workers = method
    if runtime == 'native':
        obs,resources = measured_call([bins['schedule'],'measure',str(path),name,str(workers)])
        for k in ('state_sha256','receipts_sha256','initial_state_sha256','trace_sha256','counts'):
            assert obs[k] == oracle[k],k
        gas=None
    else:
        obs,resources = measured_call([bins['measure'],str(plan), 'seq' if name=='seq' else str(workers)])
        recs = v1_receipts([r['receipt'] for r in obs['receipts']])
        actual = [{'market':r['market'],'receipt':v} for r,v in zip(obs['receipts'],recs,strict=True)]
        final=sdk.snapshot(trace,[{'ok':True,'output':s,'logs':[]} for s in obs['getters']])
        assert digest(final)==oracle['state_sha256'] and digest(actual)==oracle['receipts_sha256']
        gas=obs['gas']
    assert len(obs['block_ns'])==len(trace['batches']) and obs['elapsed_ns']>=sum(obs['block_ns'])
    return {'runtime':runtime,'method':name,'workers':workers,'elapsed_ns':obs['elapsed_ns'],
            'block_ns':obs['block_ns'],'gas':gas,**resources}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('phase',choices=['check','primary','reproduce'])
    p.add_argument('out',type=Path); p.add_argument('compiled',type=Path)
    p.add_argument('probe');p.add_argument('measure');p.add_argument('schedule')
    p.add_argument('--adapter',type=Path,default=ROOT/'experiments/evm/markets/adapter.py')
    p.add_argument('--generator',type=Path,default=ROOT/'experiments/scheduling/generate.py')
    p.add_argument('--check-fixture', type=Path, help='include a directed v2 fixture in the correctness gate')
    args=p.parse_args()
    if args.check_fixture and args.phase != 'check':
        p.error('--check-fixture is only valid in the correctness phase')
    sdk=module('abi_v2',args.adapter)
    generator=module('schedule_generator',args.generator)
    bins={k:str(Path(getattr(args,k)).resolve()) for k in ('probe','measure','schedule')}
    contract=next(v for k,v in json.loads(args.compiled.read_bytes())['contracts'].items() if k.endswith(':ExchangeV2'))
    args.out.mkdir(parents=True,exist_ok=False)
    def utc(): return dt.datetime.now(dt.timezone.utc).isoformat()
    def git(*args):return subprocess.check_output(['git',*args],cwd=ROOT,text=True).strip()
    manifest={'status':'incomplete','phase':args.phase,'source_sha':git('rev-parse','HEAD'),
              'tracked_dirty':bool(git('status','--porcelain','-uno')),'command':sys.argv,'start_utc':utc(),
              'order_seed':ORDER_SEED,'pevm_revision':'e94b0e3df9c0c1b983ed3e4d78b3aefb0b5b7cc0',
              'runtime_sha256':hashlib.sha256(bytes.fromhex(contract['bin-runtime'])).hexdigest(),
              'sha256':{k:sha(v) for k,v in dict(**bins,adapter=args.adapter,generator=args.generator,compiled=args.compiled).items()},
              'cpu_max':Path('/sys/fs/cgroup/cpu.max').read_text().strip(),'memory_max':Path('/sys/fs/cgroup/memory.max').read_text().strip(),
              'cpu_model':next(s.split(':')[1].strip() for s in Path('/proc/cpuinfo').read_text().splitlines() if s.startswith('model name')),
              'os':platform.platform(),'python':platform.python_version(),'affinity':sorted(os.sched_getaffinity(0))}
    def save(): (args.out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    save()
    try:
        with tempfile.TemporaryDirectory() as tmp,(args.out/'observations.jsonl').open('x') as stream:
            folder=Path(tmp)
            rng=random.Random(ORDER_SEED + int(args.phase=='reproduce'))
            scenarios=list(generator.SCENARIOS) if args.phase=='check' else CASES
            cells=[(scenario,seed) for scenario in scenarios for seed in SEEDS]
            rng.shuffle(cells)
            if args.check_fixture:
                cells.append(('directed', None))
            for scenario,seed in cells:
                path=folder/'trace.json'
                if scenario == 'directed':
                    path.write_bytes(args.check_fixture.read_bytes())
                else:
                    generator.write_trace(path,scenario,seed)
                trace=json.loads(path.read_bytes());payload=sdk.prepare(trace,contract)
                reference=call([bins['schedule'],'replay',str(path),'seq','1'])
                assert sha(path) == reference['trace_sha256']
                plan=folder/'input.json'
                plan.write_text(json.dumps({'runtime':payload['runtime'],'funding':trace['funding'],'initial':trace['initial'],
                                 'batches':sdk.ordered(trace),'getters':payload['queries']},separators=(',',':')))
                def emit(fields):
                    base={k:reference[k] for k in ('seed','trace_sha256','initial_state_sha256','state_sha256','receipts_sha256','counts')}
                    stream.write(json.dumps(dict(base,scenario=scenario,**fields),separators=(',',':'))+'\n');stream.flush()
                if args.phase=='check':
                    emit(check_transitions(trace,payload,sdk,reference,bins['probe'],folder))
                else:
                    methods=list(METHODS);rng.shuffle(methods)
                    for method in methods:
                        emit(observation(trace,payload,sdk,reference,path,plan,bins,method))
        manifest['status']='complete'
    except BaseException as exc:
        manifest.update(status='failed',error=repr(exc));raise
    finally:
        manifest['end_utc']=utc();save()


if __name__ == '__main__':
    main()
