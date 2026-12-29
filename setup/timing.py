"""Stage a verified, isolated lyric timing worker for this desktop account."""
from hashlib import file_digest
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

SOURCE = Path(__file__).resolve().parents[1] / 'lyrics'
SONG = 'Pico-Scribe-Song'
WEIGHTS = Path(SONG) / 'dist/song/song-v1.zst'
DIGEST = 'd1f5eefa3386245577ded9cd0b77bd52195c9bcf8d46af084db54fa0e1a02b2b'
MARKER = '.matrix-song-v1'
# Only recognize the exact previous local reader for migration.
LEGACY = {
    'reader.py': 'c4e56e852f07b32c94dd84c716350a6684ca4f9d4ed0594f09327b1fad7d3df7',
    'run.py': '9150a6b2977ac75e0ed1e752d26995b651c3860fc05564385475b86ebd430437',
    'sync': '5f5023acb5115c62723356dc428e71705fc6a2d701fa44d669306feadcdbafb4',
}


def digest(path):
    with path.open('rb') as src:
        return file_digest(src, 'sha256').hexdigest()


def check(target):
    if not (SOURCE/WEIGHTS).is_file() or digest(SOURCE/WEIGHTS) != DIGEST:
        raise ValueError('Missing or damaged alignment model. Use the full Matrix setup bundle.')
    if target.exists():
        marker = target/MARKER
        managed = marker.is_file() and not marker.is_symlink() and marker.read_text().strip() == DIGEST
        if not managed and not all((target/name).is_file() and not (target/name).is_symlink()
                                   and digest(target/name) == value for name, value in LEGACY.items()):
            raise ValueError(f'Unrecognized lyric worker at {target}.')


def stage(target, tx, progress, *, ubuntu=False):
    progress('Preparing the English lyric timing model')
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.matrix-song-', dir=target.parent) as path:
        root = Path(path)/'pico'
        root.mkdir(mode=0o700)
        for name in ('reader.py', 'run.py', 'sync'):
            shutil.copy2(SOURCE/'worker'/name, root/name)
        for name in (SONG, 'live', 'native'):
            shutil.copytree(SOURCE/name, root/name, ignore=shutil.ignore_patterns('__pycache__', 'test_*.py'))
        if digest(root/WEIGHTS) != DIGEST:
            raise ValueError('The copied lyric model did not pass verification.')
        venv = root/'.venv'
        python = venv/'bin/python'
        env = {k: v for k, v in os.environ.items() if not k.startswith(('UV_', 'PIP_', 'PYTHON'))}
        def run(args):
            proc = subprocess.run(args, env=env, text=True, capture_output=True, timeout=420)
            if proc.returncode:
                raise RuntimeError('Unable to prepare lyric timing. ' + proc.stderr[-1200:].strip())

        if ubuntu:
            # Ubuntu 26.04 and 26.10 provide ensurepip via python3.14-venv.
            # Launch pip as a module so it never uses a system Python site.
            env['PIP_CONFIG_FILE'] = os.devnull
            run(['python3.14', '-IB', '-m', 'venv', '--without-scm-ignore-files', venv])
            pip = [python, '-IB', '-m', 'pip', '--isolated', '--disable-pip-version-check', '--no-input']
            installer = [*pip, 'install', '--no-compile']
        else:
            uv = ['uv', '--no-config', '--no-python-downloads']
            run([*uv, 'venv', '--python', shutil.which('python3.12'), '--relocatable', venv])
            installer = [*uv, 'pip', 'install', '--python', python, '--strict', '--link-mode', 'copy']
        progress('Installing verified Python dependencies for lyric timing')
        run([*installer, '--require-hashes', '--only-binary', ':all:',
             '--index-url', 'https://pypi.org/simple', '-r', SOURCE/'requirements.lock'])
        if ubuntu:
            run([*pip, 'check'])
            # Activation scripts and console wrappers embed the temporary
            # directory. This private runtime only invokes bin/python.
            for entry in python.parent.iterdir():
                if entry.is_file() and not entry.samefile(python):
                    entry.unlink()
        run([python, '-IB', '-c',
             'import sys; sys.path.insert(0, sys.argv[1]); import run; run.prepare(); '
             'import numpy, soundfile, zstandard, soxr, onnxruntime; from singing import sync', root])
        (root/MARKER).write_text(DIGEST + '\n')
        tx.remember(target, move=True)
        root.rename(target)
