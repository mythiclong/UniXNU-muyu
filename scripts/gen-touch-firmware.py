#!/usr/bin/env python3
"""Emit build/native-touch/NvtFirmware.c from the touch firmware kept outside Git (.cache/firmware/novatek).

Keep the generated source under build/ and out of Git. Build scripts that invoke this generator
without a path can set MUYU_TOUCH_PANEL=csot or tm to require a matching o81 file. With neither
option the original Tianma default and empty firmware slot remain available.
"""
import hashlib
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / '.cache/firmware/novatek'
SLOT_BYTES = 245760
OUT = ROOT / 'build/native-touch'


def main():
    panel = os.environ.get('MUYU_TOUCH_PANEL')
    if panel is not None:
        if panel not in ('tm', 'csot'):
            raise SystemExit('MUYU_TOUCH_PANEL must be tm or csot')
        if len(sys.argv) > 1:
            raise SystemExit('Specify a path or MUYU_TOUCH_PANEL, not both')
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else CACHE / f'novatek_nt36532_o81_fw_{panel or "tm"}.bin'
    data = path.read_bytes() if path.is_file() else b''
    if panel is not None and len(data) != SLOT_BYTES:
        raise SystemExit(f'MUYU_TOUCH_PANEL={panel} requires {path.name} ({SLOT_BYTES} bytes)')
    OUT.mkdir(parents=True, exist_ok=True)
    placement = '__attribute__((section("__DATA,__firmware"))) ' if os.environ.get('UNIXNU_XNU_TARGET') == 'macosx' else ''
    lines = ['/* Generated; contains vendor firmware, do not commit. */', '#include <stdint.h>']
    if data:
        lines.append(f'const uint32_t native_touch_firmware_size = {len(data)};')
        body = ','.join(str(b) for b in data)
        lines.append(f'{placement}const uint8_t native_touch_firmware[{len(data)}] = {{{body}}};')
    else:
        sentinel = b'UKEFW_TCH_SLOT0\x00'
        lines.append('const uint32_t native_touch_firmware_size = 0;')
        head = ','.join(str(b) for b in sentinel)
        lines.append(f'{placement}const uint8_t native_touch_firmware[{SLOT_BYTES}] = {{{head}}};')
    (OUT / 'NvtFirmware.c').write_text('\n'.join(lines) + '\n')
    print(f'touch firmware object: {len(data)} bytes sha256 {hashlib.sha256(data).hexdigest()[:16] if data else "-"}')


if __name__ == '__main__':
    main()
