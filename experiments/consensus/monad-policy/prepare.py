"""Install the native feature probe into a checkout at the exact upstream revision."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MONAD = "4d03eac861510cb0c09f80221e55b5ac430d09d0"
EXECUTION = "833104bca023e02e7fa6fce0a47626c5b91c3372"


def git(directory, *args):
    return subprocess.check_output(["git", "-C", directory, *args], text=True).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    upstream = parser.parse_args().upstream.resolve()
    if git(upstream, "rev-parse", "HEAD") != MONAD or git(upstream/"monad-execution", "rev-parse", "HEAD") != EXECUTION:
        raise ValueError("expected the pinned MonadBFT and monad-execution checkouts")
    crate = upstream/"monad-eth-block-policy"
    test = crate/"tests/native_clob.rs"
    if test.exists() or git(upstream, "diff", "HEAD", "--", "Cargo.lock", "monad-eth-block-policy/Cargo.toml"):
        raise ValueError("use an untouched lockfile/package manifest and an unused test path")
    manifest = crate/"Cargo.toml"
    original = manifest.read_text()
    marker = "[dev-dependencies]\n"
    if original.count(marker) != 1:
        raise ValueError("unexpected upstream dependencies")
    addition = "clob-rs-core = { path = " + json.dumps(str(ROOT/"crates/clob-rs-core")) + " }\nserde_json.workspace = true\nmonad-eth-block-validator.workspace = true\n"
    subprocess.run(["git", "-C", upstream, "apply", "--check", HERE/"dependencies.patch"], check=True)
    subprocess.run(["git", "-C", upstream, "apply", HERE/"dependencies.patch"], check=True)
    manifest.write_text(original.replace(marker, marker + addition))
    test.parent.mkdir(exist_ok=True)
    shutil.copyfile(HERE/"native_clob.rs", test)


if __name__ == "__main__":
    main()
