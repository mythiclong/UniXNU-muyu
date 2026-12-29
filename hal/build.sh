#!/bin/sh
set -eu
cd "$(dirname "$0")"
bundle="$HOME/projects/muyu-macos/phase3-inputs/ShengAudio.driver"
bin="$bundle/Contents/MacOS/ShengAudio"
mkdir -p "$bundle/Contents/MacOS"
plutil -lint Info.plist
cp Info.plist "$bundle/Contents/Info.plist"
xcrun clang -target arm64-apple-macos27.3 -std=c11 -O2 -fvisibility=hidden -Wall -Wextra -Werror \
    -I../package -bundle ShengAudioPlugIn.c -framework CoreAudio -framework CoreFoundation -framework IOKit -o "$bin"
codesign --force --sign - --timestamp=none "$bundle"
codesign --verify --strict --verbose=2 "$bundle"
file "$bin"
xcrun vtool -show-build "$bin"
nm -gU "$bin" | grep ' T _ShengAudioFactory$'
shasum -a 256 "$bin"
