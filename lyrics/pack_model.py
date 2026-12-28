#!/usr/bin/env python3
"""Stage the Matrix lyric aligner from source and a verified song-v1 checkpoint."""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

SOURCE = Path(__file__).resolve().parent / "song"
NAME = "Pico-Scribe-Song"
PACKED = "dist/song/song-v1.zst"
SIZE = 60_056_961
FILES = (
    "LICENSE", "licenses/Apache-2.0.txt", "singing/NOTICE.txt",
    "singing/__init__.py", "singing/_ctc.py", "singing/align.py",
    "singing/audio.py", "singing/export.py", "singing/features.py",
    "singing/sync.py", "singing/requirements.txt",
    "singing/build_ctc.sh", "singing/ctc.c",
)


def copy_checkpoint(source, target):
    # Never extract scripts, libraries, or paths supplied by an input archive.
    with target.open("xb") as out:
        if source.suffix.lower() == ".zip":
            with zipfile.ZipFile(source) as archive:
                info = archive.getinfo(f"{NAME}/{PACKED}")
                if info.file_size != SIZE:
                    raise ValueError("Unexpected packed checkpoint size")
                with archive.open(info) as src:
                    shutil.copyfileobj(src, out)
        else:
            if not source.is_file() or source.stat().st_size != SIZE:
                raise ValueError("Expected the packed song-v1.zst or the original Song ZIP")
            with source.open("rb") as src:
                shutil.copyfileobj(src, out)
    with target.open("rb") as staged:
        actual = hashlib.file_digest(staged, "sha256").hexdigest()
    if actual != (SOURCE / "song-v1.sha256").read_text(encoding="ascii").strip():
        raise ValueError("Pico Scribe Song checkpoint checksum mismatch")


def stage(source: Path, destination: Path) -> Path:
    """Build destination/Pico-Scribe-Song. Leave existing installations alone."""
    target = destination / NAME
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"Use a fresh staging directory. Already present: {target}")
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination) as tmp:
        root = Path(tmp) / NAME
        data = root / "dist/song"
        data.mkdir(parents=True)
        copy_checkpoint(source, root / PACKED)
        for name in ("song-v1.sha256", "song-v1.layout.json"):
            shutil.copyfile(SOURCE / name, data / name)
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
    parser.add_argument("source", type=Path, help="song-v1.zst or a Pico Scribe Song ZIP")
    parser.add_argument("destination", type=Path, help="staging directory outside the checkout")
    args = parser.parse_args()
    try:
        print(stage(args.source, args.destination))
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Cannot stage Pico Scribe Song. {error}\n")
