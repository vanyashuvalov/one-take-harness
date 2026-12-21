"""Host entry point for a new original. Run only in a stand-alone artist checkout."""
import json
from pathlib import Path
from random import SystemRandom
import shutil
import subprocess
import sys
import tempfile

SKETCH = """For this session do only the opening sketchbook exercise. Read TASTE and WORKFLOW, write twenty different one-sentence musical ideas in ideas.json, then stop. No choice, searches, sound inspection or music production. Materials will be available to the production session."""
PRODUCE = """The sketchbook stage is complete. Here are two optional starting ideas. You may use either, combine them or go in another direction. Skip new lists and choice.txt. Put your starting musical idea in start.txt before research. Continue through stages 2–5. Study any named recording and let discoveries reshape the music freely."""


def author(room, prompt, *, sketch):
    # Never resume a prior thread or import sketchbook history into production.
    args = ['codex','exec','--ephemeral','--no-subagents','--skip-git-repo-check',
            '--disable','memories','-c','memories.use_memories=false',
            '-c','memories.generate_memories=false','--sandbox','workspace-write']
    if sketch:
        args += ['-c','web_search="disabled"']
    subprocess.run(args+['-'], input=prompt, cwd=room, text=True, check=True)


def compose(room, brief, run=author):
    if not brief.strip():
        raise ValueError('Provide an original music brief on stdin')
    # Commit to positions before the list exists. All other sketches stay in a
    # temporary workspace, removed before the producer gets its first request.
    positions = SystemRandom().sample(range(20), 2)
    with tempfile.TemporaryDirectory(prefix='sketchbook-') as folder:
        work = Path(folder)
        (work/'kit').mkdir()
        for name in ('AGENTS.md','kit/TASTE.md','kit/WORKFLOW.md'):
            shutil.copyfile(room/name,work/name)
        run(work,brief+'\n\n'+SKETCH,sketch=True)
        source=work/'ideas.json'
        if source.is_symlink() or not source.is_file() or source.stat().st_size>65536:
            raise ValueError('Expected local ideas.json')
        ideas=json.loads(source.read_text())
        if (not isinstance(ideas,list) or len(ideas)!=20 or
                not all(isinstance(i,str) and i.strip() for i in ideas) or
                len({i.strip() for i in ideas})!=20):
            raise ValueError('Expected twenty distinct sketches')
        pair=[ideas[i] for i in positions]
    run(room,brief+'\n\n'+PRODUCE+'\n'+json.dumps(pair,ensure_ascii=False),sketch=False)


if __name__=='__main__':
    compose(Path.cwd(),sys.stdin.read())
