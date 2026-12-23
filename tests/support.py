"""Offline fixtures. Every sound here is generated, so no test needs a bank or a network."""
from pathlib import Path
import os
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'kit'))

import numpy as np
from music import SR


def hit(hz, frames=8000):
    t = np.arange(frames)/SR
    x = (.5*np.sin(2*np.pi*hz*t)*np.exp(-t*18)).astype('float32')
    return np.column_stack([x, x])


def tone(hz, seconds, sr):
    return (.3*np.sin(2*np.pi*hz*np.arange(round(seconds*sr))/sr)).astype('float32')


class ProjectCase(unittest.TestCase):
    """Run in a temporary project so .soundbox and .takes never touch the checkout."""
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        self.root = Path(folder.name).resolve()
        os.chdir(self.root)
