"""References on the listener's word. The agent names a style, the listener runs one command, One Take does the rest."""
import json
import os
from pathlib import Path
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


def suggest(project, brief, artist='', replace=''):
    """Write the proposal down and return the question. Nothing is searched or downloaded here."""
    project = Path(project).resolve()
    brief = ' '.join(str(brief).split())
    if not brief:
        raise ValueError('Name a style, such as "Ken Carson rage"')
    if project == ROOT:
        raise ValueError('Do this in the folder of the song, not in the folder of One Take')
    if replace and not (project/'.study'/'study.txt').is_file():
        raise ValueError('Nothing to replace yet. Study references first')
    (project/'.study').mkdir(parents=True, exist_ok=True)
    row = dict(code=secrets.token_hex(4), project=str(project), brief=brief, artist=str(artist or ''), replace=str(replace or ''), said='')
    (project/'.study'/'proposal.json').write_text(json.dumps(row, ensure_ascii=False)+'\n')
    LAST.write_text(json.dumps(dict(project=str(project), code=row['code']), ensure_ascii=False)+'\n')
    what = f'other music in place of reference {row["replace"]}, style: {brief}' if replace else brief
    return '\n'.join([
        'PROPOSED. Nothing has been searched or downloaded, and you download nothing. The listener runs One Take themselves.',
        'Send them this message now, in their language, with the command in its own bash block, then end your turn:',
        '',
        f'References: {what}. Run this command, it takes one to three minutes. One Take picks two recordings and a lesson, mostly from YouTube, '
        'downloads them to your computer and analyzes them. Some sites do not permit downloads, so this is your decision. '
        'The files stay in the song folder and never go into the track.',
        '```bash',
        command(),
        '```',
        'Write "done" when it finishes, or name other music.',
        '',
        'After "done": '+('read_study.' if os.environ.get('ONE_TAKE_MCP') else '.venv/bin/python kit/prep.py read in the song folder.')
        +' If they answer yes instead of running it, '+_pass_on()+'.',
    ])


def _pass_on():
    return ('call start_study with their words' if os.environ.get('ONE_TAKE_MCP') else
            'run .venv/bin/python kit/prep.py start --said "<their words>" in the song folder')


def approve(project, said):
    row = current(project)
    if not row:
        raise ValueError('No proposal yet. Name a style first with '+('suggest_references' if os.environ.get('ONE_TAKE_MCP') else 'kit/prep.py suggest "<style>"'))
    said = ' '.join(str(said or '').split())
    if not said:
        raise ValueError('Quote the words of the listener')
    if not row['said']:
        row.update(said=said[:300], date=time.strftime('%Y-%m-%d'))
        (Path(project)/'.study'/'proposal.json').write_text(json.dumps(row, ensure_ascii=False)+'\n')
    return row


def finished(project):
    """The study of the current proposal, or None."""
    row, text = current(project), Path(project)/'.study'/'study.txt'
    if row and row['said'] and text.is_file() and text.read_text().startswith(row['code']+'\n'):
        return text.read_text().split('\n', 1)[1]
    return None


def waiting():
    return (f'The references are not ready. Give the listener this command in a bash block and wait until they write "done": {command()} '
            f'If they said yes in this chat instead, {_pass_on()}.')


def go():
    """Run by the listener in a terminal, which is their yes."""
    if not sys.stdin.isatty():
        return 'This command is for the listener. Give it to them in the chat.'
    last = _read(LAST)
    row = current(last['project']) if last else None
    if not row:
        return 'No question about references is open. Ask your agent for music first.'
    print(f"References: {row['brief']}. One Take downloads and analyzes them, one to three minutes.")
    approve(row['project'], 'ran the command in a terminal')
    r = subprocess.run([sys.executable, str(ROOT/'kit'/'prep.py'), 'start'], cwd=row['project'], stdout=subprocess.DEVNULL)
    if r.returncode or finished(row['project']) is None:
        return 'The references could not be prepared. Send the lines above to your agent.'
    print('Done. Go back to the chat and write: done')


if __name__ == '__main__':
    sys.exit(go())
