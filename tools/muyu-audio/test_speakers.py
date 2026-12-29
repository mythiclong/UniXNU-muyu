"""Synthetic fixtures only. No device, audio files or vendor XML required."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import check_speakers as check


def pair(node, channel, state):
    for kind, value in (("switch", state), ("prof", "example")):
        ET.SubElement(node, "ctl", name=f"aw_dev_{channel}_{kind}", value=value)


class RouteTest(unittest.TestCase):
    def setUp(self):
        self.pal = ET.Element("resource_manager_info")
        devices = ET.SubElement(self.pal, "device_profile")
        decoy = ET.SubElement(devices, "out-device")
        ET.SubElement(decoy, "id").text = "PAL_DEVICE_OUT_HANDSET"
        ET.SubElement(decoy, "back_end_name").text = "TDM-LPAIF_VA-RX-PRIMARY"
        self.speaker = ET.SubElement(devices, "out-device")
        for key, value in (("id", "PAL_DEVICE_OUT_SPEAKER"), ("channels", "4"),
                           ("snd_device_name", "speaker"), ("max_channels", "4"),
                           ("back_end_name", "TDM-LPAIF_VA-RX-PRIMARY"),
                           ("bit_width", "32"), ("samplerate", "48000"),
                           ("speaker_protection_enabled", "1")):
            ET.SubElement(self.speaker, key).text = value
        override = ET.SubElement(self.speaker, "usecase")
        ET.SubElement(override, "channels").text = "2"
        self.mixer = ET.Element("mixer")
        self.all = ET.SubElement(self.mixer, "path", name="speaker")
        self.paths = {}
        for suffix, index in (("tr", 1), ("br", 2), ("tl", 0), ("bl", 3)):
            node = ET.SubElement(self.mixer, "path", name=f"speaker-{suffix}")
            self.paths[suffix] = node
            pair(self.mixer, index, "Disable")
            pair(self.all, index, "Enable")
            pair(node, index, "Enable")
        alt = ET.SubElement(self.mixer, "path", name="another-use-case")
        ET.SubElement(alt, "path", name="speaker")

    def run_check(self):
        return check.analyze(ET.tostring(self.pal), ET.tostring(self.mixer))

    def test_default_route(self):
        result = self.run_check()
        self.assertEqual(result["channel_by_path_suffix"], dict(tl=0, tr=1, bl=3, br=2))
        self.assertEqual(result["excluded_use_cases"], 1)
        self.assertFalse(result["playback_tested"])

    def test_bottom_labels_are_read_from_overlay(self):
        self.paths["bl"].set("name", "speaker-br")
        self.paths["br"].set("name", "speaker-bl")
        self.assertEqual(self.run_check()["channel_by_path_suffix"]["bl"], 2)

    def test_colliding_labels(self):
        self.mixer.remove(self.paths["br"])
        pair(ET.SubElement(self.mixer, "path", name="speaker-br"), 3, "Enable")
        self.assertRaisesRegex(ValueError, "distinct", self.run_check)

    def test_missing_or_extra_default(self):
        self.speaker.remove(self.speaker.find("channels"))
        self.assertRaisesRegex(ValueError, "channels", self.run_check)
        for _ in range(2):
            ET.SubElement(self.speaker, "channels").text = "4"
        self.assertRaisesRegex(ValueError, "channels", self.run_check)

    def test_declared_defaults(self):
        for key in ("back_end_name", "samplerate", "bit_width", "speaker_protection_enabled"):
            with self.subTest(key=key):
                field = self.speaker.find(key)
                saved, field.text = field.text, "0"
                self.assertRaisesRegex(ValueError, key, self.run_check)
                field.text = saved

    def test_ambiguous_speaker(self):
        self.pal.find("device_profile").append(self.speaker)
        self.assertRaisesRegex(ValueError, "PAL_DEVICE", self.run_check)

    def test_duplicate_or_inherited(self):
        pair(self.paths["br"], 2, "Enable")
        self.assertRaisesRegex(ValueError, "duplicate", self.run_check)
        ET.SubElement(self.all, "path", name="other")
        self.assertRaisesRegex(ValueError, "inherited", self.run_check)

    def test_missing_profile_and_wrong_switch(self):
        self.all.remove(self.all.findall("ctl")[1])
        self.assertRaisesRegex(ValueError, "profile", self.run_check)
        self.mixer.find("ctl").set("value", "Enable")
        self.assertRaisesRegex(ValueError, "switch", self.run_check)

    def test_mixed_profiles(self):
        self.paths["bl"].findall("ctl")[1].set("value", "different")
        self.assertRaisesRegex(ValueError, "differs", self.run_check)

    def test_changed_structure(self):
        for raw in (b"", b"<unexpected/>", b"<mixer>\0", b"x" * (check.LIMIT + 1),
                    b"<!DOCTYPE mixer><mixer/>", b"<mixer>\xff</mixer>"):
            self.assertRaises(ValueError, check.parse, raw, "mixer")

    def test_cli_with_spaces_and_local_only_errors(self):
        with tempfile.TemporaryDirectory(prefix="audio example ") as folder:
            pal = Path(folder) / "pal.xml"
            mixer = Path(folder) / "overlay.xml"
            pal.write_bytes(ET.tostring(self.pal))
            mixer.write_bytes(ET.tostring(self.mixer))
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.object(sys, "argv", ["checker", str(pal), str(mixer)]), \
                    contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                self.assertEqual(check.main(), 0)
                self.assertEqual(json.loads(stdout.getvalue()), self.run_check())
                mixer.unlink()
                self.assertEqual(check.main(), 1)
                self.assertNotIn(folder, stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
