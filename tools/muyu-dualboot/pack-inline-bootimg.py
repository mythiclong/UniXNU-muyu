#!/usr/bin/env python3
"""Pack a zero-ramdisk Android v4 boot.img with BootShim + UEFI FD + inline MUYUESP payload."""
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

ROOT = Path(os.environ.get('MUYU_ROOT', Path(__file__).resolve().parents[3])).resolve()
sys.path.insert(0, str(ROOT / 'UniXNU/scripts'))
from unixnu.bootimg import patch_dtb


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--fd', type=Path, required=True)
    p.add_argument('--payload', type=Path, required=True)
    p.add_argument('--dtb', type=Path, required=True)
    p.add_argument('--uefi', type=Path, required=True)
    p.add_argument('--board', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--fd-base', default='0xA7100000')
    p.add_argument('--payload-base', default='0xCA000000')
    args = p.parse_args()

    fd = args.fd.read_bytes()
    payload = args.payload.read_bytes()
    assert len(fd) == 0x300000, f'unexpected fd size: {hex(len(fd))}'
    assert 0 < len(payload) <= 0x04000000 and (len(payload) % 4096) == 0, f'unexpected payload size: {hex(len(payload))}'
    assert payload[510:512] == b'\x55\xaa' and payload[0x47:0x4b] == b'MUYU', 'payload is not MUYUESP FAT32'

    board = tomllib.loads(args.board.read_text())
    dtb_nodes = board.get('bootimg', {}).get('dtb_node', [])

    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        shim_src = args.uefi / 'BootShim/BootShim.S'
        shim_obj = scratch / 'shim.o'
        shim_bin = scratch / 'shim.bin'
        subprocess.run([
            'clang', '--target=aarch64-none-elf', '-c',
            f'-DFD_BASE={args.fd_base}',
            f'-DFD_SIZE={hex(len(fd))}',
            f'-DINLINE_PAYLOAD_BASE={args.payload_base}',
            f'-DINLINE_PAYLOAD_SIZE={hex(len(payload))}',
            '-DREQUIRES_KERNEL_HEADER=1',
            str(shim_src), '-o', str(shim_obj),
        ], check=True)
        subprocess.run(['llvm-objcopy', '-O', 'binary', str(shim_obj), str(shim_bin)], check=True)
        shim = shim_bin.read_bytes()
        syms = subprocess.check_output(['llvm-nm', '-n', str(shim_obj)], text=True)
        off = next((int(l.split()[0], 16) for l in syms.splitlines() if l.endswith(' _Payload')), None)
        assert off == len(shim), f'_Payload offset {off} != len(shim) {len(shim)}'
        base_int = int(args.fd_base, 0)
        expected_total = len(shim) + len(fd) + len(payload)
        hdr_base, hdr_size = struct.unpack_from('<QQ', shim, 8)
        assert shim[56:60] == b'ARM\x64', 'missing ARM64 magic in shim'
        assert (hdr_base, hdr_size) == (base_int, expected_total), (
            f'header mismatch: ({hex(hdr_base)}, {hex(hdr_size)}) != ({hex(base_int)}, {hex(expected_total)})'
        )
        print(f'BootShim OK: len={len(shim)} B, header image_size={hex(hdr_size)} ({hdr_size} B)')

        combined = shim + fd + payload
        patched_dtb = patch_dtb(args.dtb.read_bytes(), dtb_nodes, scratch)
        kernel_blob = gzip.compress(combined, compresslevel=1, mtime=0) + patched_dtb
        kernel_path = scratch / 'Image.gz-dtb'
        kernel_path.write_bytes(kernel_blob)
        empty_ramdisk = scratch / 'ramdisk'
        empty_ramdisk.write_bytes(b'')

        mkbootimg = args.uefi / 'Resources/Scripts/mkbootimg.py'
        args.output.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([
            sys.executable, str(mkbootimg),
            '--kernel', str(kernel_path),
            '--ramdisk', str(empty_ramdisk),
            '--header_version', '4',
            '--pagesize', '4096',
            '--base', '0x0',
            '--kernel_offset', '0x8000',
            '--tags_offset', '0x1e00000',
            '-o', str(args.output),
        ], check=True)

    out_data = args.output.read_bytes()
    assert out_data[:8] == b'ANDROID!', 'missing ANDROID! magic'
    ksize, rsize, _osver, hsize = struct.unpack_from('<4I', out_data, 8)
    ver = struct.unpack_from('<I', out_data, 40)[0]
    assert ver == 4 and rsize == 0, f'bad header: ver={ver} rsize={rsize}'
    sha = hashlib.sha256(out_data).hexdigest()
    print(f'ALL-IN-ONE OK: {args.output} size={len(out_data)} B ({len(out_data)/1048576:.2f} MiB) ver={ver} ksize={ksize} rsize={rsize} sha256={sha}')


if __name__ == '__main__':
    main()
