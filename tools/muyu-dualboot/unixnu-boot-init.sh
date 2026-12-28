#!/bin/bash
set -euo pipefail
export PATH=/usr/bin:/bin:/usr/sbin:/sbin LC_ALL=C COPYFILE_DISABLE=1
umask 077

fail() { echo "MUYUBOOT: $*" >&2; exit 1; }
field() { plutil -extract "$1" raw -o - - <<< "$info"; }

find_disk() {
    local list total index disk info name found=
    list=$(diskutil list -plist)
    total=$(plutil -extract WholeDisks raw -expect array -o - - <<< "$list")
    for ((index=0; index<total; index++)); do
        disk=$(plutil -extract "WholeDisks.$index" raw -o - - <<< "$list")
        [[ $disk =~ ^disk[0-9]+$ ]] || fail 'invalid whole-disk identifier'
        info=$(diskutil info -plist "/dev/$disk") || fail "cannot inspect $disk"
        name=$(field MediaName 2>/dev/null || true)
        case $name in
            'Native MUYUBOOT Media'|MUYUBOOT|'UniXNU Boot Window'|'UniXNU Boot Window Media') ;;
            *) continue ;;
        esac
        [[ ! $found ]] || fail 'ambiguous boot media'
        [[ $(field DeviceIdentifier) == "$disk" && $(field WholeDisk) == true &&
           ($(field TotalSize) == 536870912 || $(field TotalSize) == 535695360) && $(field DeviceBlockSize) == 4096 &&
           $(field WritableMedia) == true ]] || fail "wrong geometry or protection on $disk"
        found=$disk
    done
    [[ $found ]] || fail 'no matching whole disk'
    echo "$found"
}

suffixes=('' .adt .vroot .trustcache .gpuaddon .crypto-hmac.json)
current=(scratch-data.img)
previous=(scratch-prev.img)
for suffix in "${suffixes[@]}"; do
    current+=("kernel.macho.lzma$suffix")
    previous+=("kernel.prev.lzma$suffix")
done

hash_files() (
    cd "$1" || exit 1
    shift
    shasum -a 256 "$@" | sort -k2
)

verify_generation() {
    local dir=$1
    hash_files "$dir" unixnu.toml "${current[@]}" "${previous[@]}" | cmp - "$dir/SHA256SUMS" || fail 'stored generation checksum mismatch'
}

install_generation() {
    local source=$1 mode=$2 generation=$3 expected=$4
    local dest=Payloads/$generation active= old item index stale
    local incoming=(unixnu.toml "${current[@]}")
    local fallback=("${previous[@]}")
    [[ $generation =~ ^g[0-9a-f]{16}$ && $expected =~ ^[0-9a-f]{64}$ ]] || fail 'bad transaction identifiers'
    [[ ! -e $dest && ! -L $dest ]] || fail 'generation already exists'
    if [[ $mode == bootstrap ]]; then
        [[ ! -e unixnu.toml ]] || fail 'already initialized; choose a verified fallback'
        incoming+=("${previous[@]}")
    else
        case $mode in
            current) fallback=("${current[@]}") ;;
            previous) ;;
            *) fail 'invalid promotion mode' ;;
        esac
        active=$(sed -nE 's|^path = "Payloads/(g[0-9a-f]{16})/kernel\.macho\.lzma"$|\1|p' unixnu.toml)
        [[ $active =~ ^g[0-9a-f]{16}$ ]] || fail 'unrecognized active configuration'
        old=Payloads/$active
        cmp unixnu.toml "$old/unixnu.toml" || fail 'active config differs from saved config'
        verify_generation "$old"
    fi
    for item in "${incoming[@]}" SHA256SUMS; do
        [[ -s $source/$item && -f $source/$item && ! -L $source/$item ]] || fail "invalid input: $item"
    done
    [[ $(shasum -a 256 "$source/SHA256SUMS" | cut -d' ' -f1) == "$expected" ]] || fail 'manifest transfer mismatch'
    hash_files "$source" "${incoming[@]}" | cmp - "$source/SHA256SUMS" || fail 'transfer checksum mismatch'
    for stale in Payloads/g*; do
        [[ $stale =~ ^Payloads/g[0-9a-f]{16}$ && -d $stale && $stale != "Payloads/$active" ]] || continue
        [[ -f $stale/unixnu.toml && -f $stale/SHA256SUMS ]] || continue
        rm -f "$stale"/unixnu.toml "$stale"/SHA256SUMS
        for item in "${current[@]}" "${previous[@]}"; do rm -f "$stale/$item"; done
        rmdir "$stale"
    done
    mkdir "$dest"
    pending=$dest
    for item in "${incoming[@]}"; do cp "$source/$item" "$dest/$item"; done
    hash_files "$dest" "${incoming[@]}" | shasum -a 256 | grep -q "^$expected " || fail 'FAT readback mismatch'
    if [[ $active ]]; then
        cmp <(grep '^args = ' "$old/unixnu.toml") <(grep '^args = ' "$dest/unixnu.toml") || fail 'boot arguments changed'
        for index in "${!fallback[@]}"; do
            cp "$old/${fallback[index]}" "$dest/${previous[index]}"
            cmp "$old/${fallback[index]}" "$dest/${previous[index]}" || fail 'fallback copy mismatch'
        done
    fi
    hash_files "$dest" unixnu.toml "${current[@]}" "${previous[@]}" > "$dest/SHA256SUMS"
    cp "$dest/unixnu.toml" "menu-$generation.tmp"
    sync
    verify_generation "$dest"
    cmp "$dest/unixnu.toml" "menu-$generation.tmp"
    pending=
    mv -f "menu-$generation.tmp" unixnu.toml
    sync
    cmp "$dest/unixnu.toml" unixnu.toml
}

cleanup() {
    local status=$?
    set +e
    if [[ $pending ]]; then rm -rf "$pending"; fi
    cd /
    if [[ $mounted ]]; then
        sync
        diskutil unmount "/dev/$disk" || status=1
    fi
    rmdir /var/run/unixnu-boot.lock || status=1
    exit "$status"
}

main() {
    [[ $EUID == 0 ]] || fail 'run with sudo'
    case ${1:-} in
        --format) [[ $# == 2 && $2 == MUYUBOOT ]] || fail 'confirm with --format MUYUBOOT' ;;
        --install) [[ $# == 5 && $2 =~ ^/private/tmp/unixnu\.[a-zA-Z0-9]{8}$ ]] || fail 'invalid upload' ;;
        *) fail 'usage: sudo unixnu-boot-init --format MUYUBOOT' ;;
    esac
    pending= mounted=
    mkdir /var/run/unixnu-boot.lock || fail 'another update or stale lock'
    trap cleanup EXIT
    trap 'exit 1' HUP INT TERM
    disk=$(find_disk)
    local info mountpoint
    info=$(diskutil info -plist "/dev/$disk")
    if [[ $1 == --format ]]; then
        [[ $(field Mounted 2>/dev/null || true) != true && -z $(field MountPoint 2>/dev/null || true) &&
           -z $(field FilesystemType 2>/dev/null || true) ]] || fail 'refusing to reformat a mounted or recognized filesystem'
        [[ $(find_disk) == "$disk" && -c /dev/r$disk ]] || fail 'device changed'
        newfs_msdos -F 32 -S 4096 -c 1 -s 131072 -v MUYUBOOT "/dev/r$disk"
    fi
    info=$(diskutil info -plist "/dev/$disk")
    if [[ -z $(field MountPoint 2>/dev/null || true) ]]; then diskutil mount "/dev/$disk"; fi
    mounted=yes
    [[ $(find_disk) == "$disk" ]] || fail 'media changed after mounting'
    info=$(diskutil info -plist "/dev/$disk")
    mountpoint=$(field MountPoint)
    [[ $(field VolumeName) == MUYUBOOT && $(field FilesystemType) == msdos && -n $mountpoint &&
       $mountpoint == /Volumes/* && $(stat -f %d "$mountpoint") == "$(stat -f %r "/dev/$disk")" ]] || fail 'wrong mount or filesystem'
    cd "$mountpoint"
    mkdir -p EFI/UniXNU/Payloads
    cd EFI/UniXNU
    if [[ $1 == --format ]]; then
        sync
        mounted=
        echo "Prepared $disk at $mountpoint"
    else
        shift
        install_generation "$@"
    fi
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then main "$@"; fi
