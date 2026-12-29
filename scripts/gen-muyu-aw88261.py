#!/usr/bin/env python3
"""Validate the owner-supplied muyu ACF and extract only its four Music tables."""
import argparse
import hashlib
from pathlib import Path
import struct
import tempfile

SOURCE = Path.home() / 'projects/xiaomi-pad-7-pro-linux/kernel/firmware/qcom/sm8635/xiaomi/muyu/aw88261_acf.bin'
OUTPUT = Path(__file__).resolve().parents[1] / '.cache/firmware/aw88261/MuyuAw88261Music.h'
SHA256 = '3a30a3037bdc0ee0121bd8b1dc2af7fa3233f0df797a871c72e5b16b7ea63aa1'
# Exact writable register set for this revision. No reset, OTP or calibration writes.
REGISTERS = (*range(3, 0x17), *range(0x30, 0x39), *range(0x3a, 0x41),
             *range(0x51, 0x5d), *range(0x60, 0x69))


def crc8(data):
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0x8c if crc & 1 else 0)
    return crc


def parse(data):
    if (len(data) != 5328 or struct.unpack_from('<I', data)[0] != 0x0a15f908 or
            struct.unpack_from('<4I', data, 52) != (1024, 16, 80, 1)):
        raise ValueError('bad ACF v1 header or size')
    music = {}
    seen = set()
    cursor = 80 + 1024
    for i in range(16):
        kind, name, ch, bus, addr, profile, typ, size, off, crc = struct.unpack_from(
            '<I16s4H4I', data, 80 + 64 * i)
        key = (ch, profile, typ)
        if (kind != 2 or name.rstrip(b'\0') != b'aw88261' or bus != 65535 or addr != 65535 or
                ch >= 4 or (profile, typ) not in {(0, 4), (6, 4), (10, 4), (0, 10)} or key in seen or
                off != cursor or size != (180 if typ == 10 else 292) or off + size > len(data)):
            raise ValueError(f'bad directory entry {i}')
        seen.add(key)
        cursor += size
        section = data[off:cursor]
        if crc8(section) != crc:
            raise ValueError(f'CRC8 mismatch in section {i}')
        if sum(section[4:]) != struct.unpack_from('<I', section)[0]:
            raise ValueError(f'checksum mismatch in section {i}')
        if typ == 10:  # monitor data, never interpreted as register writes
            continue
        if (struct.unpack_from('<4I', section, 4) != (0x1000000, 0, 1, size - 60) or
                struct.unpack_from('<8sII', section, 24) != (b'AW88261\0', 2, 2) or
                struct.unpack_from('<I', section, 60)[0] != len(REGISTERS)):
            raise ValueError(f'bad register header {i}')
        pairs = list(struct.iter_unpack('<HH', section[64:]))
        if tuple(r for r, _ in pairs) != REGISTERS:
            raise ValueError(f'bad register list {i}')
        if profile == 0:
            music[ch] = pairs
    if cursor != len(data) or len(music) != 4:
        raise ValueError('incomplete ACF')
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError('owner ACF SHA-256 mismatch')
    return [music[ch] for ch in range(4)]


def render(tables):
    lines = ['// Generated locally from owner firmware. Do not distribute.',
             'static constexpr RegisterValue music[4][57] = {']
    for table in tables:
        lines.append('    {')
        lines.extend(f'        {{0x{reg:02x}, 0x{value:04x}}},' for reg, value in table)
        lines.append('    },')
    return '\n'.join(lines + ['};', ''])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=SOURCE)
    parser.add_argument('--check', action='store_true', help='verify the existing generated header')
    args = parser.parse_args()
    try:
        header = render(parse(args.input.read_bytes())).encode()
        if args.check:
            if OUTPUT.read_bytes() != header:
                raise ValueError('generated header differs')
        elif not OUTPUT.exists() or OUTPUT.read_bytes() != header:
            OUTPUT.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=OUTPUT.parent, delete=False) as tmp:
                tmp.write(header)
            Path(tmp.name).replace(OUTPUT)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f'AW88261 SHA-256 OK, 16/16 CRC8 and checksums OK, Music 4x57: {OUTPUT}')


if __name__ == '__main__':
    main()
