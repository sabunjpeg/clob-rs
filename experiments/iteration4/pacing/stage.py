"""Apply an optional vote-pace control after the ordinary research harness has been staged."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
ORIGINAL = "6ff2cd4c09d31af3b629e5566efac63e44f00abdaa182c314ea996636ed91bbd"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("crate", type=Path, help="staged monad-clob-harness crate directory")
    args = parser.parse_args()
    source = args.crate.resolve() / "src"
    application = source / "application.rs"
    before = hashlib.sha256(application.read_bytes()).hexdigest()
    if before != ORIGINAL:
        raise ValueError(f"expected the original staged application {ORIGINAL}, found {before}")
    subprocess.run(["patch", "--batch", "--fuzz=0", "-p0", "-i", HERE / "application.patch"],
                   cwd=source, check=True)
    shutil.copyfile(HERE / "vote_pace.rs", source / "vote_pace.rs")


if __name__ == "__main__":
    main()
