"""Run the shared four-validator correctness exercise at the explicitly selected research pace."""
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "experiments/iteration3/comparison"))
from cluster_c import MonadNodes as StandardNodes, archive_public, common


class MonadNodes(StandardNodes):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.env["CLOB_RESEARCH_VOTE_PACE_MS"] = os.environ["MONAD_PROFILE_QUALIFIER_PACE_MS"]
