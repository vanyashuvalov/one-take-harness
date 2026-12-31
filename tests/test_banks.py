"""Downloads of the installer survive a dropped connection."""
import hashlib
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1]/'kit')]
import banks

WHOLE = b'0123456789'


class DownloadTests(unittest.TestCase):
    def get(self, *steps):
        """Each step is what one curl call adds to the file and its exit code."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file, steps = Path(temp.name)/'model.part', list(steps)

        def curl(command, **k):
            data, code = steps.pop(0)
            with self.file.open('ab') as f:
                f.write(data)
            return types.SimpleNamespace(returncode=code)
        with patch.object(banks.subprocess, 'run', side_effect=curl), patch.object(banks.time, 'sleep'), patch('builtins.print'):
            banks._get(self.file, 'https://example.org/x', hashlib.sha256(WHOLE).hexdigest())
        return self.file.read_bytes()

    def test_goes_on_where_it_stopped(self):
        self.assertEqual(self.get((WHOLE[:4], 18), (WHOLE[4:7], 56), (WHOLE[7:], 0)), WHOLE)

    def test_wrong_content_starts_over(self):
        self.assertEqual(self.get((b'<html>', 0), (WHOLE, 0)), WHOLE)

    def test_gives_up_with_advice(self):
        with self.assertRaisesRegex(SystemExit, 'internet connection'):
            self.get(*[(b'', 6)]*banks.TRIES)
        with self.assertRaisesRegex(SystemExit, 'checksum'):
            self.get(*[(b'bad', 0)]*banks.TRIES)


if __name__ == '__main__':
    unittest.main()
