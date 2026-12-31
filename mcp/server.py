#!/usr/bin/env python3
"""One Take MCP server. Standard library only, so it starts before anything is installed.

Setup, references and sounds run in separate processes. Their inner work never reaches the
agent, only a short answer does. The agent writes the music itself in Python with Session.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading

from jobs import environment, job

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT/'.venv'/'bin'/'python'
VERSIONS = ('2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05')

INSTRUCTIONS = """One Take makes original music on this computer. You are the composer, these tools prepare the material.

For every new track, in this order:
1. references: name the style. One Take finds two recordings and a lesson, mostly on YouTube, downloads them to this computer and analyzes them. That needs the listener's permission. If their message already gives it, pass their words in said. Otherwise call without said, ask them the question it returns and end your turn.
   The answer is the whole study: tempo, key, form, notes of each part, drum strokes, timbre, balance, pictures, audio and paths to the separated stems and MIDI. It takes a few minutes: while it says Still working, call again. The recordings serve only as study: write your own notes and never sample them. Do not study files found on this computer or earlier songs unless the listener gave them to you.
2. find_sounds: name the drums and instruments you heard. Then choose a drum pack. Returns a ready starter script.
3. Save the starter as song.py in the project folder. Write your own notes, arrangement and mix in it with Session, then run it with the Python path it names. guide() lists the calls.
4. Read the table that s.export returns, fix what it reports and export again.
A request for a track or a beat means the full length of the references, usually 60 to 100 bars, with sections that differ.

Sounds come from find_sounds and s.box (drum samples, Surge XT synths, sampled instruments). Do not write oscillators, noise drums, a mixer or a WAV writer of your own: a NumPy or SciPy track skips the sound library, the mix check and later edits.
No need to open the source code of this project. If a tool fails, say what failed instead of working around it.
The references are the base of the song. Until the study has arrived, choose no sounds and write nothing. Never answer for the listener.
If a tool says that One Take is not installed, call install.
To change an existing song: s = Session.open() in its folder, change only what was asked."""

PROJECT = {'type': 'string', 'description': 'Absolute path of the folder for this song. One folder per song, created if missing.'}


def text_list(description):
    return {'type': 'array', 'items': {'type': 'string'}, 'description': description}


def tool(name, description, properties, required=(), **hints):
    return dict(name=name, description=description, annotations=hints,
                inputSchema=dict(type='object', properties=properties, required=list(required), additionalProperties=False))


TOOLS = [
    tool('setup', 'Check what is installed. Only needed when another tool says that One Take is not installed.', {}, readOnlyHint=True),
    tool('install', 'Install what is missing into this folder, about 700 MB and several minutes. Needed once. Tell the listener '
         'first.', {}),
    tool('references', 'Step 1. Study music in the style of the song. With said, One Take downloads two recordings and a lesson, mostly from '
         'YouTube, analyzes them and returns the whole study. Without said it downloads nothing and returns the question for the listener. '
         'Safe to repeat: the same call continues the work or returns the finished study.',
         {'project': PROJECT, 'brief': {'type': 'string', 'description': 'Style in search words, such as "Ken Carson rage". '
                                        'Nothing else: every extra word changes which music is found.'},
          'artist': {'type': 'string', 'description': 'The artist named by the listener, if any.'},
          'said': {'type': 'string', 'description': 'The words of the listener that permit the download, quoted from this chat. A request for music is not a permission. Leave out if they have not.'},
          'replace': {'type': 'array', 'items': {'type': 'integer'}, 'description': 'Only after a study: numbers of references that do not '
                      'suit the brief, such as [2]. The permission still holds.'}},
         ('project', 'brief'), openWorldHint=True),
    tool('find_sounds', 'Step 2. Find drum packs and playable synths and instruments. Call again with pack to import the '
         'drums and get the starter script.',
         {'project': PROJECT, 'character': {'type': 'string', 'description': 'Style and tone of the drums, such as "distorted rage trap".'},
          'drums': text_list('Drums to pick from the pack. Default 808, kick, clap, hat. An empty list for music without drums.'),
          'instruments': text_list('Two to five melodic sounds as tag and instrument, such as ["saw lead", "dark pad", "bright pluck", "felt piano", "strings"]. Search is literal. The 808 is a drum here and plays notes.'),
          'pack': {'type': 'string', 'description': 'ID from the first call, such as "P01".'}},
         ('project', 'character'), openWorldHint=True),
    tool('guide', 'How to write music with Session: calls, arrangement, mix, edits. Read "compose" before writing song.py.',
         {'topic': {'type': 'string', 'enum': ['compose', 'session', 'rack', 'patterns', 'sounds']}}, readOnlyHint=True),
]
GUIDES = dict(compose='mcp/COMPOSE.md', session='kit/SESSION.md', rack='kit/RACK.md', patterns='kit/PATTERNS.md',
              sounds='kit/SOUND_BOX.md')


def missing():
    """What the installer needs and cannot install itself."""
    path = environment()['PATH']
    machine = os.uname()
    python = 'python3.13' if (machine.sysname, machine.machine) == ('Darwin', 'x86_64') else 'python3.14'
    return [t for t in (python, 'ffmpeg', 'ffprobe', 'curl', 'git') if not shutil.which(t, path=path)]


def check():
    if not PYTHON.exists():
        return False, ['Python environment']
    code = ('import json, prep\nfrom session import Session\nprint(json.dumps(prep.check_env()))')
    try:
        r = subprocess.run([str(PYTHON), '-c', code], cwd=str(ROOT), env=environment(), stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=40)
        status = json.loads(r.stdout)
    except (ValueError, OSError, subprocess.SubprocessError):
        return False, ['Python packages']
    gaps = [n for n, k in (('ffmpeg', 'ffmpeg'), ('ffprobe', 'ffprobe')) if not status[k]]
    return not gaps, gaps+[n for n, k in (('Surge XT synths', 'surge_xt'), ('stem separation', 'htdemucs')) if not status[k]]


def setup(start):
    running = ROOT/'.study'/'jobs'
    command = ['sh', str(ROOT/'install.sh')]
    base = running/hashlib.sha256(json.dumps(command).encode()).hexdigest()[:16]
    ready, gaps = (False, []) if base.with_suffix('.pid').is_file() else check()
    if ready and not gaps:
        return True, 'One Take is ready. Start with references.'
    if not start and not base.with_suffix('.pid').is_file():
        return True, (('One Take works, but without: ' if ready else 'One Take is not installed here. Missing: ')+', '.join(gaps)
                      + '. Tell the listener that it takes about 700 MB and several minutes, then call install.'
                      + (' You can also continue without them.' if ready else ''))
    tools = missing()
    if tools:
        how = 'brew install '+' '.join(sorted({dict([('ffprobe', 'ffmpeg'), ('python3.14', 'python@3.14'), ('python3.13', 'python@3.13')]).get(t, t) for t in tools})) \
            if sys.platform == 'darwin' else 'install them with the system package manager, see INSTALL.md'
        return False, f"The computer lacks {', '.join(tools)}. Ask the listener to approve: {how}. Then call install again."
    finished, ok, output = job(command, ROOT, 'Call install again to follow it.')
    if not finished:
        log = base.with_suffix('.log')
        last = log.read_text(errors='replace').strip().splitlines()[-1:] if log.is_file() else []
        return True, 'Installing. Call install again to follow it.'+(f' Now: {last[0][:160]}' if last else '')
    if not ok:
        return False, 'Installation failed.\n'+output[-1200:]
    ready, gaps = check()
    return ready, 'One Take is ready. Start with references.' if ready else 'Still missing: '+', '.join(gaps)


def folder(args):
    raw = str(args.get('project') or '').strip()
    path = Path(raw).expanduser()
    if not raw or not path.is_absolute():
        raise ValueError('project must be an absolute folder path, such as "'+str(Path.home()/'Music'/'One Take'/'my-song')+'"')
    path = path.resolve()
    if path in (Path.home().resolve(), Path('/')):
        raise ValueError('Choose a separate folder for the song')
    path.mkdir(parents=True, exist_ok=True)
    return path


def ids(value):
    value = value.split(',') if isinstance(value, str) else value or []
    return ','.join(str(v).strip() for v in value if str(v).strip())


def prepare(name, args):
    project = folder(args)
    if not PYTHON.exists():
        return False, 'One Take is not installed yet. Tell the listener that it takes about 700 MB and several minutes, then call install.'
    command = [str(PYTHON), str(ROOT/'kit'/'prep.py')]
    key = None
    if name == 'references':
        command += ['references', str(args['brief'])[:200]]
        if args.get('artist'):
            command += ['--artist', str(args['artist'])[:80]]
        if args.get('replace'):
            command += ['--replace', ids(args['replace'])]
        # The same request in other words of permission is still the same work.
        key = [*command, bool(args.get('said'))]
        if args.get('said'):
            command += ['--said', str(args['said'])[:300]]
    else:
        if not any((project/f).is_file() for f in ('.study/reference_ready.json', 'song.json')):
            return False, ('No study yet, and everything in the song rests on it. Finish references first.')
        command += ['palette', str(args['character'])[:200], '--drums', 'none' if args.get('drums') == [] else ids(args.get('drums')) or '808,kick,clap,hat',
                    '--instruments', ids(args.get('instruments'))]
        if args.get('pack'):
            command += ['--pack', str(args['pack'])]
    _, ok, output = job(command, project, f'Call {name} again with the same arguments to get the result.', key)
    return ok, output or 'No answer'


def attachments(text):
    """Pictures and sounds named in the answer travel with it, each under its name. The agent opens nothing itself."""
    out = []
    kinds = [('Image', 'image', 'image/png', 4, 2_000_000)]+([('Audio', 'audio', 'audio/mpeg', 8, 400_000)] if LISTENS else [])
    for word, kind, mime, most, size in kinds:
        for path in re.findall(rf'^{word}: (.+)$', text, re.M)[:most]:
            file = Path(path)
            if file.is_file() and file.stat().st_size < size:
                out += [{'type': 'text', 'text': file.stem.replace('-', ' ')+':'},
                        {'type': kind, 'data': base64.b64encode(file.read_bytes()).decode(), 'mimeType': mime}]
    return out


def call(name, args):
    if name in ('setup', 'install'):
        ok, text = setup(name == 'install')
    elif name == 'guide':
        topic = args.get('topic') or 'compose'
        if topic not in GUIDES:
            raise ValueError('Topics: '+', '.join(GUIDES))
        ok, text = True, (ROOT/GUIDES[topic]).read_text()
    elif name in ('references', 'find_sounds'):
        ok, text = prepare(name, args)
    else:
        raise ValueError('Unknown tool: '+str(name))
    return dict(content=[{'type': 'text', 'text': text}, *attachments(text)], isError=not ok)


LOCK = threading.Lock()
LISTENS = False


def send(payload):
    with LOCK:
        sys.stdout.write(json.dumps(payload, ensure_ascii=False)+'\n')
        sys.stdout.flush()


def answer(message):
    global LISTENS
    number, method, params = message.get('id'), message.get('method'), message.get('params') or {}
    if number is None:
        return
    if method == 'initialize':
        asked = params.get('protocolVersion')
        # The first protocol version had no audio content.
        LISTENS = asked in VERSIONS[:-1] and os.environ.get('ONE_TAKE_AUDIO') != '0'
        result = dict(protocolVersion=asked if asked in VERSIONS else VERSIONS[0], capabilities={'tools': {}},
                      serverInfo=dict(name='one-take', version=json.loads((ROOT/'release.json').read_text())['version']),
                      instructions=INSTRUCTIONS)
    elif method == 'tools/list':
        result = dict(tools=TOOLS)
    elif method == 'ping':
        result = {}
    elif method == 'tools/call':
        try:
            result = call(params.get('name'), params.get('arguments') or {})
        except KeyError as e:
            result = dict(content=[{'type': 'text', 'text': f'Missing argument: {e.args[0]}'}], isError=True)
        except Exception as e:
            result = dict(content=[{'type': 'text', 'text': str(e) or type(e).__name__}], isError=True)
    else:
        send(dict(jsonrpc='2.0', id=number, error=dict(code=-32601, message=f'Method not found: {method}')))
        return
    send(dict(jsonrpc='2.0', id=number, result=result))


def main():
    threads = []
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if isinstance(message, dict):
            # A study may take a while. The client can still ping or list tools meanwhile.
            t = threading.Thread(target=answer, args=(message,))
            t.start()
            threads.append(t)
    for t in threads:
        t.join()


if __name__ == '__main__':
    main()
