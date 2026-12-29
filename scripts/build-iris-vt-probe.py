#!/usr/bin/env python3
"""Build a standalone arm64 probe with four synthetic single-frame streams."""
import json
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
output = root.parent / 'phase3-inputs/iris-vt-probe'
with tempfile.TemporaryDirectory() as temp:
    tmp = Path(temp)
    vectors = []
    for name, tag, atom, encoder, options in [
        ('h264', 'avc1', 'avcC', 'libx264', ['-preset', 'ultrafast']),
        ('hevc', 'hvc1', 'hvcC', 'libx265', ['-x265-params', 'log-level=error:info=0']),
        ('main10', 'hvc1', 'hvcC', 'libx265', ['-x265-params', 'log-level=error:info=0']),
        ('av1', 'av01', 'av1C', 'libsvtav1', ['-preset', '10']),
    ]:
        movie = tmp / (name + '.mp4')
        subprocess.run(['ffmpeg', '-loglevel', 'error', '-f', 'lavfi', '-i', 'color=black:s=640x480',
                        '-frames:v', '1', '-pix_fmt', 'yuv420p10le' if name == 'main10' else 'yuv420p',
                        '-c:v', encoder, *options, '-tag:v', tag, movie], check=True)
        metadata = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries',
                              'stream=extradata_size:packet=pos,size', '-of', 'json', movie]))
        packet, = metadata['packets']
        data = movie.read_bytes()
        start = int(packet['pos'])
        sample = data[start:start + int(packet['size'])]
        end = data.index(atom.encode()) + 4
        record = data[end:end + metadata['streams'][0]['extradata_size']]
        if len(record) + 8 != int.from_bytes(data[end-8:end-4], 'big'):
            raise ValueError(f'bad {atom} size')
        def array(blob):
            return '(unsigned char[]){' + ','.join(map(str, blob)) + '}'
        vectors.append(f'{{"{name}", \'{tag}\', @"{atom}", {array(record)}, {len(record)}, '
                       f'{array(sample)}, {len(sample)}}},')
    (tmp / 'vectors.inc').write_text('\n'.join(vectors))
    subprocess.run(['xcrun', 'clang', '-arch', 'arm64', '-Os', '-fobjc-arc', '-Wall', '-Werror',
                    '-I', tmp, root / 'package/tests/muyu_iris_vt_probe.m', '-framework', 'Foundation',
                    '-framework', 'CoreMedia', '-framework', 'CoreVideo', '-framework', 'VideoToolbox',
                    '-o', output], check=True)
subprocess.run(['codesign', '--force', '--sign', '-', output], check=True)
subprocess.run(['codesign', '--verify', '--strict', output], check=True)
