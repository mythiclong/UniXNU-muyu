"""Exercise the standalone capacity check with synthetic byte lengths only."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

BLOCK = 4096
GIB = 1 << 30
REFERENCE = 80 * GIB + 249 * BLOCK
BOOT_END = 20 * GIB + GIB // 2
RESERVE = GIB
SOURCE = Path(__file__).resolve().parents[1] / 'check-layout.cpp'


class LayoutTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.exe = Path(work.name) / ('layout.exe' if os.name == 'nt' else 'layout')
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++17', '-Wall', '-Wextra',
                        '-Werror', SOURCE, '-o', cls.exe], check=True)

    def run_check(self, expected, *args):
        result = subprocess.run([self.exe, *map(str, args)], capture_output=True, text=True)
        self.assertEqual(result.returncode, expected, (args, result.stdout, result.stderr))
        return result.stdout + result.stderr

    def test_reference(self):
        self.assertIn('size: match', self.run_check(0, REFERENCE, 56))
        self.assertIn('mismatch', self.run_check(1, REFERENCE, 48))
        self.assertIn('mismatch', self.run_check(1, REFERENCE - BLOCK, 56))
        self.assertIn('mismatch', self.run_check(1, REFERENCE + BLOCK, 56))

    def test_candidates(self):
        for length in (72 * GIB, 72 * GIB - (1 << 20), 80 * GIB):
            with self.subTest(length=length):
                self.assertIn('mismatch', self.run_check(1, length, 48))
                self.run_check(0, length, 48, '--geometry-only')
                self.run_check(1, length, 64, '--geometry-only')
        for size in (50, 51, 56):
            self.run_check(0 if size == 50 else 1, 72 * GIB, size, '--geometry-only')
        self.run_check(0, 80 * GIB, 56, '--geometry-only')

    def test_strict_gap(self):
        # One metadata block plus one bitmap block per 128 MiB.
        for size in (1, 48, 56):
            extra = (1 + 8 * size) * BLOCK
            contact = BOOT_END + RESERVE + size * GIB + extra
            for length in (contact - extra, contact - BLOCK, contact):
                self.assertIn('metadata', self.run_check(1, length, size, '--geometry-only'))
            report = self.run_check(0, contact + BLOCK, size, '--geometry-only')
            self.assertIn(f'Metadata {extra} bytes', report)
            self.assertIn('gap 4096 bytes', report)

    def test_bounds(self):
        for length in (BLOCK, BOOT_END, BOOT_END + RESERVE):
            self.run_check(1, length, 1, '--geometry-only')
        self.run_check(1, (1 << 64) - BLOCK, (1 << 64) - 1, '--geometry-only')
        self.run_check(0, (1 << 64) - BLOCK, 1, '--geometry-only')

    def test_bad_arguments(self):
        self.run_check(2)
        self.run_check(2, REFERENCE)
        self.run_check(2, REFERENCE, 56, '--unknown')
        self.run_check(2, REFERENCE - 1, 56)
        for value in ('0', '-1', '+1', ' 1', '56.0', '56GiB', 1 << 64):
            self.run_check(2, REFERENCE, value)
            self.run_check(2, value, 48, '--geometry-only')


if __name__ == '__main__':
    unittest.main()
