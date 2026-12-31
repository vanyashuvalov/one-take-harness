"""References on the listener's word. The agent names a style, the listener permits it, One Take does the rest."""
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
LAST = ROOT/'.proposal.json'      # The command needs no arguments


def _read(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def current(project):
    return _read(Path(project)/'.study'/'proposal.json')


def command():
    return f'sh {shlex.quote(str(ROOT/"mcp"/"go.sh"))}'


_NO = r"(?:\b(?:не|без|нельзя|dont|not|no|never|without)\b)"
_GIVEN = r'(?:скач|загруз|кача|разреш|download|permi|allow)'


def permits(said, asked):
    """A request for music is no permission. Before the question only words about the download count, after it any answer but a no."""
    text = said.casefold().replace("'", '').replace('’', '')
    if re.search(_NO+r'\W+(?:\w+\W+){0,2}'+_GIVEN, text) or re.match(r'\W*(?:нет|no|nope|stop|стоп)\b', text):
        return False
    return bool(asked or re.search(r'\b'+_GIVEN, text))


def ask(project, brief, artist='', replace='', said=''):
    """Write the request down and return it. The permission of the listener covers the whole song, also replacements."""
    project = Path(project).resolve()
    brief, said = ' '.join(str(brief).split()), ' '.join(str(said or '').split())[:300]
    if not brief:
        raise ValueError('Name a style, such as "Ken Carson rage"')
    if project == ROOT:
        raise ValueError('Do this in the folder of the song, not in the folder of One Take')
    if replace and not (project/'.study'/'study.txt').is_file():
        raise ValueError('Nothing to replace yet. Study references first')
    new = dict(brief=brief, artist=str(artist or ''), replace=str(replace or ''))
    row = current(project) or {}
    if any(row.get(k) != v for k, v in new.items()):
        row = dict(new, code=secrets.token_hex(4), project=str(project), asked=row.get('asked', False), said=row.get('said', ''), date=row.get('date', ''))
    if said and not row['said'] and permits(said, row.get('asked')):
        row.update(said=said, date=time.strftime('%Y-%m-%d'))
    if not row['said']:
        row['asked'] = True      # The caller prints the question now
    _save(project, row)
    return row


def _save(project, row):
    study = Path(project)/'.study'
    study.mkdir(parents=True, exist_ok=True)
    (study/'proposal.json').write_text(json.dumps(row, ensure_ascii=False)+'\n')
    LAST.write_text(json.dumps(dict(project=str(project), code=row['code']), ensure_ascii=False)+'\n')


def question(row):
    how = ('call references again with the same arguments and their words in said' if os.environ.get('ONE_TAKE_MCP') else
           'run the same command again with --said "<their words>"')
    return '\n'.join([
        'Nothing has been downloaded yet. Ask the listener now, in their language, then end your turn:',
        '',
        f"May One Take study references for {row['brief']}? It picks two recordings and a lesson, mostly from YouTube, downloads them to your "
        'computer and analyzes them, a few minutes. Some sites do not permit downloads, so this is your decision. '
        'The files stay in the song folder and never go into the track. Reply yes, or name other music.',
        '',
        f'After a yes {how}. If you would rather not start it yourself, give them this command to run: {command()}',
    ])


def finished(project):
    """The study of the current request, or None."""
    row, text = current(project), Path(project)/'.study'/'study.txt'
    if row and row['said'] and text.is_file() and text.read_text().startswith(row['code']+'\n'):
        return text.read_text().split('\n', 1)[1]
    return None


def go():
    """Run by the listener in a terminal, which is their yes."""
    if not sys.stdin.isatty():
        return 'This command is for the listener. Give it to them in the chat.'
    last = _read(LAST)
    row = current(last['project']) if last else None
    if not row:
        return 'No question about references is open. Ask your agent for music first.'
    print(f"References: {row['brief']}. One Take downloads and analyzes them, one to three minutes.")
    ask(row['project'], row['brief'], row['artist'], row['replace'], 'ran the command in a terminal')
    r = subprocess.run([sys.executable, str(ROOT/'kit'/'prep.py'), 'study'], cwd=row['project'], stdout=subprocess.DEVNULL)
    if r.returncode or finished(row['project']) is None:
        return 'The references could not be prepared. Send the lines above to your agent.'
    print('Done. Go back to the chat and write: done')


if __name__ == '__main__':
    sys.exit(go())
