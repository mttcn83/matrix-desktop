#!/usr/bin/env python3
"""Build reproducible Matrix x86-64 assets from the committed source tree."""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parent
BUNDLE = "Matrix-Setup-Fedora-x86_64.tar.gz"
EXPERIMENTAL_BUNDLE = "Matrix-Setup-Experimental-x86_64.tar.gz"
EXTENSIONS = {
    "tubes@local": "Matrix.shell-extension.zip",
    "shortcuts@matrix.local": "Matrix-Shortcuts.shell-extension.zip",
}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def export(tree, revision):
    with tarfile.open(fileobj=io.BytesIO(git("archive", "--format=tar", revision))) as archive:
        for item in archive:
            if not (item.isfile() or item.isdir()):
                raise SystemExit(f"Unsupported archive member {item.name}")
            parts = Path(item.name).parts
            if {".scratch", "__pycache__", ".pytest_cache", "target"}.intersection(parts):
                raise SystemExit(f"Unexpected build output tracked in Git: {item.name}")
        archive.extractall(tree, filter="data")
    # Portable has its own launcher and artwork package. Keep it out of
    # both GNOME setup profiles and their update payloads.
    portable = tree / "desktop/portable"
    files = {p for p in tree.rglob("*") if p.is_file() and portable not in p.parents}
    if not os.access(tree / "Matrix-Setup", os.X_OK):
        raise SystemExit("Missing executable Matrix-Setup in HEAD")
    required = (
        "desktop/tubes@local/guard.js", "desktop/tubes@local/appGlyphs.js",
        "files/reveal.py", "files/file_art.py", "files/engine/src/protected.rs",
        "apps/quietguard.py", "apps/common.py", "apps/style.css", "apps/notes.py", "apps/clock.py",
        "apps/io.github.mttcn83.MatrixNotes.desktop", "apps/io.github.mttcn83.MatrixClock.desktop",
        "apps/io.github.mttcn83.MatrixNotes.svg", "apps/io.github.mttcn83.MatrixClock.svg",
        "setup/install.py", "setup/quick.py", "setup/uninstall.py", "setup/wizard.py", "setup/preview.py", "setup/tour.py", "setup/controls.py",
        "desktop/tubes@local/calculator.js", "desktop/tubes@local/launcherTools.js",
        "desktop/tubes@local/launcherSearch.js", "desktop/tubes@local/worldTime.js",
        "desktop/tubes@local/visitors.js", "desktop/tubes@local/passage.js",
        "desktop/tubes@local/updates.js", "desktop/tubes@local/phraseClock.js", "lyrics/live/acoustic.py",
        "desktop/tubes@local/updatePage.js", "desktop/tubes@local/updater.py",
        "lyrics/pack_model.py", "lyrics/song/singing/stages.py", "setup/timing.py",
        "desktop/tubes@local/overviewChord.js", "desktop/tubes@local/dock.js", "terminal/koi.py",
        "desktop/tubes@local/dockVisibility.js", "desktop/tubes@local/panelSize.js",
        "setup/io.github.mttcn83.MatrixTour.desktop", "setup/io.github.mttcn83.MatrixSettings.desktop",
        "desktop/icons/io.github.mttcn83.MatrixTour.svg", "desktop/icons/io.github.mttcn83.MatrixSettings.svg",
        "desktop/tubes@local/wallpaperPage.js", "desktop/tubes@local/wallpapers.js",
        "desktop/tubes@local/nightshift/catalog.json",
        "desktop/tubes@local/sliders.svg", "desktop/tubes@local/settings.js",
        "desktop/COPYING", "desktop/wallpaper/COPYING", "desktop/wallpaper/tubes-d.jxl",
        "desktop/wallpaper/CREDITS.md", "desktop/tubes@local/fonts/Doto-OFL.txt",
        "desktop/tubes@local/fonts/Geist-OFL.txt", "setup/cursor.py", "setup/distribution.py",
        "desktop/cursor/Bibata-Modern-Classic.tar.xz", "desktop/cursor/Bibata_Cursor-v2.0.6-source.tgz",
        "desktop/cursor/COPYING", "desktop/cursor/CREDITS.md",
    )
    for name in required:
        if tree / name not in files:
            raise SystemExit(f"Missing required release file {name}")
    gallery = tree / "desktop/tubes@local/nightshift"
    designs = json.loads((gallery / "catalog.json").read_text())
    ids = "02 03 04 06 07 08 09 11 12 13 15 17 18 19 20".split()
    artwork = {key + ext for key in ids for ext in (".jpg", "-2160.png", "-2400.png")}
    if ([item["id"] for item in designs] != ids or
            {path.name for path in gallery.iterdir()} != artwork | {"catalog.json"}):
        raise SystemExit("Check the Nightshift selection and both display sizes")
    # All model data must come from the verified CPU payload staged below.
    for path in files:
        if tree / "lyrics" in path.parents and (
            path.suffix in (".zst", ".onnx", ".weights", ".so") or
            path.relative_to(tree / "lyrics").parts[0].startswith("Pico-Scribe-Song")
        ):
            raise SystemExit(f"Unexpected bundled model file {path.relative_to(tree)}")
    engine = tree / "files/engine"
    notices = (engine / "NOTICES.txt").read_text()
    for package in tomllib.loads((engine / "Cargo.lock").read_text())["package"]:
        key = f"{package['name']} {package['version']} — "
        if "source" in package and key not in notices:
            raise SystemExit(f"Review dependency notices for {key}")
    return files


def build(tree, files, epoch, model):
    env = dict(os.environ, SOURCE_DATE_EPOCH=str(epoch), PYTHONDONTWRITEBYTECODE="1")
    subprocess.run([sys.executable, "-IB", tree / "setup/cursor.py"], env=env, check=True)
    for key in ("RUSTFLAGS", "RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER", "CARGO_BUILD_TARGET"):
        env.pop(key, None)
    # Keep intermediate Cargo products completely outside the exported source.
    target = tree.parent / "target"
    cargo_home = Path(env.get("CARGO_HOME") or Path.home() / ".cargo").resolve()
    remaps = [(Path.home(), "user"), (cargo_home / "registry", "registry"),
              (tree.parent, "matrix"), (tree / "files/engine", "engine")]
    env["CARGO_ENCODED_RUSTFLAGS"] = "\x1f".join(
        f"--remap-path-prefix={path}={label}" for path, label in remaps)
    subprocess.run(["cargo", "build", "--release", "--locked", "--target-dir", target],
                   env=env, cwd=tree / "files/engine", check=True)
    subprocess.run([sys.executable, "-IB", tree / "lyrics/pack_model.py",
                    model, tree / "lyrics"], env=env, check=True)
    song = tree / "lyrics/Pico-Scribe-Song-CPU"
    if not (song / "dist/song/song-fast.json").is_file():
        raise SystemExit("Missing Pico Scribe Song CPU payload")
    files.update(path for path in song.rglob("*") if path.is_file())
    engine = tree / "files/engine/target/release/matrix-engine"
    engine.parent.mkdir(parents=True)
    shutil.copy(target / "release/matrix-engine", engine)

    terminal = tree / "terminal"
    subprocess.run(["./build"], cwd=terminal, env=env, check=True)
    subprocess.run([sys.executable, "-B", "dots.py", "MatrixDots.ttf"],
                   cwd=terminal, env=env, check=True)
    for binary in [engine, terminal / "picofetch"]:
        blob = binary.read_bytes()
        if any(os.fsencode(path) + b"/" in blob for path in (tree.parent, ROOT, Path.home(), cargo_home)):
            raise SystemExit(f"Local build path found in {binary.name}")
    files.update([engine, terminal / "picofetch", terminal / "MatrixDots.ttf",
                  terminal / "config.jsonc"])
    for uuid in EXTENSIONS:
        extension = tree / "desktop" / uuid
        metadata = json.loads((extension / "metadata.json").read_text())
        if metadata["uuid"] != uuid:
            raise SystemExit(f"Unexpected UUID in {uuid}")
        if uuid == "tubes@local":
            series = metadata["version-name"].removeprefix("v").rsplit(".", 1)[0]
            name = metadata.get("matrix-codenames", {}).get(series)
            if not isinstance(name, str) or not name.strip():
                raise SystemExit(f"Choose a spice for the Matrix {series}.x series")
        subprocess.run(["glib-compile-schemas", "--strict", "schemas"],
                       cwd=extension, env=env, check=True)
        files.add(extension / "schemas/gschemas.compiled")


def permissions(path):
    return 0o755 if path.stat().st_mode & 0o111 else 0o644


def package(tree, files, dest, epoch, *, experimental=False):
    bundle = EXPERIMENTAL_BUNDLE if experimental else BUNDLE
    with (dest / bundle).open("xb") as raw, gzip.GzipFile(
            filename="", mode="wb", fileobj=raw, mtime=epoch) as stream:
        with tarfile.open(fileobj=stream, mode="w") as tar:
            for path in sorted(files):
                entry = tarfile.TarInfo("Matrix/" + path.relative_to(tree).as_posix())
                entry.size = path.stat().st_size
                entry.mtime = epoch
                entry.mode = permissions(path)
                with path.open("rb") as src:
                    tar.addfile(entry, src)
    for uuid, name in EXTENSIONS.items():
        extension = tree / "desktop" / uuid
        members = {p.relative_to(extension).as_posix(): p for p in files if extension in p.parents}
        members["COPYING"] = tree / "desktop/COPYING"
        with zipfile.ZipFile(dest / name, "x") as archive:
            for relative, path in sorted(members.items()):
                entry = zipfile.ZipInfo(relative, time.gmtime(max(epoch, 315532800))[:6])
                entry.external_attr = (0o100000 | permissions(path)) << 16
                archive.writestr(entry, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    lines = []
    for filename in sorted([bundle, *EXTENSIONS.values()]):
        with (dest / filename).open("rb") as src:
            digest = hashlib.file_digest(src, "sha256").hexdigest()
        lines.append(f"{digest}  {filename}\n")
    with (dest / "SHA256SUMS").open("x") as sums:
        sums.writelines(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New or empty directory outside the checkout")
    parser.add_argument("--model", type=Path, required=True,
                        help="Pico-Scribe-Song-CPU.zip or song-fast.json with adjacent CPU stages")
    parser.add_argument("--experimental", action="store_true",
                        help="Build the experimental GNOME archive for the shared installer")
    args = parser.parse_args()
    dest = args.output.expanduser().resolve()
    model = args.model.expanduser().resolve(strict=True)
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("Use an x86-64 Linux build host")
    if dest.is_relative_to(ROOT) or (dest.exists() and (not dest.is_dir() or any(dest.iterdir()))):
        parser.error("Output must be a new or empty directory outside the checkout")
    if git("rev-parse", "--show-prefix").strip() or git("status", "--porcelain", "-uno"):
        parser.error("Run from a clean standalone Git checkout")
    revision = git("rev-parse", "HEAD").decode().strip()
    # The bootstrap script pins the finished archive checksum and is excluded
    # from that archive. Updating only its pin must not change archive dates.
    epoch = int(git("log", "-1", "--format=%ct", revision, "--", ".", ":(exclude)install.sh", ":(exclude)install-ubuntu.sh"))
    dest.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix=".matrix-", dir=dest.parent) as folder:
        tree = Path(folder) / "Matrix"
        tree.mkdir()
        files = export(tree, revision)
        build(tree, files, epoch, model)
        package(tree, files, dest, epoch, experimental=args.experimental)
    print(f"Built {revision} in {dest}")


if __name__ == "__main__":
    main()
