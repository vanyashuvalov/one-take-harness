"""The MCP server from outside: protocol, instructions, jobs, attachments and its start before the installation."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Client:
    def __init__(self, root=ROOT, version='2025-06-18', **env):
        self.p = subprocess.Popen([sys.executable, str(root/'mcp'/'server.py')], stdin=-1, stdout=-1, text=True,
                                  env=dict(os.environ, **env))
        self.n = 0
        self.hello = self.ask('initialize', protocolVersion=version, capabilities={}, clientInfo=dict(name='test', version='0'))

    def ask(self, method, **params):
        self.n += 1
        self.p.stdin.write(json.dumps(dict(jsonrpc='2.0', id=self.n, method=method, params=params))+'\n')
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())

    def call(self, name, **args):
        return self.ask('tools/call', name=name, arguments=args)['result']

    def close(self):
        self.p.stdin.close()
        self.p.wait(10)
        self.p.stdout.close()


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.temp, True)
        # A copy with a stand-in for the installed kit, so no test reaches the network.
        self.repo = self.temp/'repo'
        (self.repo/'.venv'/'bin').mkdir(parents=True)
        (self.repo/'kit').mkdir()
        shutil.copytree(ROOT/'mcp', self.repo/'mcp')
        shutil.copy(ROOT/'release.json', self.repo)
        self.song = self.temp/'song'

    def client(self, **k):
        k.setdefault('ONE_TAKE_CONSENT', str(self.temp/'consent.json'))      # Never the listener's own file
        c = Client(self.repo, **k)
        self.addCleanup(c.close)
        return c

    def fake(self, body):
        python = self.repo/'.venv'/'bin'/'python'
        python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        python.chmod(0o755)
        (self.repo/'kit'/'prep.py').write_text(body)

    def test_the_listener_answers_in_the_chat(self):
        shutil.copy(ROOT/'kit'/'consent.py', self.repo/'kit')
        self.fake("""import sys, consent
if sys.argv[1] == 'allow':
    print(consent.record(sys.argv[3], '--no' not in sys.argv))
elif not consent.given():
    sys.exit(consent.needed())
else:
    print('STUDY READY', sys.argv[1:])
""")
        c = self.client()
        study = lambda **k: c.call('study_references', project=str(self.song), brief='rage', artist='Someone', **k)
        r = study()
        self.assertTrue(r['isError'])
        self.assertIn('May One Take do this', r['content'][0]['text'])
        self.assertIn('allow_downloads', r['content'][0]['text'])
        self.assertTrue(c.call('allow_downloads', said=' ')['isError'])          # An answer without words is no answer
        self.assertTrue(study()['isError'])
        self.assertFalse(c.call('allow_downloads', said='да, качай')['isError'])
        self.assertEqual(json.loads((self.temp/'consent.json').read_text())['said'], 'да, качай')
        self.assertIn("['auto', 'rage', '--artist', 'Someone', '--replace', '2']", study(replace=[2])['content'][0]['text'])
        c.call('allow_downloads', said='больше не надо', allowed=False)
        self.assertTrue(study()['isError'])

    def test_no_sounds_before_the_study(self):
        self.fake('print("PALETTE")')
        c = self.client()
        r = c.call('find_sounds', project=str(self.song), character='rage')
        self.assertTrue(r['isError'])
        self.assertIn('No study yet', r['content'][0]['text'])
        (self.song/'.study').mkdir(exist_ok=True)
        (self.song/'.study'/'reference_ready.json').write_text('{}')
        self.assertFalse(c.call('find_sounds', project=str(self.song), character='rage')['isError'])

    def test_instructions_and_tools(self):
        c = self.client()
        r = c.hello['result']
        self.assertEqual(r['protocolVersion'], '2025-06-18')
        tools = {t['name']: t for t in c.ask('tools/list')['result']['tools']}
        self.assertEqual(set(tools), {'setup', 'install', 'allow_downloads', 'study_references', 'find_sounds', 'guide'})
        for name in set(tools)-{'setup'}:
            self.assertIn(name, r['instructions'])
        self.assertIn('s.export', c.call('guide')['content'][0]['text'])
        self.assertIn('error', c.ask('resources/list'))

    def test_starts_before_the_installation(self):
        c = self.client()
        r = c.call('study_references', project=str(self.song), brief='house')
        self.assertTrue(r['isError'])
        self.assertIn('call install', r['content'][0]['text'])
        self.assertIn('not installed', c.call('setup')['content'][0]['text'])

    def test_rejects_unclear_folders(self):
        self.fake('print("ok")')
        c = self.client()
        for folder in ('song', '', '/', str(Path.home())):
            self.assertTrue(c.call('study_references', project=folder, brief='x')['isError'], folder)

    def test_long_work_continues_between_calls(self):
        self.fake('import time, sys\ntime.sleep(1.5)\nopen("runs","a").write("1")\nprint("result", *sys.argv[1:])')
        c = self.client(ONE_TAKE_WAIT='0.3')
        first = c.call('study_references', project=str(self.song), brief='slow; $(house)')
        self.assertIn('Still working', first['content'][0]['text'])
        c.close()
        text = Client(self.repo, ONE_TAKE_WAIT='10')
        self.addCleanup(text.close)
        r = text.call('study_references', project=str(self.song), brief='slow; $(house)')
        self.assertIn('auto slow; $(house)', r['content'][0]['text'])
        self.assertEqual((self.song/'runs').read_text(), '1')

    def test_failure_keeps_the_reason(self):
        self.fake('raise ValueError("No recordings for this brief")')
        r = self.client().call('study_references', project=str(self.song), brief='x')
        self.assertTrue(r['isError'])
        self.assertIn('No recordings for this brief', r['content'][0]['text'])

    def test_study_carries_named_pictures_and_sounds(self):
        self.song.mkdir()
        (self.song/'reference-1.png').write_bytes(b'png')
        (self.song/'melody-1.mp3').write_bytes(b'mp3')
        self.fake(f'print("## Reference 1\\nImage: {self.song}/reference-1.png\\nAudio: {self.song}/melody-1.mp3")')
        r = self.client().call('study_references', project=str(self.song), brief='x')
        self.assertEqual([x['type'] for x in r['content']], ['text', 'text', 'image', 'text', 'audio'])
        self.assertEqual(r['content'][3]['text'], 'melody 1:')
        old = self.client(version='2024-11-05').call('study_references', project=str(self.song), brief='x')
        self.assertNotIn('audio', [x['type'] for x in old['content']])

    def test_client_settings_point_at_the_launcher(self):
        for file in ('.mcp.json', '.cursor/mcp.json', '.gemini/settings.json'):
            server = json.loads((ROOT/file).read_text())['mcpServers']['one-take']
            self.assertTrue((ROOT/server['args'][0]).is_file())
        self.assertIn('mcp/start.sh', (ROOT/'.codex'/'config.toml').read_text())


if __name__ == '__main__':
    unittest.main()
