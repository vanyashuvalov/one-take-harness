"""Optional Codex CLI runner for a new original in a standalone checkout.

With Codex CLI installed and signed in, run .venv/bin/python compose.py < brief.txt.
Use --pair-only for just the sketches. Other agents can follow AGENTS.md directly.
"""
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
PRODUCE = """Stage 1 (sketches) and Stage 2 (reference research, download and analysis) are ALREADY COMPLETE. Do not spawn a researcher or restrict references to text-only. Read the prepared RESEARCH.md report and open all listed images below, choose a musical direction in stage 3, and continue through delivery."""


def author(room, prompt, *, sketch):
    # Never resume a prior thread or import sketchbook history into production.
    args = ['codex','exec','--ephemeral','--skip-git-repo-check',
            '--disable','memories','-c','memories.use_memories=false',
            '-c','memories.generate_memories=false','--sandbox','workspace-write']
    if sketch:
        # Only the producer may start the workflow C researcher. Sketches stay private.
        args += ['--no-subagents','-c','web_search="disabled"']
    # A chat host must only see the pair, including when the sketchbook fails.
    sink=subprocess.DEVNULL if sketch else None
    subprocess.run(args+['-'], input=prompt, cwd=room, text=True, check=True, stdout=sink, stderr=sink)


def compose(room, brief, run=author, *, pair_only=False, managed=False):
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
    if managed:
        import runcheck
        token = runcheck.begin(room)
        brief += f"""
Managed original. Work in the project root. Use .venv/bin/python.
Run ID: {token}
After stage 2, before starting the production Session, call once:
import runcheck
runcheck.research("{token}", works, lessons)
Each argument is a dict mapping source URL or ID to actual intervals and a musical observation.
Use at least three works and two independent lessons. Never fabricate missing evidence.
Then create s=Session(bpm) and access box=s.box immediately. Use box.listen(id) for
source cards and inspect screens, including every assigned sample before export.
Run s.scope() on the final rack before s.export in the same Session.
Save the take, song.json and .soundbox with Versions().save. Call
runcheck.submit("{token}", version_id) from the project root.
Correct missing evidence only. If blocked, keep the draft and explain the blocker.
"""
    # Deterministic Stage 2: prepare references BEFORE the producer exists.
    prep_note = ''
    try:
        from refs import ReferenceBox, prepare as prepare_refs
        packet = prepare_refs(ReferenceBox(room), brief.strip().splitlines()[0])
        images = [str((Path(packet['report']).parent / name)) for ch in packet['chapters'] for name in ch['images']]
        prep_note = '\nPrepared research report: ' + packet['report'] + '\nImages: ' + json.dumps(images, ensure_ascii=False)
        if packet.get('notices'):
            prep_note += '\nNotes: ' + json.dumps(packet['notices'], ensure_ascii=False)
    except Exception as exc:
        prep_note = '\nReference preparation failed: ' + str(exc)
    run(room,brief+'\n\n'+PRODUCE+prep_note+'\nSketches: '+json.dumps(pair,ensure_ascii=False),sketch=False)

    if managed:
        # A successful agent exit alone does not identify a deliverable.
        receipt = room/'.takes'/'runs'/token/'submission.json'
        if not receipt.is_file() or receipt.is_symlink():
            raise ValueError(f'No submission for {token}. Check research, cards, Scope, export and version.')
        return runcheck.check(room, token, json.loads(receipt.read_text())['version'])


if __name__=='__main__':
    if sys.argv[1:]==['--pair-only']:
        print(json.dumps(compose(Path.cwd(),sys.stdin.read(),pair_only=True),ensure_ascii=False))
    elif len(sys.argv)==1:
        try:
            print(json.dumps(compose(Path.cwd(),sys.stdin.read(),managed=True)))
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
            raise SystemExit(f'Incomplete run. Drafts retained. {exc}')
    else:
        raise SystemExit('Use compose.py [--pair-only] < brief.txt')
