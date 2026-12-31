#!/usr/bin/env python3
"""Stage the Matrix lyric aligner from source and the low-memory CPU model."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

SOURCE = Path(__file__).resolve().parent / "song"
# The installer and package builder must verify exactly the same files.
sys.path.insert(0, str(SOURCE.parents[1] / "setup"))
from timing import PAYLOAD, SONG, WEIGHTS, verify_payload

MAX_PART_SIZE = 48 * 1024 * 1024
FILES = (
    "LICENSE", "licenses/Apache-2.0.txt", "singing/NOTICE.txt",
    "singing/__init__.py", "singing/_ctc.py", "singing/align.py",
    "singing/audio.py", "singing/export.py", "singing/features.py",
    "singing/sync.py", "singing/stages.py", "singing/requirements.txt",
    "singing/build_ctc.sh", "singing/ctc.c",
)


def copy_checkpoint(source, root):
    """Copy only fixed model filenames. Never import code from the supplied ZIP."""
    data = root / WEIGHTS.parent
    data.mkdir(parents=True)
    if source.suffix.lower() == ".zip":
        with zipfile.ZipFile(source) as archive:
            for name in PAYLOAD:
                member = (WEIGHTS.parent / name).as_posix()
                if archive.namelist().count(member) != 1:
                    raise ValueError(f"Expected one CPU model file {member}")
                info = archive.getinfo(member)
                if not 0 < info.file_size <= MAX_PART_SIZE:
                    raise ValueError(f"Unexpected model file size for {name}")
                with archive.open(info) as src, (data / name).open("xb") as out:
                    shutil.copyfileobj(src, out)
    elif source.name == WEIGHTS.name:
        for name in PAYLOAD:
            path = source.with_name(name)
            if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= MAX_PART_SIZE:
                raise ValueError(f"Invalid CPU model file {name}")
            shutil.copyfile(path, data / name)
    else:
        raise ValueError("Expected Pico-Scribe-Song-CPU.zip or song-fast.json with its CPU stages")
    verify_payload(root)


def stage(source: Path, destination: Path) -> Path:
    """Build the CPU worker. Leave existing installations alone."""
    target = destination / SONG
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"Use a fresh staging directory. Already present: {target}")
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination) as tmp:
        root = Path(tmp) / SONG
        copy_checkpoint(source, Path(tmp))
        for name in FILES:
            path = root / name
            path.parent.mkdir(exist_ok=True)
            shutil.copyfile(SOURCE / name, path)
        subprocess.run(["bash", "singing/build_ctc.sh"], cwd=root, check=True)
        epoch = int(os.environ.get("SOURCE_DATE_EPOCH", "0"))
        for path in (root, *root.rglob("*")):
            path.chmod(0o755 if path.is_dir() or path.suffix in (".sh", ".so") else 0o644)
            os.utime(path, (epoch, epoch))
        root.rename(target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Pico-Scribe-Song-CPU.zip or song-fast.json")
    parser.add_argument("destination", type=Path, help="staging directory outside the checkout")
    args = parser.parse_args()
    try:
        print(stage(args.source, args.destination))
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Cannot stage Pico Scribe Song. {error}\n")
