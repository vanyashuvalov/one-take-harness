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
    def __init__(self, root=ROOT, version='2025-06-18', asks=False, **env):
        self.p = subprocess.Popen([sys.executable, str(root/'mcp'/'server.py')], stdin=-1, stdout=-1, text=True,
                                  env=dict(os.environ, **env))
        self.n = 0
        self.hello = self.ask('initialize', protocolVersion=version, capabilities={'elicitation': {}} if asks else {}, clientInfo=dict(name='test', version='0'))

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

    def study(self, c, reply=None):
        """Call the study and answer the question as the listener. Returns (question, result)."""
        c.n += 1
        c.p.stdin.write(json.dumps(dict(jsonrpc='2.0', id=c.n, method='tools/call', params=dict(name='study_references', arguments=dict(
            project=str(self.song), recordings=['R01'], lessons=[]))))+'\n')
        c.p.stdin.flush()
        first, question = json.loads(c.p.stdout.readline()), None
        if first.get('method') == 'elicitation/create':
            question = first['params']
            if reply:
                c.p.stdin.write(json.dumps(dict(jsonrpc='2.0', id=first['id'], result=reply))+'\n')
                c.p.stdin.flush()
            first = json.loads(c.p.stdout.readline())
        return question, first['result']

    def test_the_listener_approves_downloads(self):
        self.fake('print("STUDY READY")')
        (self.song/'.study').mkdir(parents=True)
        (self.song/'.study'/'pool.json').write_text(json.dumps(dict(lessons=[], recordings=[
            dict(id='R01', title='Night Song', context='Someone', source='https://example.org/1')])))
        c = self.client(asks=True, ONE_TAKE_ASK='1', ONE_TAKE_UNSEEN='0')
        for reply in (dict(action='decline'), dict(action='cancel')):
            question, result = self.study(c, reply)
            self.assertIn('Night Song', question['message'])
            self.assertTrue(result['isError'])
            self.assertNotIn('Night Song', result['content'][0]['text'])
            self.assertIn('did not approve', result['content'][0]['text'])
        question, result = self.study(self.client(asks=True, ONE_TAKE_UNSEEN='30'), dict(action='decline'))   # The app itself answered
        self.assertTrue(result['isError'])
        self.assertIn('has not refused', result['content'][0]['text'])
        question, result = self.study(c)
        self.assertIn('not answered yet', result['content'][0]['text'])
        c = self.client(asks=True)
        question, result = self.study(c, dict(action='accept', content={}))
        self.assertTrue(result['content'][0]['text'].startswith('The listener approved'))
        self.assertIsNone(self.study(c)[0])                                      # The same request is not asked twice
        self.assertFalse((self.temp/'consent.json').exists())
        c = self.client(asks=True)
        self.study(c, dict(action='accept', content=dict(always=True)))
        question, result = self.study(self.client(asks=True))                    # Holds for a new session
        self.assertIsNone(question)
        self.assertIn('The listener allowed', result['content'][0]['text'])
        (self.temp/'consent.json').unlink()
        question, result = self.study(self.client())                             # No question in this app, no claim about one
        self.assertEqual((question, result['content'][0]['text']), (None, 'STUDY READY'))

    def test_no_sounds_before_the_study(self):
        self.fake('print("PALETTE")')
        c = self.client()
        r = c.call('find_sounds', project=str(self.song), character='rage')
        self.assertTrue(r['isError'])
        self.assertIn('No study yet', r['content'][0]['text'])
        (self.song/'.study').mkdir(exist_ok=True)
        (self.song/'.study'/'reference_ready.json').write_text('{}')
        self.assertFalse(c.call('find_sounds', project=str(self.song), character='rage')['isError'])

    def test_an_agent_cannot_give_the_consent(self):
        file = self.temp/'consent.json'
        r = subprocess.run([sys.executable, str(self.repo/'mcp'/'server.py'), '--allow'], input='yes\n', text=True,
                           capture_output=True, env=dict(os.environ, ONE_TAKE_CONSENT=str(file)))
        self.assertEqual((r.returncode, file.exists()), (1, False))

    def test_instructions_and_tools(self):
        c = self.client()
        r = c.hello['result']
        self.assertEqual(r['protocolVersion'], '2025-06-18')
        tools = {t['name']: t for t in c.ask('tools/list')['result']['tools']}
        self.assertEqual(set(tools), {'setup', 'install', 'find_references', 'study_references', 'find_sounds', 'guide'})
        for name in set(tools)-{'setup'}:
            self.assertIn(name, r['instructions'])
        self.assertIn('s.export', c.call('guide')['content'][0]['text'])
        self.assertIn('error', c.ask('resources/list'))

    def test_starts_before_the_installation(self):
        c = self.client()
        r = c.call('find_references', project=str(self.song), brief='house')
        self.assertTrue(r['isError'])
        self.assertIn('call install', r['content'][0]['text'])
        self.assertIn('not installed', c.call('setup')['content'][0]['text'])

    def test_rejects_unclear_folders(self):
        self.fake('print("ok")')
        c = self.client()
        for folder in ('song', '', '/', str(Path.home())):
            self.assertTrue(c.call('find_references', project=folder, brief='x')['isError'], folder)

    def test_long_work_continues_between_calls(self):
        self.fake('import time, sys\ntime.sleep(1.5)\nopen("runs","a").write("1")\nprint("result", *sys.argv[1:])')
        c = self.client(ONE_TAKE_WAIT='0.3')
        first = c.call('find_references', project=str(self.song), brief='slow; $(house)')
        self.assertIn('Still working', first['content'][0]['text'])
        c.close()
        text = Client(self.repo, ONE_TAKE_WAIT='10')
        self.addCleanup(text.close)
        r = text.call('find_references', project=str(self.song), brief='slow; $(house)')
        self.assertIn('scan slow; $(house)', r['content'][0]['text'])
        self.assertEqual((self.song/'runs').read_text(), '1')

    def test_failure_keeps_the_reason(self):
        self.fake('raise ValueError("No recordings for this brief")')
        r = self.client().call('find_references', project=str(self.song), brief='x')
        self.assertTrue(r['isError'])
        self.assertIn('No recordings for this brief', r['content'][0]['text'])

    def test_study_carries_named_pictures_and_sounds(self):
        self.song.mkdir()
        (self.song/'reference-1.png').write_bytes(b'png')
        (self.song/'melody-1.mp3').write_bytes(b'mp3')
        self.fake(f'print("## Reference 1\\nImage: {self.song}/reference-1.png\\nAudio: {self.song}/melody-1.mp3")')
        r = self.client().call('study_references', project=str(self.song), recordings=['R01'])
        self.assertEqual([x['type'] for x in r['content']], ['text', 'text', 'image', 'text', 'audio'])
        self.assertEqual(r['content'][3]['text'], 'melody 1:')
        old = self.client(version='2024-11-05').call('study_references', project=str(self.song), recordings=['R01'])
        self.assertNotIn('audio', [x['type'] for x in old['content']])

    def test_client_settings_point_at_the_launcher(self):
        for file in ('.mcp.json', '.cursor/mcp.json', '.gemini/settings.json'):
            server = json.loads((ROOT/file).read_text())['mcpServers']['one-take']
            self.assertTrue((ROOT/server['args'][0]).is_file())
        self.assertIn('mcp/start.sh', (ROOT/'.codex'/'config.toml').read_text())


if __name__ == '__main__':
    unittest.main()
