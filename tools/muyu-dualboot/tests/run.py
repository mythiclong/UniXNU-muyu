import hashlib
import os
import plistlib
import runpy
import subprocess
import tempfile
import tomllib
from pathlib import Path


tests = Path(__file__).resolve().parent
scripts = tests.parent
device = scripts.parents[1]
root = Path(os.environ.get('MUYU_ROOT', device.parent)).resolve()
firmware = root / 'uefi-uke/Platforms/Xiaomi/ukePkg'
driver = device / 'drivers/ShengUfs'
package = root / 'UniXNU/package/UniXNUPkg'
payload = root / 'UniXNU/out/uke/macos-27.3-uke/muyu-macos/payload/payload.img'
template = tomllib.loads((scripts / 'unixnu-ufs-linux.toml').read_text())
helper = scripts / 'unixnu-boot-init.sh'
push = scripts / 'push-kernel-wifi.sh'
suffixes = ('', '.adt', '.vroot', '.trustcache', '.gpuaddon', '.crypto-hmac.json')


def run(*command, **options):
    return subprocess.run(command, check=True, **options)


def shell(body, *args, success=True):
    result = subprocess.run(['/bin/bash', '-c', 'source "$1"; shift; ' + body, 'host-test', helper, *args],
                            capture_output=True, text=True)
    assert (result.returncode == 0) == success, (result.returncode, result.stdout, result.stderr)
    return result.stdout.strip()


def disk_tests(temp):
    good = dict(DeviceIdentifier='disk8', WholeDisk=True, MediaName='Native MUYUBOOT Media',
                TotalSize=536870912, DeviceBlockSize=4096, WritableMedia=True)
    other = dict(good, DeviceIdentifier='disk1', MediaName='Native Data Media', VolumeName='MUYUBOOT')
    for first, second, ok in [(good, other, True), (good, dict(good, DeviceIdentifier='disk1'), False),
                              (dict(good, TotalSize=535695360), other, True),
                              (dict(good, TotalSize=536870911), other, False), (dict(good, WholeDisk=False), other, False),
                              (dict(good, DeviceBlockSize=512), other, False), (dict(good, WritableMedia=False), other, False),
                              (dict(good, MediaName='Other'), other, False)]:
        for name, data in [('list', {'WholeDisks': ['disk8', 'disk1']}), ('disk8', first), ('disk1', second)]:
            (temp / name).write_bytes(plistlib.dumps(data))
        selected = shell('cd "$1"; diskutil() { if [[ $1 == list ]]; then cat list; else cat "${3##*/}"; fi; }; find_disk',
                         temp, success=ok)
        if ok:
            assert selected == 'disk8'
    print('PASS whole-media selection, decoys, wrong size, block size, write protection and ambiguity')


def menu_test(binary, volume):
    text = (volume / 'unixnu.toml').read_bytes()
    config = tomllib.loads(text.decode())
    assert config['boot'] == {'timeout': 3, 'default': 'xnu'}
    parsed = run(binary, input=text, stdout=subprocess.PIPE).stdout.decode().splitlines()
    assert parsed[::2] == [template['entry'][0]['args']] * 2, [len(line) for line in parsed]
    paths = parsed[1::2]
    assert paths == [entry['path'] for entry in config['entry'][:2]]
    assert [entry['title'] for entry in config['entry']] == [
        'macOS 27.3 (Current)', 'macOS 27.3 (Previous Known-Good)', 'Restart', 'Power off', 'Tools']
    loader = (root / 'UniXNU/drivers/DarwinBoot/DarwinBootPkg/Driver/DarwinBoot.c').read_text()
    assert 'if (LzmaSuffix (Path))' in loader and 'CopyMem (TreePath, Request->KernelPath, Length)' in loader
    for suffix in suffixes[1:5]:
        assert f'StrCatS (TreePath, Length / sizeof (CHAR16) + 11, L"{suffix}")' in loader
    for entry in config['entry'][:2]:
        assert entry['args'] == template['entry'][0]['args']
        assert entry['path'].endswith('.lzma') and (volume / entry['initrd']).is_file()
        for suffix in suffixes:
            assert (volume / (entry['path'] + suffix)).stat().st_size > 0
    return [volume / path for path in paths]


def transaction_tests(temp):
    volume = temp / 'volume'
    (volume / 'Payloads').mkdir(parents=True)
    binary = temp / 'menu'
    mde = next((root / 'UniXNU/out/feeds').glob('mu_basecore-*/MdePkg/Include'))
    run('clang', '-std=c11', '-fshort-wchar', '-fno-builtin-wcslen', '-DMDEPKG_NDEBUG', '-O2', '-Wl,-dead_strip', '-Wno-return-type',
        '-I', mde, '-I', mde / 'AArch64', '-I', package / 'Include', '-I', package / 'Library/UniXNULib',
        '-I', firmware / 'Tests', tests / 'boot-menu.c', '-o', binary)

    def preview(name, *options):
        dest = temp / name
        result = run(push, '--prepare-only', dest, *options, capture_output=True, text=True)
        return dest, *result.stdout.split()

    def install(bundle, mode, success=True, interrupt=False):
        dest, generation, checksum = bundle
        mock = 'mv() { exit 33; }; ' if interrupt else ''
        shell('cd "$1"; shift; sync() { :; }; ' + mock + 'install_generation "$@"',
              volume, dest, mode, generation, checksum, success=success)

    first = preview('first', '--bootstrap', payload)
    install(first, 'bootstrap')
    initial = (volume / 'unixnu.toml').read_bytes()
    current, previous = menu_test(binary, volume)
    assert current != previous
    for suffix in suffixes:
        assert Path(str(current) + suffix).read_bytes() == Path(str(previous) + suffix).read_bytes()
    install(first, 'bootstrap', False)
    next_set = preview('next', '--promote-current')
    artifact = next_set[0] / 'kernel.macho.lzma.adt'
    original = artifact.read_bytes()
    artifact.write_bytes(b'corrupt')
    install(next_set, 'current', False)
    artifact.write_bytes(original)
    install(next_set, 'current', False, interrupt=True)
    assert (volume / 'unixnu.toml').read_bytes() == initial
    menu_test(binary, volume)
    updated = preview('updated', '--promote-current')
    addon = updated[0] / 'kernel.macho.lzma.gpuaddon'
    addon.write_bytes(b'new addon')
    manifest = updated[0] / 'SHA256SUMS'
    manifest.write_text(''.join(f'{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n'
                                for path in sorted(updated[0].iterdir()) if path != manifest))
    install((*updated[:2], hashlib.sha256(manifest.read_bytes()).hexdigest()), 'current')
    current, previous = menu_test(binary, volume)
    assert Path(str(current) + '.gpuaddon').read_bytes() == b'new addon'
    assert Path(str(previous) + '.gpuaddon').read_bytes() != b'new addon'
    install(preview('retry', '--keep-previous'), 'previous')
    current, previous = menu_test(binary, volume)
    assert Path(str(previous) + '.gpuaddon').read_bytes() != b'new addon'
    Path(str(previous) + '.adt').unlink()
    install(preview('damaged', '--keep-previous'), 'previous', False)
    print('PASS actual Config.c menu, literal LZMA companions, checksums, interrupted commit, promotion and fallback retention')


with tempfile.TemporaryDirectory() as directory:
    temp = Path(directory)
    assert (driver / 'MuyuLayout.h').read_bytes() == (firmware / 'Drivers/UkeUfsDxe/MuyuLayout.h').read_bytes()
    for script in (helper, push, scripts / 'pack-slotb-uefi.sh'):
        run('/bin/bash', '-n', script)
    os.environ['MUYU_DEVICE'] = str(device)
    fixture = runpy.run_path(str(firmware / 'Tests/run.py'))
    run('clang++', '-std=c++17', '-O2', '-I', driver, tests / 'boot-window.cpp', '-o', temp / 'bounds')
    run(temp / 'bounds', input=fixture['manifest'])
    disk_tests(temp)
    transaction_tests(temp)
