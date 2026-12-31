"""What the song folder asked to study. A repeated call with the same request finds the same study."""
import json
from pathlib import Path
import secrets

ROOT = Path(__file__).resolve().parents[1]


def current(project):
    try:
        return json.loads((Path(project)/'.study'/'request.json').read_text())
    except (OSError, ValueError):
        return None


def note(project, brief, artist='', replace=''):
    """Write the request down and return it."""
    project, brief = Path(project).resolve(), ' '.join(str(brief).split())
    if not brief:
        raise ValueError('Name a style, such as "Ken Carson rage"')
    if project == ROOT:
        raise ValueError('Do this in the folder of the song, not in the folder of One Take')
    study = project/'.study'
    if replace and not (study/'study.txt').is_file():
        raise ValueError('Nothing to replace yet. Study references first')
    new = dict(brief=brief, artist=str(artist or ''), replace=str(replace or ''))
    row = current(project) or {}
    if any(row.get(k) != v for k, v in new.items()):
        row = dict(new, code=secrets.token_hex(4))
        study.mkdir(parents=True, exist_ok=True)
        (study/'request.json').write_text(json.dumps(row, ensure_ascii=False)+'\n')
    return row


def finished(project):
    """The study of the current request, or None."""
    row, text = current(project), Path(project)/'.study'/'study.txt'
    if row and text.is_file() and text.read_text().startswith(row['code']+'\n'):
        return text.read_text().split('\n', 1)[1]
    return None
