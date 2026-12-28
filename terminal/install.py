#!/usr/bin/env python3
"""Install the local build for the current user, preserving existing files."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def install(pairs):
    missing = []
    for source, target in pairs:
        if not source.is_file() or source.is_symlink():
            raise SystemExit(f"Missing or unsafe source {source}. Run ./build first.")
        if target.is_symlink() or target.exists():
            if target.is_symlink() or not target.is_file() or target.read_bytes() != source.read_bytes():
                raise SystemExit(f"Existing file left untouched. Move it aside first: {target}")
            if source.name == "picofetch" and not os.access(target, os.X_OK):
                raise SystemExit(f"Existing file needs execute permission: {target}")
            continue
        missing.append((source, target))

    for source, target in missing:
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Creating the hard link atomically fails if another writer got there first.
        with tempfile.NamedTemporaryFile(dir=target.parent) as tmp, source.open("rb") as src:
            shutil.copyfileobj(src, tmp)
            tmp.flush()
            os.fchmod(tmp.fileno(), 0o700 if source.name == "picofetch" else 0o600)
            os.link(tmp.name, target)
        print("Installed", target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fish", action="store_true", help="Add the interactive prompt and animated greeting")
    parser.add_argument("--fastfetch", action="store_true", help="Add the generated static Fastfetch preset")
    parser.add_argument("--dots", action="store_true", help="Generate and install the Braille dot font")
    opts = parser.parse_args()
    root = Path(__file__).resolve().parent
    home = Path.home()
    config = Path(os.getenv("XDG_CONFIG_HOME") or home / ".config")
    data = Path(os.getenv("XDG_DATA_HOME") or home / ".local/share")
    if not config.is_absolute() or not data.is_absolute():
        parser.error("Use absolute XDG paths")
    pairs = [(root / "picofetch", home / ".local/bin/picofetch")]
    if opts.fish:
        if not shutil.which("fish"):
            parser.error("Install Fish before using --fish")
        for name in ("conf.d/matrix", "completions/picofetch", "functions/fish_greeting",
                     "functions/fish_prompt", "functions/fish_right_prompt", "functions/fish_title"):
            relative = Path("fish") / f"{name}.fish"
            pairs.append((root / relative, config / relative))
    if opts.fastfetch:
        pairs.append((root / "config.jsonc", config / "fastfetch/config.jsonc"))
    with tempfile.TemporaryDirectory() as tmp:
        if opts.dots:
            font = Path(tmp) / "MatrixDots.ttf"
            subprocess.run([sys.executable, root / "dots.py", font], check=True)
            pairs.append((font, data / "fonts/Matrix/MatrixDots.ttf"))
        install(pairs)


if __name__ == "__main__":
    main()
