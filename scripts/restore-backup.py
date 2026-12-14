"""Reads a nightly backup (server/deploy/backup.sh) back, to check it or to start Natro on it.

    python scripts/restore-backup.py BACKUP [INTO]

BACKUP: a natro-YYYY-MM-DD.tar.gz.age (decrypted with age and the key in %LOCALAPPDATA%\\Natro\\backup-key.txt, or
--key) or an older unencrypted .tar.gz. INTO: where to unpack it (a new folder; by default a temporary one, deleted
after the check). It checks that memory/ is there and every JSON file reads, and says what it holds. To start Natro
on it, copy INTO's contents to the top of the VPS's checkout (NATRO_HOME) with the service stopped.
"""
import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

DEFAULT_KEY = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Natro" / "backup-key.txt"


def read(backup, key):
    """The backup's tar.gz bytes, decrypted if it's age-encrypted."""
    if backup.suffix != ".age":
        return backup.read_bytes()
    age = shutil.which("age")
    if not age:
        sys.exit("age isn't installed (winget install FiloSottile.age).")
    if not key.exists():
        sys.exit(f"No key at {key}: the backup can't be read without it.")
    done = subprocess.run([age, "--decrypt", "-i", str(key), str(backup)], capture_output=True)
    if done.returncode:
        sys.exit(f"age couldn't decrypt it: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


def check(folder):
    """Problems with an unpacked backup, as lines (none: fine)."""
    problems = []
    if not (folder / "memory").is_dir():
        problems.append("memory/ is missing")
    for path in folder.rglob("*.json"):
        if ".stversions" in path.parts:
            continue
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            problems.append(f"{path.relative_to(folder)} doesn't read: {e}")
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("backup", type=Path)
    parser.add_argument("into", type=Path, nargs="?")
    parser.add_argument("--key", type=Path, default=DEFAULT_KEY)
    args = parser.parse_args()
    data = read(args.backup, args.key)
    into = args.into or Path(tempfile.mkdtemp(prefix="natro-restore-"))
    if args.into and args.into.exists() and any(args.into.iterdir()):
        sys.exit(f"{args.into} isn't empty.")
    into.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            archive.extractall(into, filter="data")
        top = sorted(path.name for path in into.iterdir())
        print(f"{args.backup.name}: {len(data) / 1024:.1f} KB, holds {', '.join(top)}")
        problems = check(into)
        for problem in problems:
            print(f"  problem: {problem}")
        print("OK: it reads back." if not problems else "It doesn't read back whole.")
        if args.into:
            print(f"Unpacked in {into}.")
        return 1 if problems else 0
    finally:
        if not args.into:
            shutil.rmtree(into, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
