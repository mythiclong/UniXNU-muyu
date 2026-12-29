#!/usr/bin/env python3
"""Compare the default muyu speaker route with the static ODM mixer overlay."""

import argparse
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

LIMIT = 2 << 20
CORNERS = ("tl", "tr", "bl", "br")
CHANNELS = set(range(4))


def parse(data, expected):
    # Only the two small local UTF-8 configuration files are inputs.
    if len(data) > LIMIT or b"\0" in data or b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ValueError("unsupported XML")
    try:
        root = ET.fromstring(data.decode("utf-8-sig"))
    except (UnicodeError, ET.ParseError) as exc:
        raise ValueError("invalid UTF-8 XML") from exc
    if root.tag != expected:
        raise ValueError("unexpected XML root")
    return root


def one(nodes, name):
    if len(nodes) != 1:
        raise ValueError(f"expected one {name}")
    return nodes[0]


def routes(root):
    # Handset and ultrasound can use the very same back end.
    choices = root.findall("./device_profile/out-device")
    speakers = [d for d in choices if any((i.text or "").strip() == "PAL_DEVICE_OUT_SPEAKER"
                                         for i in d.findall("id"))]
    device = one(speakers, "PAL_DEVICE_OUT_SPEAKER")
    defaults = {
        "id": "PAL_DEVICE_OUT_SPEAKER", "snd_device_name": "speaker",
        "back_end_name": "TDM-LPAIF_VA-RX-PRIMARY", "channels": "4", "max_channels": "4",
        "samplerate": "48000", "bit_width": "32", "speaker_protection_enabled": "1",
    }
    for name, expected in defaults.items():
        # Deliberately ignore nested usecase and custom-config overrides.
        field = one(device.findall(name), name)
        if len(field) or (field.text or "").strip() != expected:
            raise ValueError(f"unexpected default {name}")
    return defaults, len(device.findall("usecase"))


def controls(node, group, state):
    found = {}
    for ctl in node.findall("ctl"):
        name = ctl.get("name", "")
        if not name.startswith("aw_dev_"):
            continue
        match = re.fullmatch(r"aw_dev_([0-3])_(switch|prof)", name)
        if not match:
            raise ValueError(f"review unexpected amplifier control in {group}")
        index, field = int(match[1]), match[2]
        fields = found.setdefault(index, {})
        value = ctl.get("value", "").strip()
        if field in fields or not value:
            raise ValueError(f"missing value or duplicate control in {group}")
        fields[field] = value
    for item in found.values():
        if item.get("switch") != state or not item.get("prof"):
            raise ValueError(f"unexpected switch state or missing profile in {group}")
    return found


def analyze(resource, overlay):
    defaults, overrides = routes(parse(resource, "resource_manager_info"))
    mixer = parse(overlay, "mixer")

    def path(name):
        # A path *reference* inside a different route is not a definition.
        route = one([p for p in mixer.findall("path") if p.get("name") == name], name)
        if route.findall("path"):
            raise ValueError(f"review inherited controls in {name}")
        return controls(route, name, "Enable")

    idle = controls(mixer, "defaults", "Disable")
    all_on = path("speaker")
    if set(idle) != CHANNELS or set(all_on) != CHANNELS:
        raise ValueError("expected four default and four speaker control pairs")
    corners = {}
    for suffix in CORNERS:
        route = path("speaker-" + suffix)
        channel = one(list(route), "channel for speaker-" + suffix)
        if route[channel]["prof"] != all_on[channel]["prof"]:
            raise ValueError(f"corner profile differs from speaker for {suffix}")
        corners[suffix] = channel
    if set(corners.values()) != CHANNELS:
        raise ValueError("corner routes do not cover four distinct channels")
    return {
        "scope": "default ODM speaker route and static control names only",
        "backend": defaults["back_end_name"], "channels": int(defaults["channels"]),
        "sample_rate_hz": int(defaults["samplerate"]), "bit_width": int(defaults["bit_width"]),
        "speaker_protection_declared": True, "excluded_use_cases": overrides,
        "channel_by_path_suffix": corners, "playback_tested": False,
    }


def read(path):
    if not path.is_file():
        raise OSError
    with path.open("rb") as f:
        return f.read(LIMIT + 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("resource_manager", type=Path)
    parser.add_argument("static_overlay", type=Path)
    args = parser.parse_args()
    try:
        result = analyze(read(args.resource_manager), read(args.static_overlay))
    except OSError:
        print("Cannot read both local configuration files", file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"Speaker route needs review: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
