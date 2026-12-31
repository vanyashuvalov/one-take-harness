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
        c = Client(self.repo, **k)
        self.addCleanup(c.close)
        return c

    def fake(self, body):
        python = self.repo/'.venv'/'bin'/'python'
        python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        python.chmod(0o755)
        (self.repo/'kit'/'prep.py').write_text(body)

    def test_only_the_yes_of_the_listener_starts_a_study(self):
        shutil.copy(ROOT/'kit'/'proposal.py', self.repo/'kit')
        self.fake("""import sys, os, proposal
from pathlib import Path
here, what = Path.cwd(), sys.argv[1]
if what == 'suggest':
    print(proposal.suggest(here, sys.argv[2], replace=sys.argv[-1] if '--replace' in sys.argv else ''))
else:
    if '--said' in sys.argv: proposal.approve(here, sys.argv[-1])
    row = proposal.current(here)
    if what == 'start' and row and row['said']:
        (here/'.study'/'study.txt').write_text(row['code']+chr(10)+'STUDY '+row['said'])
    print(proposal.finished(here) or sys.exit(proposal.waiting()))
""")
        python = self.repo/'.venv'/'bin'/'python'
        chat = self.temp/'chat.jsonl'
        c = self.client()

        def say(prompt, transcript=chat, **more):
            return subprocess.run(['sh', str(self.repo/'mcp'/'answer.sh')], text=True, capture_output=True,
                                  input=json.dumps(dict(prompt=prompt, transcript_path=str(transcript), **more))).stdout

        read = lambda: c.call('read_study', project=str(self.song))
        self.assertTrue(python.exists())
        self.assertTrue(read()['isError'])
        asked = c.call('suggest_references', project=str(self.song), brief='Ken Carson rage')['content'][0]['text']
        self.assertIn('Reply yes', asked)
        chat.write_text(asked)
        other = self.temp/'other.jsonl'
        other.write_text('another chat')
        ended = dict(hook_event_name='Stop', last_assistant_message='Пришли файлы')
        self.assertIn('Ken Carson rage', json.loads(say('', **ended))['systemMessage'])
        self.assertEqual(say('', **ended), '')                                   # Shown once
        for prompt, where in (('нет, не надо', chat), ('да не качай', chat), ('а что это?', chat), ('no', chat), ('да', other)):
            self.assertEqual(say(prompt, where), '', prompt)
        self.assertIn('Nothing has started', read()['content'][0]['text'])
        self.assertIn('mcp/go.sh', read()['content'][0]['text'])
        go = lambda **k: subprocess.run(['sh', str(self.repo/'mcp'/'go.sh')],  stderr=subprocess.PIPE, text=True, **k)
        self.assertIn('for the listener', go(stdin=subprocess.DEVNULL).stderr)   # An agent has no terminal
        self.assertTrue(read()['isError'])
        self.assertIn('read_study', say('Да, давай!'))
        self.assertIn('STUDY Да, давай!', read()['content'][0]['text'])
        self.assertEqual(say('да'), '')                                          # One yes, one study
        c.call('suggest_references', project=str(self.song), brief='house', replace=[2])
        self.assertTrue(read()['isError'])                                       # A new proposal needs a new answer
        self.assertIn('STUDY ok', c.call('start_study', project=str(self.song), said='ok')['content'][0]['text'])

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
        self.assertEqual(set(tools), {'setup', 'install', 'suggest_references', 'read_study', 'start_study', 'find_sounds', 'guide'})
        for name in set(tools)-{'setup'}:
            self.assertIn(name, r['instructions'])
        self.assertIn('s.export', c.call('guide')['content'][0]['text'])
        self.assertIn('error', c.ask('resources/list'))

    def test_starts_before_the_installation(self):
        c = self.client()
        r = c.call('suggest_references', project=str(self.song), brief='house')
        self.assertTrue(r['isError'])
        self.assertIn('call install', r['content'][0]['text'])
        self.assertIn('not installed', c.call('setup')['content'][0]['text'])

    def test_rejects_unclear_folders(self):
        self.fake('print("ok")')
        c = self.client()
        for folder in ('song', '', '/', str(Path.home())):
            self.assertTrue(c.call('suggest_references', project=folder, brief='x')['isError'], folder)

    def test_long_work_continues_between_calls(self):
        self.fake('import time, sys\ntime.sleep(1.5)\nopen("runs","a").write("1")\nprint("result", *sys.argv[1:])')
        c = self.client(ONE_TAKE_WAIT='0.3')
        first = c.call('suggest_references', project=str(self.song), brief='slow; $(house)')
        self.assertIn('Still working', first['content'][0]['text'])
        c.close()
        text = Client(self.repo, ONE_TAKE_WAIT='10')
        self.addCleanup(text.close)
        r = text.call('suggest_references', project=str(self.song), brief='slow; $(house)')
        self.assertIn('suggest slow; $(house)', r['content'][0]['text'])
        self.assertEqual((self.song/'runs').read_text(), '1')

    def test_failure_keeps_the_reason(self):
        self.fake('raise ValueError("No recordings for this brief")')
        r = self.client().call('suggest_references', project=str(self.song), brief='x')
        self.assertTrue(r['isError'])
        self.assertIn('No recordings for this brief', r['content'][0]['text'])

    def test_study_carries_named_pictures_and_sounds(self):
        self.song.mkdir()
        (self.song/'reference-1.png').write_bytes(b'png')
        (self.song/'melody-1.mp3').write_bytes(b'mp3')
        self.fake(f'print("## Reference 1\\nImage: {self.song}/reference-1.png\\nAudio: {self.song}/melody-1.mp3")')
        r = self.client().call('suggest_references', project=str(self.song), brief='x')
        self.assertEqual([x['type'] for x in r['content']], ['text', 'text', 'image', 'text', 'audio'])
        self.assertEqual(r['content'][3]['text'], 'melody 1:')
        old = self.client(version='2024-11-05').call('suggest_references', project=str(self.song), brief='x')
        self.assertNotIn('audio', [x['type'] for x in old['content']])

    def test_client_settings_point_at_the_launcher(self):
        for file in ('.mcp.json', '.cursor/mcp.json', '.gemini/settings.json'):
            server = json.loads((ROOT/file).read_text())['mcpServers']['one-take']
            self.assertTrue((ROOT/server['args'][0]).is_file())
        self.assertIn('mcp/start.sh', (ROOT/'.codex'/'config.toml').read_text())


if __name__ == '__main__':
    unittest.main()
