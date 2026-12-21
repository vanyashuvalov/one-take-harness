"""Local file history for one song. Save closed files between edits, never live objects."""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile


def _file(path):
    name = Path(path)
    if (not name.parts or name.is_absolute() or '..' in name.parts
            or any(p in {'.git', '.venv', '.takes', '__pycache__'} or p.startswith('.env')
                   for p in name.parts)):
        raise ValueError(f'Expected a project-relative source: {name}')
    return name


def _hash(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def _digest(value):
    if not isinstance(value,str) or not re.fullmatch('[a-f0-9]{64}',value):
        raise ValueError('Invalid content hash')
    return value


class Versions:
    """One private store for originals and revisions, including edits from other folders."""
    def __init__(self, root='.'):
        self.root=Path(root).resolve(strict=True)
        # The intake watcher ignores .takes. History must never look like new sounds.
        self.store=self.root/'.takes'/'versions'
        for path in (self.store.parent,self.store,self.store/'objects',self.store/'history'):
            if path.is_symlink():
                raise ValueError('Project history needs local storage')
            path.mkdir(exist_ok=True,mode=0o700)

    @contextmanager
    def _snapshot(self,path):
        if path.name!='index.sqlite' or path.parent.name!='.soundbox':
            yield path
            return
        # The Sound Box index can have pending pages outside the main database.
        from contextlib import closing
        with tempfile.TemporaryDirectory(dir=self.store) as tmp:
            backup=Path(tmp)/'index.sqlite'
            with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db, \
                    closing(sqlite3.connect(backup)) as copy:
                db.backup(copy)
            yield backup

    def _put(self,path):
        with self._snapshot(path) as src:
            before=src.stat()
            with tempfile.NamedTemporaryFile(dir=self.store) as tmp:
                with src.open('rb') as f:
                    shutil.copyfileobj(f,tmp)
                tmp.flush()
                after=src.stat()
                if (before.st_ino,before.st_mtime_ns,before.st_size)!=(after.st_ino,after.st_mtime_ns,tmp.tell()):
                    raise RuntimeError(f'File changed during save: {path}')
                digest=_hash(Path(tmp.name))
                target=self.store/'objects'/digest
                try:
                    os.link(tmp.name,target)
                except FileExistsError:
                    if target.is_symlink() or _hash(target)!=digest:
                        raise ValueError('Damaged history object')
                return digest

    def save(self,label,*,take,files,parent=None,source='.'):
        """Capture the delivered bytes and explicitly selected editable inputs."""
        if not isinstance(label,str) or not label.strip() or isinstance(files,(str,Path)):
            raise ValueError('Provide a label and a list of source files or folders')
        if parent is not None:
            parent=self.info(parent)['id']
        base=(self.root/source).resolve(strict=True)
        take=_file(take)
        if not (base/take).is_file() or (base/take).stat().st_size==0:
            raise ValueError('Missing or empty take')
        paths=set()
        for item in [take,*files]:
            p=base/_file(item)
            if p.resolve()!=p or p.is_symlink():
                raise ValueError('Save local copies of linked sources')
            for path in p.rglob('*') if p.is_dir() else [p]:
                rel=_file(path.relative_to(base))
                if path.is_symlink():
                    raise ValueError(f'Linked source: {rel}')
                if path.is_dir():
                    continue
                if not path.is_file():
                    raise ValueError(f'Missing source: {rel}')
                if rel.parts[0]=='.soundbox' and path.name.startswith('index.sqlite-'):
                    continue
                paths.add(rel.as_posix())
        if len(paths)<2:
            raise ValueError('Include editable sources alongside the take')
        record=dict(label=label.strip(),parent=parent,take=take.as_posix(),
                    saved=datetime.now(timezone.utc).isoformat(),
                    files={name:self._put(base/name) for name in sorted(paths)})
        raw=json.dumps(record,sort_keys=True).encode()
        key=hashlib.sha256(raw).hexdigest()[:16]
        # Publish only after every input is present. A failed save cannot replace a version.
        with tempfile.NamedTemporaryFile(dir=self.store) as tmp:
            tmp.write(raw)
            tmp.flush()
            os.link(tmp.name,self.store/'history'/key)
        return key

    def info(self,key):
        if not isinstance(key,str) or not re.fullmatch('[a-f0-9]{16}',key):
            raise ValueError('Invalid version')
        path=self.store/'history'/key
        if path.is_symlink():
            raise ValueError('Linked manifest')
        raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()[:16]!=key:
            raise ValueError('Damaged manifest')
        return dict(id=key,**json.loads(raw))

    def log(self):
        rows=[self.info(p.name) for p in (self.store/'history').iterdir()]
        return sorted(({k:v for k,v in row.items() if k!='files'} for row in rows),
                      key=lambda r:r['saved'])

    def diff(self,old,new):
        a,b=(self.info(key)['files'] for key in (old,new))
        return dict(added=sorted(b.keys()-a.keys()),removed=sorted(a.keys()-b.keys()),
                    changed=sorted(k for k in a.keys() & b.keys() if a[k]!=b[k]))

    def restore(self,key,folder):
        """Never overwrite an existing folder. Edits to returned files cannot mutate history."""
        row=self.info(key)
        dest=self.root/_file(folder)
        if dest.resolve()!=dest:
            raise ValueError('Expected a new local folder')
        dest.mkdir(mode=0o700)
        try:
            for name,digest in row['files'].items():
                path=dest/_file(name)
                path.parent.mkdir(parents=True,exist_ok=True)
                src=self.store/'objects'/_digest(digest)
                if src.is_symlink():
                    raise ValueError('Linked object')
                with src.open('rb') as f,path.open('xb') as out:
                    shutil.copyfileobj(f,out)
                if _hash(path)!=digest:
                    raise ValueError(f'Damaged source: {name}')
        except BaseException:
            shutil.rmtree(dest)
            raise
        return dest/row['take']
