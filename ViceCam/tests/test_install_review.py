import pathlib, importlib.util, tempfile, unittest, os, subprocess, sys, shutil
from unittest import mock
ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('prepare', ROOT/'install/prepare-ubuntu.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class InstallReview(unittest.TestCase):
    def test_write_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'key';m.write(p,b'fake');self.assertEqual(p.stat().st_mode&0o777,0o600)
            with self.assertRaises(FileExistsError):m.write(p,b'new')
            self.assertEqual(p.read_bytes(),b'fake')
    def test_write_no_symlink(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'x';p.write_bytes(b'old');q=p.with_name('link');q.symlink_to(p)
            with self.assertRaises(OSError):m.write(q,b'new')
            self.assertEqual(p.read_bytes(),b'old')
    def test_root_refusal(self):
        with mock.patch.object(m.os,'getuid',return_value=0):
            with self.assertRaisesRegex(RuntimeError,'DO_NOT_RUN_AS_ROOT'):m.prepare('dummy')
    def test_wrong_account_refusal(self):
        with mock.patch.object(m.os,'getuid',return_value=1000),mock.patch.object(m.getpass,'getuser',return_value='other'):
            with self.assertRaisesRegex(RuntimeError,'DEDICATED_ACCOUNT_REQUIRED'):m.prepare('dummy')
    def test_bash_syntax(self):
        bash=shutil.which('bash')
        if not bash:self.skipTest('bash unavailable; GitHub Actions checks shell syntax on Ubuntu')
        subprocess.run([bash,'-n',str(ROOT/'install/start-ubuntu.sh')],check=True)
if __name__=='__main__':unittest.main(verbosity=2)
