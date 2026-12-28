# Muyu Pass 2 — macOS 27.3 (26C5035r)

Source and local artifact audit, not a hardware benchmark. The staged payload's
`EFI/UniXNU/unixnu.toml` matches `phase3-inputs/unixnu-ufs-linux.toml` byte for
byte. The packer replaces the board's bring-up arguments, **not** its ADT.
Keep `uke-sensors=0` and `uke-mt2=0`. The changes below are kernel-side;
deploying them requires a later kernel rebuild and repack, not new userspace.

**Scope:** This is a snapshot from before the later scan, fence and boot changes.
The daily template is now in [tools/muyu-dualboot](../tools/muyu-dualboot/unixnu-ufs-linux.toml).
For subsequent operator observations see the [hardware table](../README.md#english)
and [porting record](../porting.toml). The checks below are proposed experiments,
not measured improvements.

## Applied optimizations

- `package/TouchProbe.cpp`: compute min/max over the last valid 40×60 matrix
  only when formatting trace rows, not before every HID report. Before the
  first matrix, report zero. Keep the first console heartbeat; subsequent
  heartbeats and the framebuffer overlay require `uke-diag-log=1`. Counters,
  IRQ handling, doze, fallback polling, contact processing and errors remain.
- `package/CpuFreqProbe.cpp`: share one locked thermal snapshot across the
  three domains for each governor pass's caps. Preserve the two-second age
  check, per-domain limits and separate turbo admission checks. The regular
  TSENS sampler defaults to 250 ms; the CPU loop sleeps 4 or 8 ms.
- `package/WifiNet.cpp`: `log-wifi=1` opts into per-packet classification,
  ARP/DHCP logging and traffic summaries. Normally skip the diagnostic header
  copy (up to 64 bytes per frame) and extra DHCP copy. BPF taps, delivery,
  association, scanning and the one-second stall recovery/speed check remain.

## Why approximately 6 GiB is visible

1. `board.toml` sets `payload.adt.owned_memory_size = 0x180000000` (6 GiB).
   The staged `kernel.macho.adt` contains exactly that little-endian value in
   `/chosen/darwinboot-memory-size`. No daily `maxmem` argument overrides it.
   The separate `dram_base`/`dram_size` describe the low 2 GiB bank at
   `[0x80000000, 0x100000000)`, not a second guaranteed allocation.
2. The local `UniXNU/drivers/DarwinBoot/DarwinBootPkg/Driver/WindowSize.h`
   and ADT generator accept 256 MiB–8 GiB in 2 MiB steps. `DarwinBoot.c`'s
   `AllocateWindow` needs one contiguous conventional-memory run with room
   after alignment and kernel offset. It sets **both** `MemorySize` and
   `MemorySizeActual` to the window. A larger request can fail before XNU.
3. The staged ADT has 16 exclusion slots and 64 outside slots, initially
   empty, plus five outside reservations. The checked-out loader does not
   populate the outside/exclusion tables. The macOS 27.3 XNU patches can
   consume them, but empty slots grant no extra pages. Do not assume that
   comments describing another DarwinBoot revision apply to this build.
   In XNU, `arm_vm_init.c` derives `max_mem_actual` from the handoff and
   subtracts exclusions for `max_mem`; `bsd/kern/kern_mib.c` exposes these
   on macOS as `hw.memsize` and `hw.memsize_usable`, respectively.
4. The 12 GB SKU label does not prove one free span. Preserve UEFI/runtime,
   loader inputs, display, secure firmware, GMU and ADSP reservations.
   `drivers/ShengUfs/NativeUfs.cpp` bounds direct UFS DMA by controller and
   SMMU widths; the display and WLAN paths use 32-bit device addresses with
   translated windows. This is not a universal 4 GiB RAM cap, nor proof
   that every new physical range is reachable.

## Deferred / needs dedicated test

- **RAM:** Capture the exact running loader version, final EFI map, allocated
  window and live ADT ranges; compare `sysctl hw.memsize hw.memsize_usable`
  and `vm_stat`. Reconcile against this SKU's reserved-memory map. Only with
  a verified contiguous surplus and a recoverable, nonpersistent test setup,
  try one 256 MiB increment (6.25 GiB), leaving all reservations intact.
  Check repeated cold starts, sleep/wake, memory pressure, GPU scanout,
  WLAN traffic and read-only UFS checksums concurrently. Stop on any SMMU
  fault, corruption, display error or hang. Beyond 8 GiB needs loader/VM
  work, not just a TOML edit. Do not fake the reported memory size.
- **Frame pacing/heat:** `vsync=120` requests an 8.33 ms period; it does not
  establish physical panel timing. `dpu-scanout=2 dpu-ubwc=2` requests direct
  compressed scanout, subject to backend readiness and eligible buffers.
  Compare idle, scrolling and sustained load at fixed brightness/charging
  state. Record frame-time tails and `kern.unixnu_dpu9_ubwc_diag` (ready,
  flip and error deltas), `kern.unixnu_gpu_dcvs` and `kern.unixnu_cpu_sched`.
  GPU DCVS already waits 4/16 ms active/idle and uses active floor 3. Check
  the 600 ms GPU input boost and 1200 ms CPU non-turbo input boost before
  shortening either; `cpufreq-boost=0` disables turbo, not these windows.
  Keep Edge scheduling, parking, thermal caps and UBWC registers unchanged.
- **Input/network/storage:** Recheck single-click, cover idle beyond two
  minutes, wake, auto-join and DHCP. Compare LAN throughput, latency under
  load and drops. `KeyboardProbe.cpp` waits on IRQs/deadlines; Hall sampling
  and fallback GPIO polling support wake. `ShengEthernet.cpp` already skips
  unchanged speed updates. UFS uses legacy queues (`native-ufs-mcq=0`);
  with IRQs available its 200 µs WFE budget shrinks at queue depth 12 and
  reaches zero at 24. Benchmark completion latency and wakeups before changing
  waits or MCQ. Bluetooth and speaker bring-up are separate projects.
