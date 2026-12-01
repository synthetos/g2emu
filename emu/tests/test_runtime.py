# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from transport import encode
from capture import build_info, digest, execute, replay
from run import program


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.elf = self.root / 'test.elf'
        h = bytearray(52); h[:7] = b'\x7fELF\x01\x01\x01'; struct.pack_into('<HH', h, 16, 2, 40)
        self.elf.write_bytes(h)
        self.info = dict(version=1, machine='mps2-an500', cpu='cortex-m7', abi='hard-float',
                         variant='strict', profile='test', compiler='test gcc', newlib='test libc',
                         source='test source', compile_flags=[], link_flags=[], elf_sha256=digest(self.elf))
        self.manifest = self.root / 'build.json'
        self.manifest.write_text(json.dumps(self.info))

    def test_m3_machine_pair_is_supported(self):
        info = dict(self.info, machine='mps2-an385', cpu='cortex-m3', abi='soft-float')
        self.manifest.write_text(json.dumps(info))
        self.assertEqual(build_info(self.elf, self.manifest), info)
        info['cpu'] = 'cortex-m7'
        self.manifest.write_text(json.dumps(info))
        with self.assertRaises(ValueError): build_info(self.elf, self.manifest)

    def test_arguments_preserve_bytes(self):
        args = ['program', 'a b', '', '"quotes"', 'λ\n']
        blob = encode(args)
        self.assertEqual(blob[:8], b'G2A1' + struct.pack('<I', len(args)))
        cursor = 8
        for arg in args:
            n, = struct.unpack_from('<I', blob, cursor); cursor += 4
            self.assertEqual(blob[cursor:cursor+n], arg.encode()); cursor += n
        self.assertEqual(cursor, len(blob))
        self.assertTrue(encode(['x' * 8191]))
        for bad in ([], ['x'] * 65, ['x' * 8192], ['NUL\0']):
            with self.assertRaises(ValueError): encode(bad)

    def test_manifest_and_elf_validation(self):
        self.assertEqual(build_info(self.elf, self.manifest), self.info)
        for key, value in [('version', True), ('cpu', 'cortex-m3'), ('machine', 'unknown'),
                           ('variant', 'fast'), ('profile', ''), ('compile_flags', 'flags'),
                           ('elf_sha256', 'bad')]:
            with self.subTest(key=key):
                bad = dict(self.info, **{key: value}); self.manifest.write_text(json.dumps(bad))
                with self.assertRaises(ValueError): build_info(self.elf, self.manifest)
        self.manifest.write_text(json.dumps(self.info))
        self.elf.write_bytes(b'not an elf'); self.info['elf_sha256'] = digest(self.elf)
        self.manifest.write_text(json.dumps(self.info))
        with self.assertRaises(ValueError): build_info(self.elf, self.manifest)

    def fake_qemu(self, command, **kw):
        if '--version' in command: return subprocess.CompletedProcess(command, 0, 'test QEMU\n')
        self.assertNotIn('shell', kw)
        self.assertTrue((Path(kw['cwd']) / 'emu-argv.bin').is_file())
        return subprocess.CompletedProcess(command, 0)

    def test_capture_replay_and_exclusive_output(self):
        source = self.root / 'input with spaces'; source.write_text('original')
        out = self.root / 'capture'
        with patch('capture.shutil.which', return_value='/qemu'), patch('capture.subprocess.run', side_effect=self.fake_qemu):
            got = execute(self.elf, self.manifest, out, ['program', 'space x'], {'input': source})
            self.assertEqual(got['exit_code'], 0)
            (out / 'work/input').write_text('guest changed')
            again = replay(out, self.root / 'again')
            self.assertEqual(again['exit_code'], 0)
            self.assertEqual((self.root / 'again/work/input').read_text(), 'original')
            with self.assertRaises(FileExistsError): execute(self.elf, self.manifest, out, ['p'])
            (out / 'inputs/input').write_text('tamper')
            with self.assertRaises(ValueError): replay(out, self.root / 'bad')

    def test_timeout_and_failure_are_preserved(self):
        for error, expected in [(subprocess.TimeoutExpired('qemu', 1), 124), (OSError('launch failed'), 126)]:
            out = self.root / str(expected)
            with patch('capture.shutil.which', return_value='/qemu'), patch('capture.subprocess.run', side_effect=[
                subprocess.CompletedProcess('qemu', 0, 'version'), error]):
                result = execute(self.elf, self.manifest, out, ['p'])
            self.assertEqual(result['exit_code'], expected)
            self.assertEqual(json.loads((out/'manifest.json').read_text())['exit_code'], expected)
            self.assertIn('stderr.txt', result['output_sha256'])
        with patch('capture.shutil.which', return_value='/qemu'), patch('capture.subprocess.run', side_effect=[
            subprocess.CompletedProcess('qemu', 0, 'version'), subprocess.CompletedProcess('qemu', 7)]):
            self.assertEqual(execute(self.elf, self.manifest, self.root/'exit', ['p'])['exit_code'], 7)

    def test_invalid_inputs_rejected_before_execution(self):
        for timeout in [0, -1, float('nan'), float('inf')]:
            with self.assertRaises(ValueError): execute(self.elf, self.manifest, self.root/'invalid', ['p'], timeout=timeout)
        with patch('capture.shutil.which', return_value='/qemu'):
            for name in ['../escape', 'image.elf', 'emu-argv.bin']:
                with self.assertRaises(ValueError): execute(self.elf, self.manifest, self.root/'bad', ['p'], {name:self.elf})
        self.assertFalse((self.root/'bad').exists())

    def test_success_without_recordings_fails(self):
        source = self.root/'program.gcode'; source.write_text('G0 X0')
        with patch('capture.shutil.which', return_value='/qemu'), patch('capture.subprocess.run', side_effect=self.fake_qemu):
            result = program(self.elf, self.manifest, source, None, self.root/'missing', 1, 10, 'qemu')
        self.assertEqual(result['status'], 'missing-output')
        self.assertNotEqual(result['exit_code'], 0)


if __name__ == '__main__': unittest.main()
