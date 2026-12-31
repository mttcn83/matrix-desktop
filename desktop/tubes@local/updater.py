"""Download a reviewed GitHub asset and hand a verified bundle to Matrix Setup.

The settings window sends 'apply' only after receiving 'ready'. Until then,
closing the window or cancelling closes stdin and discards the private staging
directory. Once Setup starts it owns the transaction even if Settings exits.
"""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import select
import shutil
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request

REPOSITORY = 'https://github.com/mttcn83/matrix-desktop/releases/download'
MAX_SIZE = 256 * 1024**2
MAX_EXPANDED = 512 * 1024**2


class AssetRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != 'https' or target.netloc not in {
                'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}:
            raise ValueError('The download left GitHub. Check for updates again.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def emit(event, **fields):
    try:
        print(json.dumps(dict(event=event, **fields)), file=sys.__stdout__, flush=True)
    except BrokenPipeError:
        # Never abort the installer in the middle of its transaction.
        pass


def check_cancelled():
    if select.select([sys.stdin], [], [], 0)[0]:
        raise InterruptedError('Download cancelled.')


def download(stream, dest, size, digest, check):
    received = 0
    sha = hashlib.sha256()
    with dest.open('xb') as target:
        while True:
            check()
            block = stream.read(512 * 1024)
            if not block:
                break
            received += len(block)
            if received > size:
                raise ValueError('The download is larger than expected.')
            sha.update(block)
            target.write(block)
            emit('download', received=received)
    if received != size or sha.hexdigest() != digest:
        raise ValueError('Download verification failed. Nothing was installed. Check again.')


def unpack(bundle, directory, check):
    # release.py writes ordinary files under Matrix/ only. Do not restore
    # links, owners, device nodes or other archive metadata.
    remaining = MAX_EXPANDED
    with tarfile.open(bundle, 'r|gz') as archive:
        for count, item in enumerate(archive, 1):
            check()
            parts = item.name.split('/')
            remaining -= item.size
            if (count > 12000 or item.size < 0 or remaining < 0 or not item.isfile()
                    or item.issparse() or len(parts) < 2 or parts[0] != 'Matrix'
                    or any(p in ('', '.', '..') for p in parts)):
                raise ValueError('Unexpected files in the update. Nothing was installed.')
            file = directory.joinpath(*parts)
            file.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(item) as src, file.open('xb') as out:
                shutil.copyfileobj(src, out)
            file.chmod(0o755 if item.mode & 0o111 else 0o644)
    return directory/'Matrix'


def update(tag, bundle, size, digest, current):
    if not (re.fullmatch(r'rolling-v[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}', tag)
            and re.fullmatch(r'Matrix-Setup-(?:Fedora|Experimental)-x86_64\.tar\.gz', bundle)
            and 0 < size <= MAX_SIZE and re.fullmatch('[a-f0-9]{64}', digest)):
        raise ValueError('Missing release information. Check again.')
    with tempfile.TemporaryDirectory(prefix='matrix-update-') as temp:
        dest = Path(temp)/bundle
        request = Request(f'{REPOSITORY}/{tag}/{bundle}', headers={'User-Agent': 'Matrix-Desktop-Update'})
        with build_opener(AssetRedirects).open(request, timeout=25) as response:
            download(response, dest, size, digest, check_cancelled)
        emit('verify')
        root = unpack(dest, Path(temp), check_cancelled)
        info = json.loads((root/'desktop/tubes@local/metadata.json').read_text())
        if info['uuid'] != 'tubes@local' or info['version-name'] != tag.removeprefix('rolling-'):
            raise ValueError('The archive does not match the selected version.')
        emit('ready')
        if sys.stdin.readline() != 'apply\n':
            raise InterruptedError('Download cancelled.')
        sys.path.insert(0, str(root/'setup'))
        with contextlib.redirect_stdout(sys.stderr):
            import install
            backup = install.upgrade(current, lambda text: emit('step', message=text))
        emit('done', backup=backup, build=info['version'])


if __name__ == '__main__':
    try:
        if os.geteuid() == 0 or len(sys.argv) != 6:
            raise ValueError('Use Matrix Settings as your desktop user.')
        update(sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4], sys.argv[5])
    except InterruptedError:
        emit('cancelled')
    except Exception as error:
        emit('error', message=str(error)[:1200] or 'Could not install this update.')
        sys.exit(1)
