#!/usr/bin/env python3
"""Stage the owner's muyu Iris firmware, or verify a staged input before assembly."""
import argparse
import hashlib
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
NAME = 'vpu30_2v.mbn'
DEST = ROOT / '.cache/firmware/iris' / NAME
SHA256 = 'ade31bd36e5079ac59ec62cc7310ed4603d5bb80a4161c758485bec0ae518ee8'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', nargs='?', type=Path, default=ROOT.parent / 'muyu-firmware' / NAME)
    parser.add_argument('--check', action='store_true', help='verify only, without copying')
    args = parser.parse_args()
    data = args.source.read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA256:
        parser.error(f'{args.source}: unexpected SM8635 firmware SHA-256')
    if not args.check:
        DEST.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=DEST.parent, delete=False) as f:
            f.write(data)
        Path(f.name).replace(DEST)
    print(f'{NAME}: {len(data)} bytes, sha256={SHA256}')


if __name__ == '__main__':
    main()
