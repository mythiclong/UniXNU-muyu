#!/bin/bash
set -euo pipefail
umask 077
tools=$(cd "$(dirname "$0")" && pwd -P)
device=$(cd "$tools/../.." && pwd -P)
base=$(cd "${MUYU_ROOT:-$device/..}" && pwd -P)
out="$base/UniXNU/out/uke/macos-27.3-uke/muyu-macos"
inputs="$base/phase3-inputs"
usage() {
    echo "Usage: $0 [--prepare-only NEW_DIR] (--bootstrap KNOWN_GOOD_PAYLOAD_IMG_OR_DIR | --promote-current | --keep-previous)" >&2
    exit 2
}
preview=
if [[ ${1:-} == --prepare-only ]]; then
    [[ $# -ge 3 ]] || usage
    preview=$2
    shift 2
fi
case ${1:-} in
    --bootstrap) [[ $# == 2 && -e $2 ]] || usage; mode=bootstrap; shift ;;
    --promote-current) [[ $# == 1 ]] || usage; mode=current; shift ;;
    --keep-previous) [[ $# == 1 ]] || usage; mode=previous; shift ;;
    *) usage ;;
esac
if [[ ! $preview ]]; then
    target=${PAD_HOST:?Set PAD_HOST to an SSH host alias or user@host}
    [[ $target =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.@-]*$ ]] || usage
fi

stage="$out/payload/stage/EFI/UniXNU/Payloads"
image="$out/payload/payload.img"
kernel="$out/kernel/kernel.macho"
if [[ -s $stage/kernel.macho.lzma && ! $kernel -nt $stage/kernel.macho.lzma && ! $image -nt $stage/kernel.macho.lzma ]]; then
    source_path=$stage
else
    if [[ ! -s $image || $kernel -nt $image ]]; then
        [[ ! $preview && -s $kernel ]] || { echo 'No up-to-date payload; preview never builds.' >&2; exit 1; }
        if [[ $mode == bootstrap && ( $1 -ef $image || $1 -ef $stage ) ]]; then
            echo 'Save the known-good payload outside the build tree before repacking.' >&2
            exit 1
        fi
        (
            cd "$base/UniXNU"
            export UNIXNU_KERNELCACHE="$inputs/kernelcache.decompressed"
            ./unixnu payload -D "$device" --owner-trust-cache "$inputs/owner-trust-wifi.bundle" \
                --data-ramdisk "$inputs/data-56g.dbr" --gpu-addon "$inputs/gpuaddon-macos27-wifi.bin" \
                --unique-chip-id 0x12345678
        )
    fi
    source_path=$image
fi
if [[ $preview ]]; then
    mkdir "$preview"
    exec python3 "$tools/prepare-boot.py" "$source_path" "$preview" "$@"
fi
bundle=$(mktemp -d)
remote=
cleanup() {
    rm -rf "$bundle"
    if [[ $remote ]]; then ssh "$target" "rm -rf -- '$remote'" || true; fi
}
trap cleanup EXIT
result=$(python3 "$tools/prepare-boot.py" "$source_path" "$bundle" "$@")
read -r generation checksum <<< "$result"
staging=$(ssh "$target" 'mktemp -d /private/tmp/unixnu.XXXXXXXX')
[[ $staging =~ ^/private/tmp/unixnu\.[a-zA-Z0-9]{8}$ ]] || exit 1
remote=$staging
scp "$bundle"/* "$target:$remote/"
ssh -t "$target" "sudo /usr/local/sbin/unixnu-boot-init --install $remote $mode $generation $checksum"
