import importlib.util
from pathlib import Path
import struct
import subprocess
import sys
import unittest

script = Path(__file__).resolve().parents[2] / 'scripts/gen-muyu-aw88261.py'
spec = importlib.util.spec_from_file_location('acf', script)
acf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(acf)


class TestAcf(unittest.TestCase):
    data = acf.SOURCE.read_bytes()

    def test_real(self):
        tables = acf.parse(self.data)
        self.assertEqual([len(t) for t in tables], [57] * 4)
        self.assertEqual(len({tuple(t) for t in tables}), 4)
        for i, t in enumerate(tables):
            dde = 80 + (4 * i + 2) * 64
            off = struct.unpack_from('<I', self.data, dde + 36)[0]
            self.assertEqual(b''.join(struct.pack('<HH', *p) for p in t), self.data[off+64:off+292])
        self.assertEqual(acf.render(tables), acf.OUTPUT.read_text())
        self.assertEqual(acf.crc8(b'123456789'), 0xa1)

    def test_missing(self):
        before = acf.OUTPUT.read_bytes()
        result = subprocess.run([sys.executable, script, '--input', script / 'missing'], capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(before, acf.OUTPUT.read_bytes())

    def test_truncated(self):
        for n in range(len(self.data)):
            with self.assertRaises(ValueError):
                acf.parse(self.data[:n])
        with self.assertRaises(ValueError):
            acf.parse(self.data + b'x')

    def test_invalid_fields(self):
        for offset in (0, 52, 56, 60, 64, 80, 84, 100, 102, 104, 106, 108, 112, 116):
            buf = bytearray(self.data)
            buf[offset] ^= 0x40
            with self.assertRaisesRegex(ValueError, 'header|directory'):
                acf.parse(buf)
        # Alias channel 1's first profile to channel 0, retaining valid section checksums.
        buf = bytearray(self.data)
        buf[100 + 4 * 64] = 0
        with self.assertRaisesRegex(ValueError, 'directory'):
            acf.parse(buf)

    def test_integrity_all_sections(self):
        for i in range(16):
            dde = 80 + 64 * i
            size, off = struct.unpack_from('<II', self.data, dde + 32)
            buf = bytearray(self.data)
            buf[off + size - 1] ^= 1
            with self.assertRaisesRegex(ValueError, 'CRC8'):
                acf.parse(buf)
            buf[dde + 40] = acf.crc8(buf[off:off+size])
            with self.assertRaisesRegex(ValueError, 'checksum'):
                acf.parse(buf)

    def test_forged_section(self):
        for field, reason in [(4, 'header'), (16, 'header'), (24, 'header'), (32, 'header'),
                              (60, 'header'), (64, 'register list'), (65, 'register list'), (66, 'SHA-256')]:
            buf = bytearray(self.data)
            off = 1576
            buf[off + field] ^= 1
            struct.pack_into('<I', buf, off, sum(buf[off + 4:off + 292]))
            buf[80 + 2 * 64 + 40] = acf.crc8(buf[off:off + 292])
            with self.assertRaisesRegex(ValueError, reason):
                acf.parse(buf)


if __name__ == '__main__':
    unittest.main(verbosity=2)
