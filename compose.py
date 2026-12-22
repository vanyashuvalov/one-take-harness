"""Host entry point for a new original. Run only in a stand-alone artist checkout."""
import json
from pathlib import Path

import shutil
import subprocess
import sys
import tempfile

# Both the standalone release and the development checkout use the same draw.
_root = Path(__file__).resolve().parent
sys.path.insert(0, str((_root if (_root/'kit').is_dir() else _root.parent)/'kit'))
from sketchbook import draw

SKETCH = """Private sketch worker. Do not delegate or draw. The host handles the draw. Read TASTE and WORKFLOW, write twenty different one-sentence musical ideas in ideas.json, then stop. No choice, searches, sound inspection or music production. Materials will be available to the production session."""
PRODUCE = """Stage 1 is complete. The two sketches below are optional. Begin with stage 2 research, including any named recording. Choose a musical direction only after completing that research, in stage 3. Continue through delivery."""


def author(room, prompt, *, sketch):
    # Never resume a prior thread or import sketchbook history into production.
    args = ['codex','exec','--ephemeral','--no-subagents','--skip-git-repo-check',
            '--disable','memories','-c','memories.use_memories=false',
            '-c','memories.generate_memories=false','--sandbox','workspace-write']
    if sketch:
        args += ['-c','web_search="disabled"']
    # A chat host must only see the pair, including when the sketchbook fails.
    sink=subprocess.DEVNULL if sketch else None
    subprocess.run(args+['-'], input=prompt, cwd=room, text=True, check=True, stdout=sink, stderr=sink)


def compose(room, brief, run=author, *, pair_only=False):
    if not brief.strip():
        raise ValueError('Provide an original music brief on stdin')
    # Remove the private list before the producer starts.
    with tempfile.TemporaryDirectory(prefix='sketchbook-') as folder:
        work = Path(folder)
        (work/'kit').mkdir()
        for name in ('AGENTS.md','kit/TASTE.md','kit/WORKFLOW.md'):
            shutil.copyfile(room/name,work/name)
        run(work,brief+'\n\n'+SKETCH,sketch=True)
        source=work/'ideas.json'
        if source.is_symlink() or not source.is_file() or source.stat().st_size>65536:
            raise ValueError('Expected local ideas.json')
        pair=draw(source.read_bytes())
    if pair_only:
        return pair
    run(room,brief+'\n\n'+PRODUCE+'\n'+json.dumps(pair,ensure_ascii=False),sketch=False)


if __name__=='__main__':
    if sys.argv[1:]==['--pair-only']:
        print(json.dumps(compose(Path.cwd(),sys.stdin.read(),pair_only=True),ensure_ascii=False))
    elif len(sys.argv)==1:
        compose(Path.cwd(),sys.stdin.read())
    else:
        raise SystemExit('Use compose.py [--pair-only] < brief.txt')
