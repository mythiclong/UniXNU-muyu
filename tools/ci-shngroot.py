#!/usr/bin/env python3
"""CI helper for the 80 GiB muyu SHNGROOT image.

`tables` reads the three windows (OS, SystemOS, App) from a first-pass
SHNGROOT v1 image (the output of `unixnu build userdata` with windows only),
writes each window's 4 KiB block SHA-256 table (`hashes.bin`, the VROOT data
object the kernel reads as `<window>.vroot`), and checks the window digests
against scripts/policies/26C5035r/<name>/verification.json.

`verify` checks that a final SHNGROOT v2 image has the exact layout the
muyu boot firmware and NativeUfs require: version 2, six entries at the
fixed offsets, image_bytes 17,603,493,888, and manifest digest
7fe4878a7bf251fc9cb6a739fab08e22db712133a24ca61d8f95b07fd205f276.
"""
import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

HEADER = 4096
BLOCK = 4096
MIB = 1 << 20
EXPECTED_BYTES = 17603493888
EXPECTED_DIGEST = "7fe4878a7bf251fc9cb6a739fab08e22db712133a24ca61d8f95b07fd205f276"
WINDOWS = {
    "OS": (0x100000, 14493417472, 512, 1),
    "SystemOS": (14494466048, 2917138432, 512, 1),
    "App": (17411604480, 54525952, 512, 1),
}
OBJECTS = {
    "OS.vroot": (17466130432, 113229824, 4096, 3),
    "SystemOS.vroot": (17579376640, 22790144, 4096, 3),
    "App.vroot": (17602445312, 425984, 4096, 3),
}


def entries(header):
    if header[:8] != b"SHNGROOT":
        raise SystemExit("not a SHNGROOT image")
    version, count, image_bytes = struct.unpack_from("<IIQ", header, 8)
    rows = []
    for index in range(count):
        raw = header[24 + 128 * index: 24 + 128 * (index + 1)]
        name = raw[:32].split(b"\0", 1)[0].decode()
        offset, size, block, flags = struct.unpack_from("<QQII", raw, 32)
        rows.append((name, offset, size, block, flags, raw[56:88]))
    return version, count, image_bytes, rows


def tables(args):
    root = Path(args.root)
    out = Path(args.out)
    with root.open("rb") as image:
        header = image.read(HEADER)
        version, count, image_bytes, rows = entries(header)
        if (version, count) != (1, 3):
            raise SystemExit(f"first pass must be SHNGROOT v1 with 3 windows, got v{version} count {count}")
        if hashlib.sha256(header[:4064]).digest() != header[4064:HEADER]:
            raise SystemExit("first-pass manifest header digest mismatch")
        if root.stat().st_size != image_bytes:
            raise SystemExit("first-pass image size does not match its manifest")
        seen = set()
        for name, offset, size, block, flags, digest in rows:
            if (block, flags) != (512, 1) or name not in WINDOWS:
                raise SystemExit(f"unexpected first-pass entry {name} block={block} flags={flags}")
            if (offset, size) != WINDOWS[name][:2]:
                raise SystemExit(f"{name} offset/size ({offset}, {size}) differ from the fixed layout")
            if offset % MIB:
                raise SystemExit(f"{name} offset {offset} is not 1 MiB aligned")
            print(f"window {name}: {size} bytes at {offset}", flush=True)
            dest = out / name / "hashes.bin"
            dest.parent.mkdir(parents=True, exist_ok=True)
            window = hashlib.sha256()
            image.seek(offset)
            remaining = size
            with dest.open("wb") as table:
                while remaining:
                    chunk = image.read(min(8 * MIB, remaining))
                    if not chunk or len(chunk) % BLOCK:
                        raise SystemExit(f"short read of {name} at {offset + size - remaining}")
                    for i in range(0, len(chunk), BLOCK):
                        table.write(hashlib.sha256(chunk[i:i + BLOCK]).digest())
                    window.update(chunk)
                    remaining -= len(chunk)
            if window.digest() != digest:
                raise SystemExit(f"{name}: window digest differs from the first-pass manifest")
            record = json.loads((Path(args.policies) / name / "verification.json").read_text())
            if record.get("image_sha256") != window.hexdigest() or record.get("image_bytes") != size:
                raise SystemExit(f"{name}: window differs from the signed policy record")
            if record.get("blocks_verified") != size // BLOCK:
                raise SystemExit(f"{name}: block count differs from the signed policy record")
            if dest.stat().st_size != (size // BLOCK) * 32:
                raise SystemExit(f"{name}: unexpected hashes.bin size")
            print(f"  {dest}: {dest.stat().st_size} bytes, table sha256 {hashlib.sha256(dest.read_bytes()).hexdigest()}", flush=True)
            seen.add(name)
        if seen != set(WINDOWS):
            raise SystemExit(f"windows {sorted(seen)} do not match {sorted(WINDOWS)}")


def verify(args):
    root = Path(args.root)
    with root.open("rb") as image:
        header = image.read(HEADER)
        version, count, image_bytes, rows = entries(header)
        if (version, count) != (2, 6):
            raise SystemExit(f"expected SHNGROOT v2 count 6, got v{version} count {count}")
        if image_bytes != EXPECTED_BYTES or root.stat().st_size != EXPECTED_BYTES:
            raise SystemExit(f"image_bytes {image_bytes} / file {root.stat().st_size} != {EXPECTED_BYTES}")
        digest = hashlib.sha256(header[:4064]).digest()
        if digest.hex() != EXPECTED_DIGEST or header[4064:HEADER] != digest:
            raise SystemExit(f"manifest digest {digest.hex()} != {EXPECTED_DIGEST}")
        expected = {**{k: v for k, v in WINDOWS.items()}, **OBJECTS}
        seen = set()
        for name, offset, size, block, flags, entry_digest in rows:
            if expected.get(name) != (offset, size, block, flags):
                raise SystemExit(f"entry {name}: ({offset}, {size}, {block}, {flags}) is not the fixed layout")
            if name in OBJECTS:
                image.seek(offset)
                obj = hashlib.sha256()
                remaining = size
                while remaining:
                    chunk = image.read(min(8 * MIB, remaining))
                    if not chunk:
                        raise SystemExit(f"short read of {name}")
                    obj.update(chunk)
                    remaining -= len(chunk)
                if obj.digest() != entry_digest:
                    raise SystemExit(f"{name}: object digest differs from the manifest")
            seen.add(name)
        if seen != set(expected):
            raise SystemExit(f"entries {sorted(seen)} do not cover the fixed layout")
    report = Path(args.root).with_suffix(".ci-verify.txt")
    report.write_text(f"SHNGROOT v2 verified: {EXPECTED_BYTES} bytes, manifest sha256 {EXPECTED_DIGEST}\n")
    print(f"SHNGROOT v2 verified: {EXPECTED_BYTES} bytes, manifest sha256 {EXPECTED_DIGEST}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("tables")
    p.add_argument("--root", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--policies", default="scripts/policies/26C5035r")
    p.set_defaults(func=tables)
    p = sub.add_parser("verify")
    p.add_argument("--root", required=True)
    p.set_defaults(func=verify)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
