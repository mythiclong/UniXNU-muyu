import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path


BASE = Path(__file__).resolve().parent
SUFFIXES = ('.adt', '.vroot', '.trustcache', '.gpuaddon', '.crypto-hmac.json')
SEED = os.environ.get('MUYU_SEED_SHA256', 'c5f0181b39731fee0513e1a509b047f29f16aeca83f79138ee9eec9772c39f22')


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def menu(generation):
    template = tomllib.loads((BASE / 'unixnu-ufs-linux.toml').read_text())
    current, *actions = template['entry']
    args = current['args']
    required = {'vm-align-16k=1', 'muyu-root-partition=linux', 'native-ufs-root=1',
                'native-source-storage=1', 'data-persist=2'}
    if (current['type'] != 'xnu' or not required.issubset(args.split()) or 'data-reset' in args
            or len(args.encode('ascii')) > 1023 or not re.fullmatch(r'[\w= ./,:+-]+', args)
            or [item['action'] for item in actions] != ['reset', 'shutdown', 'tools']):
        raise ValueError('unexpected daily boot template')
    text = 'version = 1\n[boot]\ntimeout = 3\ndefault = "xnu"\n[kits]\nautoload = false\n'
    for identifier, title, stem, seed in [('xnu', 'Current', 'macho', 'scratch-data'),
                                          ('prev', 'Previous Known-Good', 'prev', 'scratch-prev')]:
        text += (f'[[entry]]\nid = "{identifier}"\ntitle = "macOS 27.3 ({title})"\ntype = "xnu"\n'
                 f'path = "Payloads/{generation}/kernel.{stem}.lzma"\n'
                 f'initrd = "Payloads/{generation}/{seed}.img"\nargs = "{args}"\n')
    for item in actions:
        text += '[[entry]]\n' + ''.join(f'{key} = {json.dumps(item[key])}\n' for key in ('id', 'title', 'type', 'action'))
    tomllib.loads(text)
    return text


def stage(source, dest, previous=False):
    kernel = 'kernel.prev.lzma' if previous else 'kernel.macho.lzma'
    seed = 'scratch-prev.img' if previous else 'scratch-data.img'
    files = {'kernel.macho.lzma': kernel, 'scratch-data.img': seed}
    files.update({'kernel.macho' + suffix: kernel + suffix for suffix in SUFFIXES})
    for original, name in files.items():
        target = dest / name
        if source.is_dir():
            shutil.copyfile(source / original, target)
        else:
            subprocess.run(['mcopy', '-i', source, '::/EFI/UniXNU/Payloads/' + original, target], check=True)
        if not 0 < target.stat().st_size <= 64 * 1024**2:
            raise ValueError(f'missing or oversized artifact: {original}')
    with (dest / kernel).open('rb') as stream:
        header = stream.read(13)
    if len(header) != 13 or not 0 < int.from_bytes(header[5:13], 'little') <= 256 * 1024**2:
        raise ValueError('not a sized DarwinBoot LZMA image')
    with (dest / seed).open('rb') as stream:
        header = stream.read(24)
    if header[:8] != b'DBRDISK1' or int.from_bytes(header[16:24], 'little') != 56 << 30 or digest(dest / seed) != SEED:
        raise ValueError('Data seed differs from the verified 56 GiB seed')


def prepare(source, dest, known_good=None):
    generation = 'g' + secrets.token_hex(8)
    stage(source, dest)
    if source.is_file():
        report = json.loads(source.with_suffix('.json').read_text())
        expected = {'payload_kernel_sha256': 'kernel.macho.lzma', 'adt_sha256': 'kernel.macho.lzma.adt',
                    'trust_cache_sha256': 'kernel.macho.lzma.trustcache', 'gpu_addon_sha256': 'kernel.macho.lzma.gpuaddon',
                    'data_ramdisk_sha256': 'scratch-data.img'}
        for key, name in expected.items():
            if report[key] != digest(dest / name):
                raise ValueError(f'{name} does not match payload.json')
        kernel = source.parents[1] / 'kernel/kernel.macho'
        if kernel.exists() and digest(kernel) != report['kernel_sha256']:
            raise ValueError('stale payload.img: repack the latest kernel before pushing')
    if known_good:
        stage(known_good, dest, True)
    (dest / 'unixnu.toml').write_text(menu(generation))
    names = sorted(dest.iterdir())
    manifest = dest / 'SHA256SUMS'
    manifest.write_text(''.join(f'{digest(path)}  {path.name}\n' for path in names))
    return generation, digest(manifest)


if __name__ == '__main__':
    source, dest, *fallback = map(Path, sys.argv[1:])
    print(*prepare(source, dest, *fallback))
