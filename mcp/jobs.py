"""Long work in a process of its own. It outlives the call that started it, the same call finds it again."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
WAIT = float(os.environ.get('ONE_TAKE_WAIT', 45))      # Clients often stop a call after 60 s


def environment(mcp=True):
    path = os.environ.get('PATH', '')
    extra = [p for p in ('/opt/homebrew/bin', '/usr/local/bin', '/usr/bin', '/bin') if p not in path.split(':')]
    env = dict(os.environ, PATH=':'.join(filter(None, [path, *extra])), PYTHONUNBUFFERED='1')
    env.pop('ONE_TAKE_MCP', None)
    if mcp:
        env['ONE_TAKE_MCP'] = '1'
    env['PYTHONPATH'] = f"{ROOT/'kit'}:{ROOT/'kit'/'arrival'}"
    return env


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


def job(command, cwd, again, key=None, wait=None, mcp=True):
    """Run a command that outlives this call and even this server. Returns (finished, ok, output)."""
    store = Path(cwd)/'.study'/'jobs'
    store.mkdir(parents=True, exist_ok=True)
    base = store/hashlib.sha256(json.dumps(key or command).encode()).hexdigest()[:16]
    state, done, log = (base.with_suffix(s) for s in ('.pid', '.done', '.log'))
    fresh = not done.is_file() and not (state.is_file() and alive(int(state.read_text() or 0)))
    if fresh:
        child = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--job', str(base), *command], cwd=str(cwd),
                                 env=environment(mcp), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
        state.write_text(str(child.pid))
        threading.Thread(target=child.wait, daemon=True).start()
    end = time.monotonic()+(wait or WAIT)
    while not done.is_file():
        if time.monotonic() > end:
            told = base.with_suffix('.err')
            steps = re.findall(r'^step: (.+)$', told.read_text(errors='replace'), re.M) if told.is_file() else []
            return False, True, f'Still working{": "+steps[-1] if steps else ""}. {again}'
        if not alive(int(state.read_text() or 0)) and not done.is_file():
            state.unlink()
            return True, False, 'The process stopped early. Call the tool again.'
        time.sleep(.25)
    code = int(done.read_text())
    output = log.read_text(errors='replace').strip()
    # The next equal call is a new request.
    for file in (state, done):
        file.unlink()
    return True, code == 0, output


def work(base, command):
    base = Path(base)
    with base.with_suffix('.log').open('w') as out, base.with_suffix('.err').open('w') as err:
        code = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=out, stderr=err).returncode
    if code:
        tail = [x for x in base.with_suffix('.err').read_text(errors='replace').splitlines() if x.strip()][-1:]
        with base.with_suffix('.log').open('a') as out:
            out.write('\n'+''.join(tail)[:600])
    part = base.with_suffix('.part')
    part.write_text(str(code))
    part.rename(base.with_suffix('.done'))


if __name__ == '__main__' and sys.argv[1:2] == ['--job']:
    work(sys.argv[2], sys.argv[3:])
