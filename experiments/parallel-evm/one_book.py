"""Check v1 projections and run the frozen one-book cross-runtime pilot."""

import argparse
import datetime as dt
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import sys
import tempfile

from pevm_probe import digest, queries, snapshot
from trace_inputs import artifact

ROOT = Path(__file__).resolve().parents[2]
PROFILES = ('native-smoke', 'cancel-heavy')
METHODS = (('native', 'seq', 1), ('native', 'static', 2), ('native', 'static', 4),
           ('evm', 'seq', 1), ('evm', 'parallel', 2), ('evm', 'parallel', 4))
ORDER_SEED = 721031


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def call(cmd):
    result = subprocess.run(cmd, text=True, capture_output=True)
    if result.returncode or result.stderr.strip():
        raise RuntimeError(f'{cmd[0]} exited {result.returncode}: {result.stderr[-3000:]}')
    return json.loads(result.stdout)


def measured_call(cmd):
    # wait4 returns this subprocess's peak RSS and total CPU across all worker threads.
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        with subprocess.Popen(cmd, stdout=stdout, stderr=stderr) as child:
            _, status, usage = os.wait4(child.pid, 0)
            child.returncode = os.waitstatus_to_exitcode(status)
        stderr.seek(0)
        diagnostic = stderr.read().decode()
        if child.returncode or diagnostic.strip():
            raise RuntimeError(f'{cmd[0]} exited {child.returncode}: {diagnostic[-3000:]}')
        stdout.seek(0)
        result = json.load(stdout)
    return result, {'whole_process_cpu_s':usage.ru_utime + usage.ru_stime,
                    'whole_process_peak_rss_kib':usage.ru_maxrss}


def ordered(obj, names):
    return {name:obj[name] for name in names.split()}


def v1_receipts(values):
    result = []
    for rec in values:
        row = ordered(rec, 'position id outcome')
        if isinstance(row['outcome'],dict) and 'Placed' in row['outcome']:
            p = ordered(row['outcome']['Placed'], 'fills rested expired')
            p['fills'] = [ordered(f, 'maker price quantity') for f in p['fills']]
            row['outcome'] = {'Placed':p}
        result.append(row)
    return result


def project_snapshot(state):
    [book] = state['books']
    assert state['version'] == 2
    accounts = {}
    for owner in sorted(state['accounts'], key=int):
        a = state['accounts'][owner]
        accounts[owner] = {asset:ordered(a[asset], 'available reserved') for asset in ('base','quote')}
    return {'version':1,'market':1,'base_asset':1,'quote_asset':2,'base_units_per_lot':1,
            'quote_units_per_tick_lot':1,'supply':state['supply'],'next_sequence':book['next_sequence'],
            'accounts':accounts,'orders':[ordered(o,'id owner side price remaining sequence') for o in book['orders']],
            'used_ids':state['used_ids']}


def prepare(folder, profile, compiled, bins):
    directory = ROOT / 'results/examples' / profile
    raw = gzip.decompress((directory/'trace-41.json.gz').read_bytes())
    src = json.loads(raw)
    path = folder / f'{profile}-v1.json'; path.write_bytes(raw)
    oracle = call([bins['v1'],'--replay',str(path)])
    assert oracle['trace_sha256'] == sha(path) and oracle['invariants_passed']
    archive = json.loads((directory/'run.json').read_bytes())['seeds'][0]
    for key in ('initial_state_sha256','trace_sha256'):
        assert oracle[key] == archive[key]
    for key in ('final_state_sha256','receipts_sha256'):
        assert oracle[key] == archive['runs'][0][key]
    def in_book(command):
        return {'market':0,'command':command}
    v2 = {'version':2,'markets':1,'seed':src['seed'],'funding':src['funding'],
          'initial':[in_book({'Place':p}) for p in src['initial_orders']],
          'batches':[[in_book(c) for c in b] for b in src['batches']]}
    native_input = folder / f'{profile}-v2.json'
    native_input.write_text(json.dumps(v2, separators=(',',':')))
    # Query the initialized scheduler with a guaranteed UnknownOrder cancellation.
    # Rejecting it leaves the complete exchange state unchanged.
    one_step = dict(v2, batches=[[in_book({'Cancel':{'id':2**64-1,'owner':src['funding'][0]['owner']}})]])
    assert all(p['id'] != 2**64-1 for p in src['initial_orders'])
    initial_path=folder/f'{profile}-initial.json'; initial_path.write_text(json.dumps(one_step))
    initial=call([bins['schedule'],'replay',str(initial_path),'seq','1'])
    assert initial['receipts'][0]['receipt']['outcome'] == {'Rejected':'UnknownOrder'}
    assert digest(project_snapshot(initial['state'])) == oracle['initial_state_sha256']
    assert initial['initial_state_sha256'] == initial['state_sha256']
    reference=call([bins['schedule'],'replay',str(native_input),'static','4'])
    assert reference['initial_state_sha256'] == initial['initial_state_sha256']
    assert digest(project_snapshot(reference['state'])) == oracle['final_state_sha256']
    assert all(v['market']==0 for v in reference['receipts'])
    projected = v1_receipts([v['receipt'] for v in reference['receipts']])
    assert digest(projected) == oracle['receipts_sha256']
    owners,ids,getters=queries(src,compiled['hashes'])
    evm_input=folder/f'{profile}-pevm.json'
    evm_input.write_text(json.dumps({'runtime':compiled['bin-runtime'],'funding':src['funding'],
            'initial_orders':src['initial_orders'],'batches':src['batches'],'getters':getters},separators=(',',':')))
    return {'v1':oracle,'v2':ordered(reference,'initial_state_sha256 state_sha256 receipts_sha256'),
            'v2_input':str(native_input),'v2_trace_sha256':sha(native_input),'evm_input':str(evm_input),
            'evm_input_sha256':sha(evm_input),'ids':ids,'owners':owners,'batches':len(src['batches'])}


def observe(phase, profile, repetition, runtime, method, workers, spec, bins):
    if runtime=='native':
        obs,resources=measured_call([bins['schedule'],'measure',spec['v2_input'],method,str(workers)])
        assert all(obs[k]==v for k,v in spec['v2'].items())
        assert obs['trace_sha256']==spec['v2_trace_sha256']
        assert obs['counts']['commands']==spec['v1']['counts']['completed_commands']
        gas=None
    else:
        obs,resources=measured_call([bins['pevm'],spec['evm_input'],'seq' if method=='seq' else str(workers)])
        getters=[f'1 {data} 0' for data in obs['getters']]
        assert digest(snapshot(getters,spec['owners'],spec['ids'])) == spec['v1']['final_state_sha256']
        assert digest(v1_receipts(obs['receipts'])) == spec['v1']['receipts_sha256']
        gas=obs['gas']
    assert len(obs['block_ns'])==spec['batches'] and min(obs['block_ns'])>0
    assert obs['elapsed_ns']>=sum(obs['block_ns'])
    return {'phase':phase,'profile':profile,'repetition':repetition,'runtime':runtime,'method':method,'workers':workers,
            'trace_sha256':spec['v1']['trace_sha256'],'initial_state_sha256':spec['v1']['initial_state_sha256'],
            'final_state_sha256':spec['v1']['final_state_sha256'],'receipts_sha256':spec['v1']['receipts_sha256'],
            'counts':spec['v1']['counts'],**resources,'elapsed_ns':obs['elapsed_ns'],'block_ns':obs['block_ns'],'gas':gas}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('phase', choices=['check','pilot','reproduce'])
    p.add_argument('out',type=Path,help='fresh result directory')
    p.add_argument('compiled',type=Path); p.add_argument('v1');p.add_argument('schedule');p.add_argument('pevm')
    args=p.parse_args()
    bins={k:str(Path(getattr(args,k)).resolve()) for k in ('v1','schedule','pevm')}
    compiled = artifact(args.compiled)
    args.out.mkdir(exist_ok=False,parents=True)
    def git(*args):
        return subprocess.check_output(['git',*args],cwd=ROOT,text=True).strip()
    def utc():
        return dt.datetime.now(dt.timezone.utc).isoformat()
    cpuinfo=Path('/proc/cpuinfo').read_text().splitlines()
    report={'status':'incomplete','phase':args.phase,'start_utc':utc(),'command':sys.argv,
            'source_sha':git('rev-parse','HEAD'),
            'pevm_source':'e94b0e3df9c0c1b983ed3e4d78b3aefb0b5b7cc0',
            'upstream_lock_sha256':'dd1176f4bb7b5aea60292ce4d0df130f231d563b5c546d8a2b13bc0759b63ceb',
            'rust_toolchain':(ROOT/'rust-toolchain.toml').read_text(),'tracked_dirty':bool(git('status','--porcelain','-uno')),
            'binaries_sha256':{k:sha(v) for k,v in bins.items()},'solar_artifact_sha256':sha(args.compiled),
            'runtime_bytecode_sha256':hashlib.sha256(bytes.fromhex(compiled['bin-runtime'])).hexdigest(),
            'profiles':{},'order_seed':ORDER_SEED,'platform':platform.platform(),'python':platform.python_version(),
            'cpu_model':next(line.split(':')[1].strip() for line in cpuinfo if line.startswith('model name')),
            'cpu_max':Path('/sys/fs/cgroup/cpu.max').read_text().strip(),
            'memory_max':Path('/sys/fs/cgroup/memory.max').read_text().strip(),'affinity':sorted(os.sched_getaffinity(0))}
    manifest=args.out/'manifest.json'
    def write():
        manifest.write_text(json.dumps(report,indent=2)+'\n')
    write()
    try:
        with tempfile.TemporaryDirectory() as temp, (args.out/'observations.jsonl').open('x') as stream:
            specs={}
            for profile in PROFILES:
                spec=specs[profile]=prepare(Path(temp),profile,compiled,bins)
                report['profiles'][profile]={k:spec[k] for k in ('v1','v2','v2_trace_sha256','evm_input_sha256')}
            write()
            order=random.Random(ORDER_SEED + int(args.phase=='reproduce'))
            repetitions={'check':0,'pilot':3,'reproduce':1}[args.phase]
            for rep in range(1,repetitions+1):
                for profile in PROFILES:
                    methods=list(METHODS); order.shuffle(methods)
                    for runtime,method,workers in methods:
                        row=observe(args.phase,profile,rep,runtime,method,workers,specs[profile],bins)
                        stream.write(json.dumps(row,separators=(',',':'))+'\n'); stream.flush()
        report['status']='complete'
    except BaseException as exc:
        report.update(status='failed',error=repr(exc)); raise
    finally:
        report['end_utc']=utc(); write()


if __name__ == '__main__':
    main()
