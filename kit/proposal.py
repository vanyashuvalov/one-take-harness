"""References on the listener's word. The agent names a style, the listener answers in the chat, One Take does the rest.

The answer itself starts the download: apps with hooks run answer() on the listener's message (mcp/answer.sh).
Elsewhere the agent passes the words on.
"""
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
LAST = ROOT/'.proposal.json'      # The hook knows the chat, not the song folder
_YES = r'\W*(?:да|ага|угу|ок|окей|давай|можно|разрешаю|скачивай|качай|скачай|конечно|хорошо|согласен|согласна|yes|yep|yeah|sure|okay|ok|allow|approve|approved|go ahead)\b'
_NO = r"\b(?:нет|не|no|not|don't|dont|stop|стоп)\b"


def _read(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def current(project):
    return _read(Path(project)/'.study'/'proposal.json')


def agrees(text):
    """A plain yes at the start of a message. Anything else stays with the agent."""
    return bool(re.match(_YES, str(text), re.I)) and not re.search(_NO, str(text)[:80], re.I)


def question(row, russian=False):
    what = row['brief']
    if russian:
        what = f"другая музыка вместо референса {row['replace']}, стиль: {what}" if row['replace'] else what
        return (f'Референсы: {what}. One Take сам выберет две записи и урок, в основном с YouTube, скачает их на твой компьютер и разберёт. '
                'Некоторые сайты не разрешают скачивание, поэтому решаешь ты. Файлы останутся в папке песни и в трек не попадут. '
                'Ответь «да» или назови другую музыку.')
    what = f"other music in place of reference {row['replace']}, style: {what}" if row['replace'] else what
    return (f'References: {what}. One Take will pick two recordings and a lesson, mostly from YouTube, download them to your computer and analyze '
            'them. Some sites do not permit downloads, so this is your decision. The files stay in the song folder and never go into the track. '
            'Reply yes, or name other music.')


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
    mcp = os.environ.get('ONE_TAKE_MCP')
    return '\n'.join([
        f'PROPOSED {row["code"]}. Nothing has been downloaded, and you download nothing. Ask the listener now, in their language, then end your turn:',
        '',
        f'"{question(row)}"',
        '',
        'Their yes starts One Take. '+('Then call read_study.' if mcp else 'Then run .venv/bin/python kit/prep.py read in the song folder.')
        +' If it says that nothing has started, pass their words on as it tells you.',
    ])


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
    if os.environ.get('ONE_TAKE_MCP'):
        how = 'call start_study with their words'
    else:
        how = 'run .venv/bin/python kit/prep.py start --said "<their words>" in the song folder'
    return (f'Nothing has started. If the listener has not answered, wait for them. If they said yes in this chat, {how}: One Take does the rest. '
            f'Or let them start it themselves: give them this command in a bash block and wait until they say that it is done: sh {shlex.quote(str(ROOT/"mcp"/"go.sh"))}')


def answer():
    """Called by the app after each turn, to show an open question, and with each message of the listener, to catch their yes."""
    try:
        event = json.load(sys.stdin)
        last = _read(LAST)
        ended = event.get('hook_event_name') == 'Stop'
        if not last or not (ended or agrees(event.get('prompt') or '')):
            return
        project = Path(last['project'])
        row = current(project)
        # The code of the proposal proves that this chat asked, not another one.
        chat = Path(event.get('transcript_path') or '')
        if not row or row['code'] != last['code'] or row['said'] or not chat.is_file() or row['code'] not in chat.read_text(errors='replace'):
            return
        if ended:
            # The listener sees the question in our words, whatever the agent made of it.
            if not row.get('shown'):
                (project/'.study'/'proposal.json').write_text(json.dumps(dict(row, shown=True), ensure_ascii=False)+'\n')
                print(json.dumps(dict(systemMessage=question(row, bool(re.search('[а-яё]', event.get('last_assistant_message') or '', re.I)))), ensure_ascii=False))
            return
    except (OSError, ValueError, KeyError, AttributeError):
        return
    approve(project, event['prompt'])
    r = subprocess.run([sys.executable, str(ROOT/'kit'/'prep.py'), 'start'], cwd=project, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if finished(project) is None:
        print('The listener said yes, but One Take could not prepare the references: '+((r.stderr or r.stdout).strip().splitlines() or ['unknown error'])[-1][:400])
        return
    print(f'The listener said yes to the references, so One Take downloaded and analyzed them on their behalf. The study is ready in {project}. '
          'Read it with the tool read_study, or run in that folder: '
          f'{ROOT}/.venv/bin/python {ROOT}/kit/prep.py read. Then go on with the song.')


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
    sys.exit(go() if sys.argv[1:] == ['go'] else answer())
