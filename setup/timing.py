"""Stage a verified, isolated lyric timing worker for this desktop account."""
from hashlib import file_digest
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

SOURCE = Path(__file__).resolve().parents[1] / 'lyrics'
SONG = 'Pico-Scribe-Song-CPU'
WEIGHTS = Path(SONG) / 'dist/song/song-fast.json'
PAYLOAD = {
    'song-fast.json': 'fcbd37829c8d5dabfdc22a5ae58c3206b5688f22e8019d228313bb3277ed3111',
    'song-fast.sha256': 'aad1846adab21ced97a05fdfc11f12c0f5246dd2d92b15914e2960f1d0d1fdc8',
    'fast4.ext.onnx': 'd803973d3600d0084637fbf37515f9f8fc7ab6f3044a954cbd66bb8c2f5d8ab3',
    'fast4.weights': '5be2836a62b1f62038c8e03438498d86f60bac68e213e21cc0249b28e1a073af',
    'firstfast.ext.onnx': '8169b129e91dbef19ca4eed93757f2cea73424a68503ff36d4be7ccdb6cc2cd1',
    'firstfast.weights': 'a3bbae6858782318de7daadc412003316892dc0e7bde30e35e8e036a9a96ee3f',
    'secondfast.ext.onnx': '100479c2aef45ebb7b82d3f7f5011a913a1e639ffd1b85b028fd2bbdb14c3856',
    'secondfast.weights': '0cc5d5ecaeb1ce2f7650b0f2c9e3f2be87f732b2a92e9664eb20fb637a9f3ff0',
}
DIGEST = PAYLOAD[WEIGHTS.name]
# Recognize older managed installations for replacement only.
PREVIOUS_DIGEST = 'd1f5eefa3386245577ded9cd0b77bd52195c9bcf8d46af084db54fa0e1a02b2b'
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


def verify_payload(root):
    folder = root/WEIGHTS.parent
    for name, expected in PAYLOAD.items():
        path = folder/name
        if path.is_symlink() or not path.is_file() or digest(path) != expected:
            raise ValueError(f'Missing or damaged CPU model file {name}. Use the full Matrix setup bundle.')


def installed_digest(target):
    marker = target/MARKER
    if not marker.is_symlink() and marker.is_file():
        return marker.read_text().strip()
    return None


def check(target):
    verify_payload(SOURCE)
    if target.exists():
        managed = installed_digest(target) in (DIGEST, PREVIOUS_DIGEST)
        if not managed and not all((target/name).is_file() and not (target/name).is_symlink()
                                   and digest(target/name) == value for name, value in LEGACY.items()):
            raise ValueError(f'Unrecognized lyric worker at {target}.')


def stage(target, tx, progress, *, venv_python=None):
    progress('Preparing the low-RAM English lyric timing model')
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.matrix-song-', dir=target.parent) as path:
        root = Path(path)/'pico'
        root.mkdir(mode=0o700)
        for name in ('reader.py', 'run.py', 'sync'):
            shutil.copy2(SOURCE/'worker'/name, root/name)
        for name in (SONG, 'live', 'native'):
            shutil.copytree(SOURCE/name, root/name, ignore=shutil.ignore_patterns('__pycache__', 'test_*.py'))
        verify_payload(root)
        venv = root/'.venv'
        python = venv/'bin/python'
        env = {k: v for k, v in os.environ.items() if not k.startswith(('UV_', 'PIP_', 'PYTHON'))}
        def run(args):
            proc = subprocess.run(args, env=env, text=True, capture_output=True, timeout=420)
            if proc.returncode:
                raise RuntimeError('Unable to prepare lyric timing. ' + proc.stderr[-1200:].strip())

        if venv_python:
            # Launch pip as a module so it never uses a system Python site.
            env['PIP_CONFIG_FILE'] = os.devnull
            run([venv_python, '-IB', '-m', 'venv', venv])
            pip = [python, '-IB', '-m', 'pip', '--isolated', '--disable-pip-version-check', '--no-input']
            installer = [*pip, 'install', '--no-compile']
        else:
            uv = ['uv', '--no-config', '--no-python-downloads']
            run([*uv, 'venv', '--python', shutil.which('python3.12'), '--relocatable', venv])
            installer = [*uv, 'pip', 'install', '--python', python, '--strict', '--link-mode', 'copy']
        progress('Installing verified Python dependencies for lyric timing')
        run([*installer, '--require-hashes', '--only-binary', ':all:',
             '--index-url', 'https://pypi.org/simple', '-r', SOURCE/'requirements.lock'])
        if venv_python:
            run([*pip, 'check'])
            # Activation scripts and console wrappers embed the temporary
            # directory. This private runtime only invokes bin/python.
            for entry in python.parent.iterdir():
                if entry.is_file() and not entry.samefile(python):
                    entry.unlink()
        run([python, '-IB', '-c',
             'import sys; sys.path.insert(0, sys.argv[1]); import run; run.prepare(); '
             'import numpy, soundfile, soxr, onnxruntime; from singing import sync', root])
        (root/MARKER).write_text(DIGEST + '\n')
        tx.remember(target, move=True)
        root.rename(target)
