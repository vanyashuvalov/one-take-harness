"""Only on the isolated producer's Python path. Include raw Python downloads in tool output."""
import atexit
import os
from pathlib import Path
import sys

_root = Path(__file__).resolve().parents[2]
_pending = {}
_extensions = {".wav", ".wave", ".flac", ".aif", ".aiff", ".ogg", ".mp3", ".opus", ".m4a", ".caf"}


def _written(event, args):
    # Record paths only. Reading after the command finishes avoids probing incomplete streams.
    if event not in ("open", "os.rename"):
        return
    try:
        if event == "open" and not args[2] & (os.O_WRONLY | os.O_RDWR):
            return
        name = args[0 if event == "open" else 1]
        if isinstance(name, str) and os.path.splitext(name)[1].lower() in _extensions:
            path = Path(os.path.abspath(name)).resolve()
            if path.is_relative_to(_root) and path.relative_to(_root).parts[0] not in {
                ".git", "home", "deps", "kit", ".takes", ".soundbox", ".study"
            }:
                _pending[path] = None
    except (OSError, RuntimeError, ValueError, TypeError, IndexError):
        # Observers must not interrupt the producer's own file operations.
        return


def _finish():
    if _pending:
        from incoming import announce
        for path in list(_pending):
            if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(_root):
                announce(path, path.relative_to(_root))


if Path.home().resolve() == _root/"home" and (_root/"AGENTS.md").is_file():
    # SciPy imports this executor at first use. It cannot register shutdown handlers during atexit.
    import concurrent.futures.thread
    sys.addaudithook(_written)
    atexit.register(_finish)
