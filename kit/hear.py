"""Open recordings, picks or renders from any agent: cards as text, plots and audio as files to view.

.venv/bin/python kit/hear.py kick.wav pick-1a2b --start 0 --seconds 8
"""
import argparse
import json
from pathlib import Path
import sqlite3

from soundbox import SoundBox, active


def hear(*sounds, start=0, seconds=None, mode='stereo', box=None):
    """Return the text an agent should read. It names every plot and recording to open."""
    box = box or active() or SoundBox()
    lines, pages, clips = [], [], []
    for sound in sounds:
        try:
            result = box.listen(sound, start=start, seconds=seconds, mode=mode, auto=True)
        except (ValueError, KeyError, OSError, RuntimeError) as error:
            if len(sounds) == 1:
                raise
            lines.append(f'## {sound} | cannot open: {error}')  # The others are still worth reading.
            continue
        lines.append(f"## {sound} | {result['start']:g}-{result['start']+result['seconds']:g}s "
                     f"{result['channels']}ch {result['rate']}Hz" + ('' if mode == 'stereo' else ' '+mode))
        lines += [f'note: {n}' for n in result['notes']]
        for page in result.get('screens', []):
            lines += [json.dumps(card, ensure_ascii=False, allow_nan=False) for card in page['cards']]
            pages.append(page['file'])
            for card in page['cards']:
                if card['kind'] == 'source':
                    solo = box.listen(card['id'], seconds=8, screens=False)
                    clips.append(f"{solo['file']}  dry source {card['id']} {card['name']}")
        clips.append(f"{result['file']}  {sound}")
    if pages:
        lines += ['', 'Open every plot with your image tool:', *dict.fromkeys(pages)]
    lines += ['', 'Attach the audio if your host accepts sound. Otherwise the cards and plots are the evidence:',
              *dict.fromkeys(clips)]
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('sound', nargs='+', help='file, Sound Box ID or pick ID')
    parser.add_argument('--start', type=float, default=0)
    parser.add_argument('--seconds', type=float)
    parser.add_argument('--mode', default='stereo', choices=('stereo', 'mono', 'left', 'right', 'mid', 'side'))
    args = parser.parse_args()
    try:
        print(hear(*args.sound, start=args.start, seconds=args.seconds, mode=args.mode))
    except (ValueError, KeyError, OSError, RuntimeError, sqlite3.Error) as error:
        parser.exit(1, f'Cannot open: {error}\n')


if __name__ == '__main__':
    main()
