"""Exercise the muyu panel selector in isolation using synthetic bytes."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class TouchFirmwareTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name)
        self.script = root / 'scripts/gen-touch-firmware.py'
        self.script.parent.mkdir()
        shutil.copyfile(Path(__file__).with_name(self.script.name), self.script)
        self.out = root / 'build/native-touch/NvtFirmware.c'
        cache = root / '.cache/firmware/novatek'
        cache.mkdir(parents=True)
        self.tm = cache / 'novatek_nt36532_o81_fw_tm.bin'
        self.csot = cache / 'novatek_nt36532_o81_fw_csot.bin'

    def generate(self, panel=None, path=None, *, fails=False):
        env = os.environ.copy()
        env.pop('MUYU_TOUCH_PANEL', None)
        if panel is not None:
            env['MUYU_TOUCH_PANEL'] = panel
        cmd = [sys.executable, self.script]
        if path is not None:
            cmd.append(path)
        result = subprocess.run(cmd, env=env, capture_output=True, text=True)
        if fails:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('MUYU_TOUCH_PANEL', result.stderr)
            self.assertFalse(self.out.exists())
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
            return self.out.read_text()

    def test_legacy_empty_slot_and_explicit_path(self):
        self.assertIn('native_touch_firmware_size = 0;', self.generate())
        self.csot.write_bytes(b'abc')
        self.assertIn('native_touch_firmware[3] = {97,98,99};', self.generate(path=self.csot))

    def test_selector_with_both_variants_present(self):
        self.tm.write_bytes(b'T' * 245760)
        self.csot.write_bytes(b'C' * 245760)
        default = self.generate()
        self.assertIn('native_touch_firmware[245760] = {84,84,', default)
        self.assertEqual(self.generate('tm'), default)
        self.assertIn('native_touch_firmware[245760] = {67,67,', self.generate('csot'))

    def test_explicit_selection_never_falls_back(self):
        self.tm.write_bytes(b'T' * 245760)
        self.generate('csot', fails=True)
        self.csot.write_bytes(b'')
        self.generate('csot', fails=True)
        self.csot.write_bytes(b'truncated')
        self.generate('csot', fails=True)
        self.generate('csot', self.tm, fails=True)
        for invalid in ('', 'unknown', '../tm'):
            self.generate(invalid, fails=True)


if __name__ == '__main__':
    unittest.main()
