"""Exercise Settings' update helper without a network connection or a login."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

EXT = Path(__file__).resolve().parents[1]/'desktop/tubes@local'
sys.path.insert(0, str(EXT))
import updater


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.dest = self.temp/'download'
        self.emit = self.enterContext(patch.object(updater, 'emit'))

    def test_corrupt_short_and_excess(self):
        payload = b'test content'
        digest = hashlib.sha256(payload).hexdigest()
        for data in (payload[:-1], b'X'+payload[1:], payload+b'1'):
            with self.assertRaises(ValueError):
                updater.download(io.BytesIO(data),self.dest,len(payload),digest,lambda:None)
            self.dest.unlink(missing_ok=True)
        updater.download(io.BytesIO(payload),self.dest,len(payload),digest,lambda:None)
        self.assertEqual(self.dest.read_bytes(),payload)

    def test_reject_before_download(self):
        with patch.object(updater,'build_opener') as opener:
            for tag, name in (('rolling-v1.1.0','../other'), ('v1.1.0','Matrix-Setup-Fedora-x86_64.tar.gz')):
                with self.assertRaises(ValueError):
                    updater.update(tag,name,12,'0'*64,'v1.0.0')
            opener.assert_not_called()

    def test_redirects(self):
        for target in ('http://github.com/test','https://example.invalid/file','https://github.com@invalid/file'):
            with self.assertRaises(ValueError):
                updater.AssetRedirects().redirect_request(None,None,None,None,None,target)

    def archive(self, name, kind=tarfile.REGTYPE):
        with tarfile.open(self.dest,'w:gz') as output:
            item = tarfile.TarInfo(name)
            item.type = kind
            item.mode = 0o4755
            output.addfile(item)

    def test_members(self):
        for name in ('/tmp/matrix-update','Matrix/../../outside','Unknown/name','Matrix//name'):
            self.archive(name)
            with self.assertRaises(ValueError):
                updater.unpack(self.dest,self.temp,lambda:None)
        for kind in (tarfile.SYMTYPE,tarfile.LNKTYPE,tarfile.CHRTYPE):
            self.archive('Matrix/entry',kind)
            with self.assertRaises(ValueError):
                updater.unpack(self.dest,self.temp,lambda:None)
        self.archive('Matrix/run')
        root=updater.unpack(self.dest,self.temp,lambda:None)
        self.assertEqual((root/'run').stat().st_mode & 0o7777,0o755)

    def test_cancel_after_verification(self):
        meta = json.dumps({'uuid':'tubes@local','version-name':'v1.1.0'}).encode()
        with tarfile.open(self.dest,'w:gz') as output:
            item=tarfile.TarInfo('Matrix/desktop/tubes@local/metadata.json')
            item.size=len(meta)
            output.addfile(item,io.BytesIO(meta))
        payload=self.dest.read_bytes()
        with patch.object(updater,'build_opener') as opener, patch.object(updater,'check_cancelled'), \
                patch.object(sys,'stdin',io.StringIO('')):
            opener.return_value.open.return_value = io.BytesIO(payload)
            with self.assertRaises(InterruptedError):
                updater.update('rolling-v1.1.0','Matrix-Setup-Fedora-x86_64.tar.gz',
                               len(payload),hashlib.sha256(payload).hexdigest(),'v1.0.0')
        self.emit.assert_called_with('ready')


if __name__ == '__main__':
    unittest.main()
