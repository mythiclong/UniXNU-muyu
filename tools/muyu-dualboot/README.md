# Muyu dual boot and wireless kernel updates

For Xiaomi Pad 7 Pro (`muyu`), macOS 27.3 **26C5035r** only. This is not
an installer. Start with a backed-up tablet, independently bootable recovery,
and a **working** SHNGROOT and persistent 56 GiB SHNGDATA on `linux`. Booting
the daily configuration can write Data. Never copy someone else's GPT or use
a factory disk as a substitute for the bounded child device.

## Check capacity without a device or images

From the device repository, use a C++17 compiler to compare an exact
partition length in bytes and a logical Data size in whole GiB with
`drivers/ShengUfs/MuyuLayout.h`. Python 3.11+ runs the standalone tests.

```sh
TOOLS=tools/muyu-dualboot
c++ -std=c++17 "$TOOLS/check-layout.cpp" -o /tmp/check-layout
/tmp/check-layout 85900365824 56
# Synthetic 72 GiB example for capacity planning only
/tmp/check-layout 77309411328 48 --geometry-only
python3 "$TOOLS/tests/test_layout.py"
```

Use the exact byte count, without rounding up to a whole GiB. The check
includes Data metadata, the tail reserve and a strictly positive gap
after the boot window. Exit 2 means invalid arguments. Exit 1 means the
layout cannot fit or its sizes differ from the reference. With
`--geometry-only`, a fitting candidate returns 0 even when it differs
from the reference. The size mismatch is still printed.

Neither mode checks the partition start, GPT identity, seed, boot firmware
or device state. A fit alone cannot authorize a write. The existing
packaging and update tools still expect the verified 56 GiB seed.

## Host setup and offline checks

Start in the device repository. Use a macOS build shell with Xcode, Python
3.11+ (3.12 for the reference gzip output), LLVM including `llvm-objcopy` and
`llvm-nm`, dtc and mtools on `PATH`. The scripts do not source personal shell
profiles. `MUYU_ROOT` defaults to the parent of the device checkout.

```sh
DEVICE=$PWD
export MUYU_ROOT="$(cd .. && pwd -P)"
TOOLS="$DEVICE/tools/muyu-dualboot"
OUT="$MUYU_ROOT/UniXNU/out/uke/macos-27.3-uke/muyu-macos"
UEFI="$MUYU_ROOT/uefi-uke"
INPUTS="$MUYU_ROOT/phase3-inputs"
```

- Build both companion checkouts first. Tests use the resolved
  `UniXNU/out/feeds/mu_basecore-*/MdePkg/Include`, DarwinBoot sources,
  the UEFI host tests and this board's 26C5035r verification policies.
- Prepare your own `data-56g.dbr` under `$INPUTS`. The default hash pins the
  tested seed. For another device, set `MUYU_SEED_SHA256` to the **previously
  verified** SHA-256 of its original 56 GiB seed. Keep that pin across updates;
  do not derive it from an untrusted incoming bundle. Changing the seed can
  invalidate persistent Data. For automatic repacking also supply
  `kernelcache.decompressed`, `owner-trust-wifi.bundle` and
  `gpuaddon-macos27-wifi.bin` in `$INPUTS`.
- The integration test needs a current `$OUT/payload/payload.img` with matching
  `payload.json` and kernel. It exercises both UFS implementations, the real
  menu parser, media selection via simulated `diskutil`, and promotion and
  interrupted updates in a temporary directory. No SSH, formatting or flashing.

```sh
python3 "$TOOLS/tests/run.py"
```

## Recovery before installation

Review [the menu template](unixnu-ufs-linux.toml). The two kernel entries
must use the same daily arguments; never mix a reset image into this flow.
The inline packer embeds its input FAT image **as supplied**. On a separate
copy, replace the default menu with the reviewed one. Keep the original
`payload.img` and report together. The following commands only create local
artifacts; use a new directory and qualify recovery on hardware first.

```sh
RECOVERY="$MUYU_ROOT/muyu-recovery"
mkdir "$RECOVERY" || exit 1
cp "$OUT/payload/payload.img" "$RECOVERY/inline-fat.img"
mcopy -o -i "$RECOVERY/inline-fat.img" "$TOOLS/unixnu-ufs-linux.toml" ::/EFI/UniXNU/unixnu.toml
python3 "$TOOLS/pack-inline-bootimg.py" \
  --fd "$UEFI/Build/ukePkg/DEBUG_CLANGPDB/FV/SILICIUM_UEFI.fd" \
  --uefi "$UEFI" --dtb "$UEFI/Resources/DTBs/muyu.dtb" \
  --board "$DEVICE/board.toml" --payload "$RECOVERY/inline-fat.img" \
  --output "$RECOVERY/inline-boot.img"
```

On a blank window expect `config: MUYUESP | UFS: RO` from the inline boot.
Dismiss macOS's disk initialization prompt. Check Data, input, Wi-Fi and
exactly one **Native MUYUBOOT Media** whole child (536870912 bytes, 4096-byte
blocks, writable). The helper also recognizes the mounted FAT size. Disk
numbers are not stable. Stop if the map, seed, labels or sizes differ.

## First installation (writes the tablet)

1. Set `PAD_HOST` to your verified SSH alias or `user@host` with sudo access.
   Install the helper in a root-owned path. Only the explicit format command
   creates a filesystem. It is for a **blank** child only, never for repairs.

   ```sh
   export PAD_HOST=tablet-ssh-alias
   scp "$TOOLS/unixnu-boot-init.sh" "$PAD_HOST:unixnu-boot-init.sh"
   ssh -t "$PAD_HOST" 'sudo mkdir -p /usr/local/sbin && sudo install -o root -g wheel -m 0755 unixnu-boot-init.sh /usr/local/sbin/unixnu-boot-init'
   ssh -t "$PAD_HOST" 'sudo /usr/local/sbin/unixnu-boot-init --format MUYUBOOT'
   ```

2. Save an independently boot-tested **payload** (not an Android boot image)
   or its extracted `Payloads` directory outside the build tree. Use that as
   Previous. Preview locally before bootstrapping once; preview never builds
   or connects and does not need `PAD_HOST`.

   ```sh
   cd "$TOOLS"
   GOOD="$RECOVERY/known-good-payload.img"
   ./push-kernel-wifi.sh --prepare-only "$RECOVERY/preview" --bootstrap "$GOOD"
   cat "$RECOVERY/preview/unixnu.toml"
   ./push-kernel-wifi.sh --bootstrap "$GOOD"
   ```

3. Wait for verification **and unmount**. Reboot via the tested inline path;
   expect `config: UFS | UFS: RO`. Current starts after three seconds. On a
   separate boot use Volume ± and Power to check Previous, Data and networking.
   Older recovery kernels may not expose a writable boot window.
4. Only after both entries work, `./pack-slotb-uefi.sh --output "$RECOVERY/slotb.img"`
   builds the **UFS-only** Android v4 image. It does not flash a slot. It has
   no ramdisk or inline ESP: keep the independent recovery image available.

## Subsequent updates

After building the next kernel on the Mac, use exactly one command:

```sh
./push-kernel-wifi.sh --promote-current
./push-kernel-wifi.sh --keep-previous
```

The first is an operator assertion that **the installed Current** booted and
passed checks. The second preserves Previous after a failed or untested
Current. The tool never infers successful boot from SSH reachability. It uses
the newest applicable stage or `payload.img` (the packer removes `stage`),
running only the daily `./unixnu payload` step if absent or older than the
kernel. No script reboots the tablet.

`Config.c` tests the default kernel literally, and `Boot.c` passes that path
unchanged to DarwinBoot. Each `Payloads/g<id>/` contains `kernel.macho.lzma`
and `kernel.prev.lzma`, with `.adt`, `.vroot`, `.trustcache` and `.gpuaddon`
appended to **each full path**. `.crypto-hmac.json` follows the same naming
for audit; DarwinBoot does not read it. Each entry has its own seed copy.

The helper checks the SSH manifest, copies into a new generation, verifies
the files on FAT, syncs, then renames a sibling menu over `unixnu.toml` and
syncs/unmounts. The active generation is never rewritten. The last generation
remains until the next installation. FAT32 is not journaled: a power failure
during rename can damage filesystem metadata. Keep the inline recovery image.
On failure, do not reboot or format; inspect the mount, saved generation menus
and checksums. Only remove a stale `/var/run/unixnu-boot.lock` after verifying
no installer is running. A missing or rejected menu can fall back to inline
only when booted with an inline ESP. A kernel failure after handoff requires
manual selection, not automatic rollback.
