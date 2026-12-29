# Qualcomm Iris 3.3 on muyu

SM8635 Cliffs has two VPP pipes. The board uses PAS 9, MMIO 0x0aa00000
(length 0xf0000), the 8 MiB video reservation at 0x9899c000, level-high
SPI 174 (INTID 206) and non-secure SIDs 0x1940 and 0x1947. GCC AXI0 and
VIDEO_CC MVS0C/MVS0 use the existing Cliffs clock provider with a 576 MHz
root. The firmware receives device mappings in its own SMMU domain.
The private IrisLive build adds MAIR index 2 (Device-nGnRnE) to the pinned
ArmSmmu4K live-table implementation without changing other clients.

From the device repository on the build Mac, run

    python3 scripts/stage-iris-firmware.py
    python3 drivers/QcomIris/tools/fetch-sources.py
    sh drivers/QcomIris/tools/check.sh
    python3 scripts/build-iris-vt-probe.py

Staging reads ../muyu-firmware/vpu30_2v.mbn. The build checks the owner
image hash again before embedding it from .cache/firmware/iris. Keep the
image and resulting build products private. A firmware-free build uses the
CI stub. The probe builder needs ffmpeg and ffprobe with libx264, libx265
and libsvtav1. Its signed output is ../phase3-inputs/iris-vt-probe.

Leave iris absent to skip hardware access. Boot with iris=1 first. Read
kern.unixnu_iris with sysctl after startup. Stage 8 and err=0 indicate
successful startup and shutdown. Expect pas_status=0, fw_booted=1,
hfi_ready=1, nonzero IRQ and worker counts, vt_published=0 and power_state=0.
The two success flags latch the initial test. Power is 1 while the controller
is on and -1 after a fault. Negative stages identify the failed operation
(1 map, 2 domain, 3 queues, 4 interrupt, 5 threads, 6 firmware, 7 HFI or
shutdown, 9 publication).

After a clean test replace the argument with iris=2. Expect vt_published=1.
Run iris-vt-probe with no arguments or one of h264, hevc, main10, av1.
Check create=0, hardware=1, frame=1 and increases in the Iris session and
frame counters without new errors. Hardware decode on muyu is pending.

## Sources

The SM8635 Linux tree's patch 0025 supplies the Iris 3.3 shutdown and QoS
sequence. Its muyu DTS supplies the resources. Decode changes from
UniXNU/QcomIris 99942eb..d037ff9 and 3944d594347d39c4723e6fb41ac37018483e13e5
add AV1 handling, omit linear UBWC stride, and release macOS IOSurfaces via
traps 4 and 5. The board retains its checked buffer ownership and PAS cleanup.

- Sheng `b9223ad4020a669b1e62b11fb46c8fbcbafd9b1d` supplies the C HFI,
  session and buffer implementation and the VideoToolbox transport.
- The Cliffs reference is MiCode `5712080a4b0c0b1a879e6d145c601c649ddaddfd`
  and the Uke Linux video series at `fd33b9174872395fc215bfad5127e525eb423467`.
  The board clock and SMMU code start from Sheng's SoC commits `e2c6d4c` and
  `f04fd8b`. The firmware MMIO addresses follow the Uke device-region records
  in that Linux series.
- VideoToolbox's 24A446 cache confirms the service name, the `eset` keys
  `,key` and `,val`, and the `efrm` frame properties key `,fpr`.
