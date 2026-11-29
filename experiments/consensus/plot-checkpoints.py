#!/usr/bin/env python3
"""Plot raw per-process commit heights from the unmodified QUIC probe."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('report', type=Path)
parser.add_argument('output', type=Path)
args = parser.parse_args()
report = json.loads(args.report.read_bytes())
if report['status'] != 'complete':
    raise SystemExit('complete functional run required')
phases = ['healthy', 'one_offline', 'recovered']
fig, ax = plt.subplots(figsize=(7.2, 3.8), layout='constrained')
for node_color, node in zip(['#2166ac', '#1b7837', '#b35806', '#762a83'], range(4)):
    for x, phase in enumerate(phases):
        rows = [row for row in report['checkpoints'][phase] if row['node'] == node]
        if rows:
            ax.scatter(x + (node - 1.5) * .07, rows[0]['tip'], color=node_color, s=42,
                       label=f'Node {node}' if x == 0 else None, zorder=3)
for x, phase in enumerate(phases):
    height = report['checkpoints'][phase][0]['prefix_height']
    ax.hlines(height, x - .18, x + .18, color='#303030', linestyle='dashed', linewidth=1.2,
              label='Verified prefix' if x == 0 else None)
ax.set_xticks(range(3), ['All online', 'Node 3 offline', 'Node 3 restarted'])
ax.set_ylim(bottom=0)
ax.set_ylabel('Persisted commit height (blocks)')
ax.set_title('Committed histories during one four-process recovery check')
ax.yaxis.grid(alpha=.2)
ax.legend(ncol=5, loc='upper center', bbox_to_anchor=(.5, -.10), fontsize=8, frameon=False)
matplotlib.rcParams['svg.hashsalt'] = 'clob-rs-consensus-checkpoints-v1'
fig.savefig(args.output, metadata={'Date': None})
