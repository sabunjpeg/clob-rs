"""Plot paired timing observations from completed one-book runs."""

import argparse
import csv
import json
import math
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

from one_book import METHODS, PROFILES


def load(directory, phase):
    manifest = json.loads((directory / 'manifest.json').read_bytes())
    if manifest['status'] != 'complete' or manifest['phase'] != phase:
        raise ValueError(f'incomplete or wrong-phase run: {directory}')
    n = 3 if phase == 'pilot' else 1
    data = {}
    for line in (directory / 'observations.jsonl').read_text().splitlines():
        row = json.loads(line)
        key = (row['profile'], row['repetition'], row['runtime'], row['method'], row['workers'])
        if key in data or row['phase'] != phase:
            raise ValueError(f'duplicate or wrong-phase record: {key}')
        reference = manifest['profiles'][row['profile']]['v1']
        for field in ('trace_sha256', 'final_state_sha256', 'receipts_sha256', 'counts'):
            if row[field] != reference[field]:
                raise ValueError(f'inconsistent {field}: {key}')
        data[key] = row
    expected = {(p,r,*m) for p in PROFILES for r in range(1,n+1) for m in METHODS}
    if expected != set(data):
        raise ValueError('incomplete matrix')
    return data


def values(data, profile, method):
    rows = [r for (p,rep,*m),r in data.items() if p == profile and tuple(m) == method]
    rates, speedups = [], []
    for row in rows:
        seq = data[(profile,row['repetition'],method[0],'seq',1)]
        rates.append(row['counts']['completed_commands'] * 1e9 / row['elapsed_ns'])
        speedups.append(seq['elapsed_ns'] / row['elapsed_ns'])
    return rates, speedups


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('pilot', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--replication', type=Path)
    args = p.parse_args()
    pilot = load(args.pilot, 'pilot')
    replication = load(args.replication, 'reproduce') if args.replication else None
    args.output.mkdir(exist_ok=True,parents=True)
    fig, axes = plt.subplots(1,2,figsize=(10,4.2),sharey=True,layout='constrained')
    summaries = []
    labels = ['Native sequential','Native static, 2 workers','Native static, 4 workers',
              'EVM sequential','PEVM, 2 workers','PEVM, 4 workers']
    for ax,profile,title in zip(axes,PROFILES,['Balanced','Cancellation-heavy'],strict=True):
        for y,method in enumerate(METHODS):
            rates,speedups = values(pilot,profile,method)
            color = '#226a70' if method[0] == 'native' else '#ae542c'
            ax.plot([min(rates),max(rates)], [y,y], color=color, linewidth=2, zorder=1)
            ax.scatter([median(rates)], [y], color=color, s=36, zorder=3)
            replicated = None
            if replication:
                [replicated],_ = values(replication,profile,method)
                ax.scatter([replicated], [y-.18], color='#333333', marker='x', s=26,zorder=2)
            blocks = sorted(t for (name,rep,*m),row in pilot.items() if name==profile and tuple(m)==method
                            for t in row['block_ns'])
            tails = {f'block_p{q}_ms':blocks[math.ceil(q*len(blocks)/100)-1]/1e6 for q in (50,95,99)}
            summaries.append({'profile':profile,'runtime':method[0],'method':method[1],'workers':method[2],
                              'block_sample_count':len(blocks),**tails,'min_commands_s':min(rates),'median_commands_s':median(rates),'max_commands_s':max(rates),
                              'median_paired_speedup':median(speedups),'replication_commands_s':replicated})
        ax.set_xscale('log')
        ax.grid(True,axis='x',alpha=.2)
        ax.set_xlabel('Completed commands / second (log scale)')
        ax.set_title(title)
        ax.spines[['top','right','left']].set_visible(False)
    axes[0].set_yticks(range(len(labels)),labels)
    axes[0].invert_yaxis()
    lo,hi=min(a.get_xlim()[0] for a in axes),max(a.get_xlim()[1] for a in axes)
    for ax in axes: ax.set_xlim(lo,hi)
    fig.suptitle('One-book execution on identical archived traces',fontsize=14)
    caption='Dot and line give median and observed range over three paired repetitions per fixed trace.'
    if replication: caption+=' Cross marks one independent repetition.'
    fig.supxlabel(caption,fontsize=8)
    fig.savefig(args.output/'one-book.png',dpi=180)
    plt.close(fig)
    with (args.output/'summary.csv').open('w',newline='') as f:
        writer = csv.DictWriter(f,fieldnames=list(summaries[0]))
        writer.writeheader(); writer.writerows(summaries)


if __name__ == '__main__':
    main()
