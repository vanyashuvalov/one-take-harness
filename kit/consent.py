"""The listener's permission to download references for study. Asked once in the chat, kept with this installation."""
import json
import os
from pathlib import Path
import time

FILE = Path(os.environ.get('ONE_TAKE_CONSENT') or Path(__file__).resolve().parents[1]/'.consent.json')
QUESTION = ('To learn a style, One Take downloads a few public recordings and lessons, mostly from YouTube, and analyzes them on your computer. '
            'Some sites do not permit downloads, so this is your decision. The files stay in the song folder and never go into the track. '
            'May One Take do this for your songs without asking each time?')


def given():
    """{'date', 'said'} or None."""
    try:
        row = json.loads(FILE.read_text())
        return row if row.get('said') and row.get('date') else None
    except (OSError, ValueError, AttributeError):
        return None


def needed():
    """What the agent has to do when there is no permission yet, in one line."""
    how = ('call allow_downloads with their words' if os.environ.get('ONE_TAKE_MCP') else
           'run .venv/bin/python kit/prep.py allow --said "<their words>"')
    return (f'The listener has not been asked yet. Ask them now in this chat, in their language, and wait for the reply: "{QUESTION}" '
            f'After a yes {how}, then repeat this step. After a no, write nothing and ask what to study instead. Never answer for them.')


def record(said, allowed=True):
    """Keep the listener's answer in their own words. A refusal withdraws an earlier permission."""
    said = str(said or '').strip()
    if not said:
        raise ValueError(needed())
    if not allowed:
        FILE.unlink(missing_ok=True)
        return 'Downloads are off. Ask the listener what to study instead.'
    FILE.write_text(json.dumps({'date': time.strftime('%Y-%m-%d'), 'said': said[:300]}, ensure_ascii=False)+'\n')
    return 'Saved for all songs. The listener can withdraw it at any time. One Take now finds, downloads and studies references by itself.'
