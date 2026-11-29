"""Produce four-book estimates using matched seed-level observations."""

import argparse
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from four_books import CASES, METHODS, SEEDS


def rows(path, phase):
    header = json.loads((path/'manifest.json').read_bytes())
    if header['status'] != 'complete' or header['phase'] != phase or header['tracked_dirty']:
        raise ValueError(f'wrong experiment revision, status or phase in {path}')
    result = {}
    expected = {(c,s,*m) for c in CASES for s in SEEDS for m in METHODS}
    for line in (path/'observations.jsonl').read_text().splitlines():
        row = json.loads(line)
        key = tuple(row[k] for k in ('scenario','seed','runtime','method','workers'))
        if key in result or row['elapsed_ns'] <= 0:
            raise ValueError(f'invalid observation {key}')
        result[key] = row
    if set(result) != expected:
        raise ValueError('incomplete matrix')
    return result


def rates(data,scenario,method):
    values = [data[scenario,seed,*method] for seed in SEEDS]
    return np.array([r['counts']['commands'] * 1e9 / r['elapsed_ns'] for r in values])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('primary',type=Path);parser.add_argument('replication',type=Path);parser.add_argument('out',type=Path)
    args=parser.parse_args();args.out.mkdir(exist_ok=True,parents=True)
    primary=rows(args.primary,'primary'); replication=rows(args.replication,'reproduce')
    for (scenario,seed,*_),row in primary.items():
        ref=primary[scenario,seed,'native','seq',1]
        counterpart=replication[scenario,seed,row['runtime'],row['method'],row['workers']]
        for field in ('counts','trace_sha256','initial_state_sha256','state_sha256','receipts_sha256'):
            if row[field] != ref[field] or row[field] != counterpart[field]:
                raise ValueError(f'semantic disagreement: {scenario}/{seed}/{field}')
    rng=np.random.default_rng(93317)
    indices=rng.integers(0,len(SEEDS),size=(10000,len(SEEDS)))
    def summary(values):
        medians=np.median(values[indices],axis=1)
        return np.median(values),*np.percentile(medians,[2.5,97.5])
    methods=[]; ratios=[]
    for scenario in CASES:
        for method in METHODS:
            speed=rates(primary,scenario,method); fresh=rates(replication,scenario,method)
            m,lo,hi=summary(speed)
            baseline=rates(primary,scenario,(method[0],'seq',1))
            spec = {'scenario':scenario,'runtime':method[0],'method':method[1],'workers':method[2]}
            methods.append(dict(spec,median_commands_s=m,lower_95=lo,upper_95=hi,
                                median_paired_speedup=np.median(speed/baseline),independent_commands_s=np.median(fresh)))
        for workers in (1,2,4):
            native = ('native','static' if workers>1 else 'seq',workers)
            evm = ('evm','parallel' if workers>1 else 'seq',workers)
            ratio = rates(primary,scenario,native)/rates(primary,scenario,evm)
            r,lo,hi=summary(ratio)
            replicated=np.median(rates(replication,scenario,native)/rates(replication,scenario,evm))
            ratios.append(dict(scenario=scenario,workers=workers,median_native_to_evm=r,lower_95=lo,upper_95=hi,
                               independent_median=replicated))
    for name,records in [('methods',methods),('ratios',ratios)]:
        with (args.out/f'{name}.csv').open('w',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(records[0]),lineterminator="\n");writer.writeheader();writer.writerows(records)
    fig,axes=plt.subplots(1,2,figsize=(9.5,4),layout='constrained')
    colors={'uniform':'#246a73','hot':'#a75430','shared':'#655491'}
    labels={'uniform':'Uniform','hot':'Hot market','shared':'Shared owners'}
    x=np.arange(3); slots=np.array([0,1,2])
    for i,scenario in enumerate(CASES):
        obs=[r for r in ratios if r['scenario']==scenario]
        m=np.array([r['median_native_to_evm'] for r in obs]);lo=np.array([r['lower_95'] for r in obs]);hi=np.array([r['upper_95'] for r in obs]);shift=(i-1)*.15
        axes[0].errorbar(x+shift,m,yerr=[m-lo,hi-m],fmt='o',capsize=3,color=colors[scenario],label=labels[scenario])
        rv=[r['independent_median'] for r in obs]
        axes[0].scatter(x+shift,rv,color=colors[scenario],marker='x',s=27)
    for method,offset,color,label in [(('native','static',4),-.14,'#246a73','Native static'),(('evm','parallel',4),.14,'#a75430','PEVM')]:
        for i,scenario in enumerate(CASES):
            base=(method[0],'seq',1)
            speed=rates(primary,scenario,method)/rates(primary,scenario,base)
            m,lo,hi=summary(speed)
            axes[1].errorbar(i+offset,m,yerr=[[m-lo],[hi-m]],fmt='o',capsize=3,color=color,label=label if i==0 else None)
            rv=np.median(rates(replication,scenario,method)/rates(replication,scenario,base))
            axes[1].scatter(i+offset,rv,color=color,marker='x',s=27)
    axes[0].set(xticks=slots,xticklabels=['1','2','4'],xlabel='Execution workers',ylabel='Native / EVM throughput ratio',title='Matched runtime comparison',yscale='log')
    axes[1].set(xticks=slots,xticklabels=['Uniform','Hot market','Shared owners'],ylabel='4-worker / sequential throughput',title='Within-runtime scaling')
    for ax in axes:
        ax.axhline(1,color='#777777',lw=.8,ls='--');ax.grid(axis='y',alpha=.18);ax.legend(frameon=False,fontsize=8)
        ax.spines[['top','right']].set_visible(False)
    fig.suptitle('Four books with shared collateral',fontsize=14)
    fig.supxlabel('Dots show six-seed medians with paired 95% bootstrap intervals. Crosses show independent rerun medians.',fontsize=8)
    fig.savefig(args.out/'four-books.png',dpi=180);plt.close(fig)


if __name__=='__main__':
    main()
