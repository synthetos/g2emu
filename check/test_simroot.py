# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import simroot


class SimulatorRoot(unittest.TestCase):
    def root(self, path):
        for folder in ('corpus', 'recordings'):
            (path / folder).mkdir(parents=True)
        (path / 'Makefile').write_text('all:\n\ttrue\n')
        return path

    def test_explicit_root_must_be_complete(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'corpus').mkdir()
            with patch.dict(os.environ, {'G2EMU_SIM_ROOT': str(root)}):
                with self.assertRaisesRegex(SystemExit, 'recordings, Makefile'):
                    simroot.sim_root()
                (root / 'recordings').mkdir()
                (root / 'Makefile').write_text('all:\n\ttrue\n')
                self.assertEqual(simroot.sim_root(), root.resolve())
            with patch.dict(os.environ, {'G2EMU_SIM_ROOT': ''}):
                with self.assertRaisesRegex(SystemExit, 'empty'):
                    simroot.sim_root()

    def test_ambiguous_ancestors_require_explicit_selection(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            outer = self.root(Path(directory) / 'outer')
            inner = self.root(outer / 'inner')
            with patch.object(simroot, '__file__', str(inner / 'tools/check/simroot.py')):
                with self.assertRaisesRegex(SystemExit, 'ambiguous.*G2EMU_SIM_ROOT'):
                    simroot.sim_root()
                with patch.dict(os.environ, {'G2EMU_SIM_ROOT': str(outer)}):
                    self.assertEqual(simroot.sim_root(), outer)

    def test_symlinked_checkout_and_unrelated_working_directory(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            parent = Path(directory)
            root = self.root(parent / 'firmware')
            link = parent / 'alias'
            link.symlink_to(root, target_is_directory=True)
            # Discovery is based on the module location, never the caller's working directory.
            with patch.object(simroot, '__file__', str(link / 'tools/check/simroot.py')):
                self.assertEqual(simroot.sim_root(), root)
            with patch.object(simroot, '__file__', str(parent / 'standalone/check/simroot.py')):
                with self.assertRaisesRegex(SystemExit, 'set G2EMU_SIM_ROOT'):
                    simroot.sim_root()

    def test_incomplete_discovered_root_is_an_error(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            root = self.root(Path(directory) / 'firmware')
            (root / 'Makefile').unlink()
            with patch.object(simroot, '__file__', str(root / 'tools/check/simroot.py')):
                with self.assertRaisesRegex(SystemExit, 'missing Makefile'):
                    simroot.sim_root()
