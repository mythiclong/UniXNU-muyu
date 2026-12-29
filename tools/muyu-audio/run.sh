#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
python3 scripts/check-wcn-power.py
python3 scripts/gen-muyu-aw88261.py
python3 scripts/gen-muyu-aw88261.py --check
python3 -B tools/muyu-audio/test_acf.py
python3 -B tools/muyu-audio/test_speakers.py
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
set -- -Wall -Wextra -Werror -fsanitize=address,undefined -fno-sanitize-recover=all -Ipackage -I.cache/firmware/aw88261
for src in ShengGpr ShengAudioReach; do
    clang -std=c11 "$@" -c "package/$src.c" -o "$out/$src.o"
done
clang++ -std=c++17 "$@" tools/muyu-audio/test.cpp package/MuyuAw88261.cpp "$out"/*.o -o "$out/test"
"$out/test"
python3 - "$out/dma-functions.inc" <<'PY'
from pathlib import Path
import sys
source = Path('package/UkeAudioProbe.cpp').read_text()
with open(sys.argv[1], 'w') as out:
    for signature in ('void fillPlayback(int16_t *dst, uint64_t n) {', 'bool submit(uint64_t n) {', 'void handleAsync(const ArAnswer &a) {', 'bool silentDma() {',
                      'bool command(uint32_t len, const uint8_t *pkt, uint32_t opcode) {',
                      'bool graphCmd(uint32_t opcode) {', 'bool startEndpoint() {',
                      'bool clockPresent(Aw88261::Quad &amps) {', 'void stopEndpoint(Aw88261::Quad &amps, bool started) {',
                      'bool wanted() {', 'int streamMuyu(Aw88261::Quad &amps, bool &started) {'):
        start = source.index(signature)
        print(source[start:source.index('\n}', start)+2], file=out)
PY
clang++ -std=c++17 "$@" -I"$out" tools/muyu-audio/dma.cpp package/MuyuAw88261.cpp "$out"/*.o -o "$out/dma"
"$out/dma"
if [ "$(uname -s)" = Darwin ]; then
    clang -std=c11 "$@" tools/muyu-audio/hal.c -framework IOKit -framework CoreAudio -framework CoreFoundation -o "$out/hal"
    "$out/hal"
fi
