#!/usr/bin/env python3
"""Build muyu's gzip-compressed, UFS-only Slot B image without a ramdisk or inline ESP."""
import argparse
import gzip
import hashlib
import os
import struct
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

DEVICE = Path(__file__).resolve().parents[2]
ROOT = Path(os.environ.get('MUYU_ROOT', DEVICE.parent)).resolve()
sys.path.insert(0, str(ROOT / 'UniXNU/scripts'))
from unixnu.bootimg import compile_shim, patch_dtb

UEFI = ROOT / 'uefi-uke'
FD_BASE = 0xA7100000
PAGE = 4096
OS_VERSION = 0x1C0001A2


def unsigned_v4(image, kernel):
    """Omit only the bundled mkbootimg's empty GKI signature placeholder."""
    padded_size = PAGE + len(kernel) + (-len(kernel) % PAGE)
    signature_size, = struct.unpack_from('<I', image, 1580)
    if signature_size not in (0, PAGE) or image[padded_size:] != bytes(signature_size):
        raise ValueError('unexpected v4 signature or trailing data')
    header = bytearray(image[:PAGE])
    struct.pack_into('<I', header, 1580, 0)
    expected = struct.pack('<8s4I16xI', b'ANDROID!', len(kernel), 0, OS_VERSION, 1584, 4)
    if header != expected.ljust(PAGE, b'\0'):
        raise ValueError('unexpected Android v4 header')
    if image[PAGE:padded_size] != kernel.ljust(padded_size - PAGE, b'\0'):
        raise ValueError('raw kernel or page padding mismatch')
    return bytes(header) + image[PAGE:padded_size]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'boot-slotb-uefi.img')
    output = parser.parse_args().output.resolve()
    fd = (UEFI / 'Build/ukePkg/DEBUG_CLANGPDB/FV/SILICIUM_UEFI.fd').read_bytes()
    if len(fd) != 3 << 20:
        raise ValueError(f'expected a 3 MiB FD, got {len(fd)} bytes')
    board = tomllib.loads((DEVICE / 'board.toml').read_text())
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        scratch = Path(directory)
        shim = compile_shim(UEFI, FD_BASE, len(fd), requires_header=True, scratch=scratch)
        dtb = patch_dtb((UEFI / 'Resources/DTBs/muyu.dtb').read_bytes(),
                        board['bootimg']['dtb_node'], scratch)
        if struct.unpack_from('>II', dtb) != (0xD00DFEED, len(dtb)):
            raise ValueError('invalid patched DTB magic or size')
        kernel = gzip.compress(shim + fd, compresslevel=1, mtime=0) + dtb
        if len(kernel) >= 64 << 20:
            raise ValueError('raw Image + DTB must be strictly below 64 MiB')

        raw = scratch / 'Image-dtb'
        raw.write_bytes(kernel)
        staged = scratch / 'boot.img'
        subprocess.run([
            sys.executable, UEFI / 'Resources/Scripts/mkbootimg.py', '--kernel', raw,
            '--header_version', '4', '--pagesize', str(PAGE),
            '--os_version', '14.0.0', '--os_patch_level', '2026-02', '-o', staged,
        ], check=True)
        image = unsigned_v4(staged.read_bytes(), kernel)
        staged.write_bytes(image)
        staged.replace(output)

    print(f'BootShim={len(shim)} FD={len(fd)} DTB={len(dtb)} raw kernel={len(kernel)} bytes')
    print(f'v4 hdr_size=1584 osv={OS_VERSION:#010x} rsize=0 sig_size=0 Image.gz-dtb')
    print(f'{output}: {len(image)} bytes ({len(image) / 2**20:.3f} MiB)')
    print(f'SHA-256: {hashlib.sha256(image).hexdigest()}')


if __name__ == '__main__':
    main()
