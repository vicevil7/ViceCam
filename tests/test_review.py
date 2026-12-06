"""Offline review checks. No camera, SSH host, Docker daemon or Wazuh connection."""
import ast, hashlib, importlib.util, json, os, pathlib, shutil, subprocess, sys, tempfile, unittest, xml.etree.ElementTree as ET
from unittest import mock
ROOT=pathlib.Path(__file__).resolve().parents[1]

def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

site=module('site_config',ROOT/'server/site_config.py')
sample=json.loads((ROOT/'config/site.server.example.json').read_text())
example={**sample,'nvr_host':'10.77.0.10','nvr_user':'camera_reader','tapo_host':'10.77.0.11','tapo_user':'tapo_reader'}
gateway=module('gateway',ROOT/'ssh/gateway.py')

class Review(unittest.TestCase):
    def test_example_config(self):
        self.assertEqual(set(sample),{'nvr_host','nvr_user','tapo_host','tapo_user','https_host'})
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'site.json';p.write_text(json.dumps(example))
            self.assertEqual(site.load(p),example)
    def test_reject_public_and_bad_ip(self):
        for host in ['8.8.8.8','127.0.0.1','169.254.1.1','100.64.0.1','192.168.9.999','10.1.1.1:80','example.org']:
            with self.subTest(host=host),self.assertRaises(ValueError):site.private_ipv4(host)
    def test_private_ranges(self):
        for host in ['10.0.0.1','172.16.0.1','192.168.1.1']:self.assertEqual(site.private_ipv4(host),host)
    def test_reject_malformed_accounts(self):
        for value in ['-x','a b','a&b','a\n','a@b','a/b','']:
            with self.subTest(value=value),self.assertRaises(ValueError):site.account(value)
    def test_reject_malformed_https_hosts(self):
        for value in ['https://x.y.ts.net','x.y.ts.net:443','x.y.ts.net/','x.y.ts.net.evil.example','-x.y.ts.net','x.ts.net','x.y.ts.net\n']:
            with self.subTest(value=value),self.assertRaises(ValueError):site.https_host(value)
    def test_reject_duplicates_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'site.json';p.write_text('{"nvr_host":"10.1.1.1","nvr_host":"10.1.1.2"}')
            with self.assertRaises(ValueError):site.load(p)
            p.write_text(json.dumps({**example,'password':'dummy'}))
            with self.assertRaises(ValueError):site.load(p)
    def test_gateway_reject_commands(self):
        for command in ['', 'sh','vicecam-relay-v1-22','vicecam-relay-v1-18771','vicecam-relay-v1-18772','vicecam-relay-v1-18764;id']:
            with mock.patch.dict(os.environ,{'SSH_ORIGINAL_COMMAND':command}),mock.patch.object(gateway,'relay') as r:
                self.assertEqual(gateway.main(),64);r.assert_not_called()
    def test_gateway_routes(self):
        for port in range(18764,18770):
            with mock.patch.dict(os.environ,{'SSH_ORIGINAL_COMMAND':f'vicecam-relay-v1-{port}'}),mock.patch.object(gateway,'relay',return_value=0) as r:
                self.assertEqual(gateway.main(),0);r.assert_called_once_with(port)
    def test_gateway_key_metadata(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'control.key';p.write_text('a'*64+'\n');p.chmod(0o600)
            self.assertEqual(gateway.control_key(p),b'a'*64);p.chmod(0o644)
            with self.assertRaises(ValueError):gateway.control_key(p)
            p.chmod(0o600);link=p.with_name('link');link.symlink_to(p)
            with self.assertRaises(OSError):gateway.control_key(link)
    def test_python_and_xml(self):
        for p in ROOT.rglob('*.py'):compile(p.read_bytes(),str(p),'exec')
        for p in (ROOT/'wazuh').glob('*.xml'):ET.fromstring('<root>'+p.read_text()+'</root>')
    def test_shared_contract(self):
        self.assertEqual((ROOT/'server/site_config.py').read_bytes(),(ROOT/'mobile/site_config.py').read_bytes())
        self.assertEqual(gateway.PORTS,tuple(range(18764,18770)))
        # Import using temporary configuration, no main() or real network calls.
        with mock.patch.dict(sys.modules,{'site_config':site}),mock.patch.object(site,'load',return_value=example):
            nvr=module('nvr',ROOT/'server/nvr.py');tapo=module('tapo',ROOT/'server/tapo.py')
            with mock.patch.dict(sys.modules,{'nvr':nvr,'tapo':tapo}):central=module('central',ROOT/'server/server.py')
            mobile=module('mobile_review',ROOT/'mobile/mobile.py')
            self.assertEqual(central.PORTS,mobile.CHANNELS)
            self.assertEqual(nvr.HOST,example['nvr_host']);self.assertEqual(nvr.USER,example['nvr_user']);self.assertEqual(tapo.HOST,example['tapo_host'])
            self.assertEqual(mobile.HTTPS_HOST,example['https_host']);self.assertEqual(mobile.PARSER_SHA,hashlib.sha256((ROOT/'server/nvr.py').read_bytes()).hexdigest())
            self.assertEqual(list(mobile.HISTORY_CHANNELS),list(nvr.CHANNELS))
            with tempfile.TemporaryDirectory() as d:
                d=pathlib.Path(d);shutil.copyfile(ROOT/'server/nvr.py',d/'nvr.py')
                with mock.patch.object(mobile,'HOST_ROOT',d),mock.patch.object(mobile,'HISTORY_CONTRACT','synthetic'):
                    origin,user,_,_,_=mobile.history_context();self.assertEqual(origin,'http://'+example['nvr_host']);self.assertEqual(user,example['nvr_user'])
                    (d/'nvr.py').write_text('changed')
                    with self.assertRaisesRegex(RuntimeError,'PARSER_DISTINTO'):mobile.history_context()
    def test_javascript_syntax(self):
        if not shutil.which('node'):self.skipTest('Node not available')
        tree=ast.parse((ROOT/'mobile/mobile.py').read_text());js=next(ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) and n.targets[0].id=='JS')
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'app.js';p.write_text(js);subprocess.run(['node','--check',str(p)],check=True)

if __name__=='__main__':unittest.main(verbosity=2)
