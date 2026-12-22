"""Draw two optional musical directions. Standard library only."""
import json
from random import SystemRandom
import subprocess
import sys
import tempfile

LIMIT = 65536
TASK = """Sketch only. Do not delegate, research, choose a favorite or produce music.
Write 20 distinct one-sentence musical possibilities for the supplied brief.
Respect what the listener wants to recognize and how much room they leave.
Would the ideas still differ with identical instruments and no titles?
Return only a JSON array of 20 strings."""


def draw(data):
    # Never echo rejected input. A production session should only see the pair.
    if len(data) > LIMIT:
        raise ValueError
    ideas = json.loads(data)
    if not isinstance(ideas, list) or len(ideas) != 20:
        raise ValueError
    if not all(isinstance(i, str) and i.strip() for i in ideas):
        raise ValueError
    if len({' '.join(i.split()).casefold() for i in ideas}) != 20:
        raise ValueError
    for idea in ideas:
        idea.encode('utf-8')
    return SystemRandom().sample(ideas, 2)


def from_worker(command, brief):
    # Only the host chooses a trusted adapter. No shell or project files in its cwd.
    if not command or not brief.strip() or len(brief.encode()) > LIMIT:
        raise ValueError
    request = json.dumps({'task': TASK, 'brief': brief}).encode()
    with tempfile.TemporaryDirectory(prefix='sketchbook-') as folder:
        with tempfile.TemporaryFile() as out:
            subprocess.run(command, input=request, stdout=out, stderr=subprocess.DEVNULL,
                           cwd=folder, check=True, timeout=300)
            out.seek(0)
            return draw(out.read(LIMIT + 1))


def main(args):
    try:
        if args[:1] == ['--worker']:
            pair = from_worker(args[1:], sys.stdin.buffer.read(LIMIT + 1).decode())
        elif not args:
            pair = draw(sys.stdin.buffer.read(LIMIT + 1))
        else:
            raise ValueError
    except (ValueError, RecursionError, OSError, subprocess.SubprocessError):
        sys.exit('Sketchbook failed. Check the worker and provide 20 distinct nonempty strings as JSON (64 KiB max).')
    print(json.dumps(pair, ensure_ascii=False))


if __name__ == '__main__':
    main(sys.argv[1:])
