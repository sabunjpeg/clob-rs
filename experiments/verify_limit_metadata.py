"""Reproduce the missing cgroup-file regression in both correctness entry points."""
import runpy
import sys
from pathlib import Path
from unittest.mock import patch


def main():
    root = Path(__file__).resolve().parent
    for script in (root / "evm/verify.py", root / "scheduling/pilot.py"):
        sys.path.insert(0, str(script.parent))
        try:
            read_limit = runpy.run_path(str(script))["cgroup_limit"]
        finally:
            sys.path.pop(0)
        with patch.object(Path, "read_text", return_value="400000 100000\n"):
            assert read_limit("cpu.max") == "400000 100000"
        with patch.object(Path, "read_text", side_effect=FileNotFoundError):
            assert read_limit("cpu.max") is None
            assert read_limit("memory.max") is None
    print("Both correctness entry points retain available limits and handle missing cgroup files")


if __name__ == "__main__":
    main()
