# Adreno740

Native XNU Adreno driver. Owns GMU startup, the CP ring, BOs, native 4 KiB SMMU contexts, fences and cache maintenance.

Current state on sheng (Adreno 740): GPU commands and the scanout copy run on hardware. The same driver carries an Adreno 732 (SM7675, `gen71100` firmware) profile for uke; its SoC-specific values are selected from the GPU node's `qcom,chipid` and `reg-names`, the current iPadOS 27 integration awaits device qualification. The profile enables CP preemption with a 2196 KiB record, 1.5 MiB GMEM and the board GMU counter offset. IFPC remains disabled by the startup policy.

Two priority rings preserve queue FIFO and per-ring page tables. Context switching uses the executed-table snapshot, GMEM save/restore and a preemption postamble. The host scheduling check covers packet sequencing, priority changes and fence-history rollover; board policy selects the mode.

Build and interface details: [documentation](https://unixnu.com/drivers/adreno740). Component sources and dependencies: [catalog](https://unixnu.com/reference/components).

The first 16 hang recoveries record the pre-reset CP state, SMMU status and
recovery result in the kernel log. With `gpu-trace=1`, the same records are
retained as GPU trace metadata. Stranded ring-switch recoveries capture the
ring state before resetting its pointers.

Rejected submissions retain their first 16 validation failures in
`native_adreno_submit_rejections` and GPU trace event 66. Records identify the
stage, IB index, native status, handle and requested/mapped ranges. The stages
are declared in `NativeAdrenoSubmitDiagnostic.h`. Busy ring retries are excluded.

## Fence waits

A waiter sleeps until the completion pass finds its fence written on the ring that issued it; its only timeout is the caller's deadline. The board's GPU interrupt handler asks for the pass through `native_adreno_gpu_interrupt(status)`; the pass retires finished jobs, looks at the switch between the two rings again and wakes the waiters. The hang check runs one pass per period. A wait that pauses under the driver's lock drives the ring switch itself. `gpu-fence-wake=0` keeps the board's timed pause for the waiters. Counters: `native_adreno_fence_wake`.

Display watches are separate one-shot notifications. Arming publishes a new generation and rechecks live ring timestamps before consulting cached progress. Only that generation can claim the callback. `checkDisplayWatchLockFree()` returns true only for a still-pending, readable target; a two-ring global prefix still needs the locked completion pass. On muyu the existing DCVS tick also checks recent watches for up to 32 ms, so a missed IRQ can be recovered without another timer. A pending target counts as demand before the normal thermal cap, even when busy sampling misses it. Run `python3 drivers/Adreno740/tests/run-core-host.py --display-watch` from the device checkout.

### muyu scrolling measurements

The primary compositor signals GPU demand before buffer publication and any CPU page-table drain. The governor checks for a compositor submit in the last 16 ms alongside an application submit in the last 80 ms. A match requests the top OPP subject to the normal thermal limits. The first client after idle can wake the governor even when the active and idle floors coincide. Framed submissions skip the diagnostic command-ring readback unless driver diagnostics are active. All cache publication, barriers, fence packets and table-switch checks remain in place.

Capture these counters before and after the same timed Edge scroll, and sample during motion for instantaneous values. Separate the first swipe after idle from steady scrolling.

```sh
sysctl kern.unixnu_display kern.unixnu_gpu_dcvs kern.unixnu_gpu_ring kern.unixnu_cpu_sched kern.unixnu_dpu9_ubwc_diag
```

Use deltas of cumulative counters. At 120 Hz one refresh takes 8.33 ms. Compare `fence_us / fence_wait`, `fence_8ms / presents`, `latch_us / latches` and latches per second. The display totals in microseconds wrap at 32 bits. The fence and latch stages can overlap between swaps.

* `wait_top / fence_wait` measures the fraction of waits starting at the maximum voted OPP. `pending_top / pending_samples` counts governor samples during pending watches in the first 32 ms. Longer waits can contribute multiple samples. `paired_ramps` counts successful top transitions with overlapping work outside the previous 180 ms display window. `bw_idx` reports the last successful GMU bandwidth vote. On 0x43030b00 level 3 pairs with index 3 and level 11 with index 6. Check `vote_fail` and `therm_caps` alongside these values.
* `ttbr=1` means the CPU drains old jobs before changing GPU address spaces. `vm_drains` counts these calls including empty drains. `vm_drain_us` includes retirement work and `vm_drain_8ms` counts calls lasting at least 8 ms. Compare `submit_us / submits` with `publish_us / submits` for elapsed time under the lock and its cache publication portion. These exclude lock acquisition and explicit dependency waits. Drain attempts can include failed submissions while submit totals cover accepted work.
* `vm_blocks` counts calls to `thread_block` during single-ring CPU table changes. `vm_rechecks` counts returns at the short deadline. Multiple rechecks per drain are normal. Compare `vm_block_us` (elapsed time around those calls, including scheduling latency) with `vm_drain_us` and separately sample CPU use. Serialization across VMs still applies.
* DPU9 readiness and mode advertise decoder support. The producer must render a compatible compressed allocation and issue Method 9 on a live imported BO. `DPUQ` queries scanout eligibility. `UBW4` carries four little-endian 32-bit values in order, pixel offset, pixel pitch, flag pitch and total bytes. `UBWC` inserts a 64-bit imported companion handle before those values on the linear anchor. Include the actual GPU write target in submission tracking and preserve the linear fallback for unsupported surfaces. Never tag linear pixels as compressed.
* `dpuq`, `ubw4_req` and `companion_req` count those requests before the readiness gate. `stored` counts successful registry writes, `entries` counts current registrations and `flips` counts compressed presents. If the request counts stay zero, work belongs in the Metal/Turnip addon. Prefer rendering directly to a compatible target over adding a full-frame conversion pass.

### muyu single-ring admission experiment

After the successful mode 2 probe on chip 0x43030b00, the driver defaults to `gpu-cap=1`. With a render server open, one application job across all clients can be ahead of the hardware fence. Application submit calls wait in arrival order before dispatch and release the driver lock during sleep. A completion wakes the head. A 1 ms recheck covers missed interrupts. At 250 ms the call returns the usual ring-full Busy response without accepting the job. WindowServer skips admission. Every accepted job retains its original FIFO position and fence. A long job already running can still block the compositor. Use `gpu-cap=0` for a control run.

Read `kern.unixnu_gpu_ring` before and after motion. The `ws_` and `client_` counters separate WindowServer and other work. Divide publication time and maintained KiB by submits, and CP times by timed jobs. The 19.2 MHz CP counter measures the interval from just before ring submission to the post-prologue stamp (`queue_us`, including ring emission and context changes) and from there through the IBs (`gpu_us`, excluding final BV synchronization and fence). Both have >=8 ms counts. Replays, stale slots and invalid samples contribute to `unstamped`. Use `gpu-timeline=0` to disable stamping. The four most recently timed connections appear as `c<ID>=PID/timed/gpu_us/queue_us`. These rows reset on eviction.

`ring_depth_max` is the peak sampled depth including the new job. `ws_behind_client` counts WS submissions that found application work pending. `throttled_submits` counts calls that slept, `throttle_us` measures admission time and `cap_expired` counts Busy returns. Compare these with the display histogram. `fence_p95_bucket` covers completed producer waits since boot. For a timed window subtract `fence_hist_ms` bin by bin, then find the bin containing rank ceil(0.95 × waits). The exclusive upper limits are 2, 4, 8, 12, 16, 32 and 64 ms, followed by >=64 ms.

### muyu TTBR0 safety

The SM8635 board uses SMMU bank 0, user SID 0 and kernel ASID 2. Each client has its own 4 KiB tables and a distinct ASID starting at 16. A same-VM submit skips the switch. A CPU switch holds the submit lock through retirement of all older jobs and the barrier, 64-bit TTBR0 write, barrier and readback. Unmap and ASID recycling retain their TLB invalidation and synchronization.

After successful IRQ attachment and a witnessed fence IRQ, a pending drain sleeps on a dedicated event signaled by CP_CACHE_FLUSH_TS (bit 20). The normal completion worker needs the submit lock. The waiter therefore rechecks the acquired fence itself after each wake or 1 ms deadline. The existing 2 s per-fence timeout remains. `gpu-fence-wake=0` restores polling for this path and disables the usual IRQ-based client waits.

On muyu (SM8635, 0x43030b00, gen71100), the board tries mode 2 automatically on the idle primary ring. The shared SCM service sends standard SMC64 SiP INFO 0x42000601 with one argument 0x02000c1b. Only x0=0 and x1=1 allow MP 0x42000c1b with four VALs (0xffff0000 for CP register 0 and CB0, then three 0xffffffff). MP success requires x0=0. The kernel log records both replies. `gpu-ttbr=1` skips both aperture calls and the CP probe. An explicit 2 still requires both checks.

Before opening clients, publication fences a scratch NOP under a fresh ASID and checks the complete TTBR0 and bank status. Only a clean probe and successful return to the kernel table enable in-ring `CP_SMMU_TABLE_UPDATE` (0x53). The GPU waits for the preceding timestamp before changing tables. The CPU can queue the next VM without waiting. Muyu uses one ring. Preempted restores and GPU restart after a persistent hang are unqualified. A failed probe selects mode 1. If a fence remains outstanding, the probe VM and ASID stay reserved and CPU switching must still wait for retirement. A permanently stalled CP can still require a reboot.

In `kern.unixnu_gpu_dcvs` look for `cp_ap=1/0 cp_check=0x0` and `ttbr=2`. The pair is confirmed availability and signed MP x0 (INFO x0 when unavailable, INT32_MIN when skipped by boot argument). A skipped probe reads `cp_check=0xffffffff`. Check that `cp_switches` (packets queued, including the probe) increases across clients while `vm_drains` stays flat. Compare submit time per job and the display fence metrics above against the mode-1 baseline.

## CPU cache maintenance

The GPU maps its own memory non-cacheable, so it sees what DRAM holds. User BOs are write-combined for the CPU. The GPU context's eleven kernel buffers (SQE, rings, memptrs, preemption records, 8548 KiB) are declared synchronized (`NativeAdrenoMemory::declareSynchronized`): their users write them through a non-cacheable view or clean what they stored, so a map, an unmap and a submission leave them alone. The first 8 submissions and every 1024th compare the head of each buffer as a CPU cache and DRAM hold it; a dirty line ends that trust and the buffers are cleaned at every submission again. A submission, a completion and the write-combine re-assertion visit only the mappings they have work for. `gpu-maint-all=1` visits every mapping and maintains the synchronized buffers like any other memory, for a comparison. Counters: `native_adreno_maint_kind` (maintenance at submissions by kind of mapping), `native_adreno_maint_walk` (mappings visited), `native_adreno_sync_audit`, `native_adreno_sync_skips`, `native_adreno_submit_us` (a submission's time by phase). The submission log reads the first IB's words only with `diag=1`.

## System BO allocation preflight

The native IOUserClient preflight reads the connection's BO size limit and physical address width from immutable copies published at mount. The subsequent dispatch still checks the live client and adopts prepared pages under the driver lock. An allocation that races close returns unused prepared pages through the existing finish callback.

## Memory accounting

`native_adreno_bo_owners` and `native_adreno_bo_sizes` count the system BOs by allocating process and by size. `native_adreno_import_memory` and `native_adreno_import_owners` count the imported memory the driver keeps wired, in all and by importing process. `native_adreno_view_owners` counts the BO views each process maps; the VM bills a view to the mapping task by its size.

## Pool of DRAM outside the kernel's

A board whose kernel manages only a window of its DRAM registers the free runs outside that window with `native_adreno_pool_add(physical, bytes)`: whole pages, entirely outside `[gPhysBase, gPhysBase+gPhysSize)`, from any thread once IOKit runs, before or after the driver starts. A write-combined system BO then takes its pages from the pool instead of wiring the window's memory: one run that fits best, else the longest runs first, at most sixteen runs up to 1 MiB and one a 64 KiB above. Whatever the pool does not serve takes the descriptor path: no range, a BO that is not write-combined, a request above the client's physical address limit, not enough free pages, or free pages too scattered.

The kernel has no `vm_page` and no cacheable mapping for these pages. Each range has one write-combined kernel mapping; every page is zero-filled through it before a BO gets it. A pool BO has no descriptor, is never cleaned or audited, and its client view maps its physical runs write-combined. The BO and each client view hold the pages; an import of a range that maps pool pages is refused. Pages a client had a view of do not return to the pool, because a copy of that mapping made in the VM cannot be seen or revoked; `gpu-pool=2` returns them after dropping their cache lines. `gpu-pool=0` turns the pool off.

Counters: `native_adreno_pool_state` (ranges, KiB total, free and lowest free, grants alive and their KiB, served, freed, retired and their KiB, the boot argument, refused registrations), `native_adreno_pool_fallbacks` (by reason), `native_adreno_pool_zero` (zero-fill and cache-pass time and KiB).

## Frame diagnostics

`gpu-trace=1` enables the kernel GPU ring: submission, retirement, display arrival, display fence and latch, build identity, and the render server's render, encode and completion thread identities, 65536 records. Repeated pending display queries are coalesced. See [GPU frame diagnostics](https://unixnu.com/porting/gpu-diagnostics) for fields and decoding.

`native_adreno_stall_ring` holds, with each stall snapshot, the ring of the waited fence, the ring the CP runs, a switch in flight and the unfinished jobs of each ring.

The hang check takes a CP snapshot before recovery and retains it until the next hang. `native_adreno_stall_hang` identifies that hang. For a fault with a zero upper address word, `native_adreno_stall_fault` searches the job's IB1s and up to 512 referenced IB2s for the low word and a nearby base followed by zero. Matches are diagnostic candidates, not decoded address operands. Each new snapshot clears the previous search.

The switch watchdog counts each timed-out switch once. A failed register read during the timeout snapshot leaves the ring available to the recovery path.

The first 16 submission refusals are retained in `native_adreno_submit_rejections` and Uke GPU trace event 73. Records identify the validation stage, IB index, native status and requested or mapped ranges. Busy ring retries are excluded. The first 16 hangs also record the pre-reset CP state, SMMU status and recovery result. With `gpu-trace=1` or `gpu-trace=2`, these records are retained in the trace metadata.

`NativeGpuPerfCounters.h` defines the opt-in 19-counter A7XX BR plan used by sheng diagnostics. Capture records selector readback, unstable 64-bit reads, reset masks and preemption epochs. The host check verifies the register plan against pinned Mesa XML.


Recovery transitions retain a concise kernel-log record with the hung fence, restart result, replay/guilty flags, preemption recovery words and latched SMMU fault. An explicit NUL on the existing plugin marker text also persists bounded refusal summaries before the client exits. Request structures, recovery behavior and scheduling are unchanged; frame/pixel capture stays opt-in.


## Uke iPadOS 27 acceptance (2026-11-03)

The gen7_11_0/0x43030b00 port is part of the user-accepted uke 24A446 GPU baseline `90B6BC701210D9DB`: prior boot, icons/widgets, Settings and Dock UI-restart symptoms are reported resolved. Per-process VM, mode-2 dual-ring preemption, FIFO/priority and recovery remain enabled. This report does not independently quantify frame times, concurrent-client stress or repeated reboot cache reuse.


## Optional native-XNU page preparation (2026-11-04 candidate)

A matching native-XNU call adapter can invoke `native_adreno_prepare_external` before taking IOUserClient's mapping-exclusion lock and pass its private context to the unchanged locked dispatch. Only eligible system BoAlloc pages are prepared; the core rechecks liveness/limits before adoption. Unadopted pages and the faultable allocation diagnostic stack walk are cleaned up through `native_adreno_finish_external` after leaving that lock. An active IPC pin spans prepare/dispatch/cleanup. Default IOKit locking, map/unmap/close and request ABI stay enabled; without the adapter the original path remains. Allocation trace flag16 identifies preflight.

This addresses uke's measured114ms map lock-wait mechanism in a host-checked, built candidate; hardware gains and120Hz are not qualified. Workspace evidence: docs/status/gpu-prepare-outside-iokit-2026-11-04.md and uke-port/fixes/2026-11-04-gpu-prepare-outside-iokit/.


The native preflight adapter is runtime-gated: `native_adreno_preflight_ready` stays0 until GPU publication initializes its classes, lock and context, then becomes1 with release/acquire ordering. Before readiness, the XNU wrapper does not enter its new IPC pin and the driver does not cast unrelated early-boot clients. `native_adreno_preflight_entries` records actual entry; preflight/adoption/lifecycle behavior stays intact. Uke DACD0576367904C3 is built and flashed for hardware verification; the complete cause of the earlier SystemOS timeout and120Hz gains remain unqualified.


The same runtime-gated private preflight context also handles nonzero-timeout WaitFence calls outside IOUserClient's mapping-exclusion lock. Existing fence validation, timeout, retirement and recovery execute unchanged; the locked consumer rechecks request/client/liveness and returns the actual result once. Successful close is published with release ordering and observed by the waiting loop. Zero-timeout polls remain on the original path. The board export can report native_adreno_wait_preflight calls/elapsed/max/non-success (including timeout). This targets the DACD hardware trace of WaitSemaphores holding a reader while CPU mapping waits61ms; the next candidate's hardware benefit remains unqualified.

Both preflight allocations explicitly assign `NativeAdrenoPreparedAlloc{}` after `IONew`. IOKit allocation does not invoke C++ member initializers: zero-filled storage alone leaves `method` at0 instead of BoAlloc2. The wait-version hardware trace confirmed all58 large allocations fell back inside the original lock (flags11), including162ms of mapping exclusion. The corrected host check uses raw zero-filled allocation and rejects that fallback; the old implementation fails this control. The four-minute UI freeze remains unqualified until device verification.

With sheng-diag enabled, the first eight detected hangs save CP registers before restart, plus separately labeled prior stall/IB/switch buffers to the kernel log. diagnosticState reports read failure without poisoning a ring; the existing stallState failure behavior remains. Recovery, submission, timeouts and normal-frame sampling are unchanged. This observation candidate targets the measured post-lock-fix GPU recoveries; it is not a latency fix.

The lightweight execution-counter variant uses `sheng-gpu-trace=2` with `sheng-diag=2`. Events 66–68 carry 21 BR counter values and the window validity fields without inserting per-pass GPU timestamp packets.

The expanded lightweight variant adds ten BR SP counters in slots7..16 through
RBBM_PERFCTR_SP: UCHE/RB backpressure, wave context/wait and long/short sync,
local-memory instructions, FS half ALU and EFU working. Event69 appends them
with the explicit BR scope marker0x4252001f; events66–68 and the original21 values stay unchanged.
The decoder accepts both captures and rejects windows crossing counter plans.
Sampling remains about32ms with the existing reset/preemption/vote validity
checks; no per-pass GPU timestamps are added. This is diagnostic classification,
not a measured performance fix.

The old marker31 used SP24..33, which a7xx_perfcntrs.json assigns to BV.
It is decoded as bv_legacy and excluded from BR attribution. Entirely flat
extra counters during shader activity fail the new activity check. XML address
existence and selector readback alone never establish the pipeline scope.

## Uke upstream synchronization (2026-11-11 candidate)

The Uke integration merges upstream through 9d99240, retaining the A732 board
profile, runtime-gated IOKit preflight and BR trace mode 2. Pool grants participate
in preflight ownership and cleanup through `NativeAdrenoSystemPages::held()`;
the physical output-width admission applies before pool preparation. Allocation
trace flag16 retains its Uke preflight meaning, with flag32 recording a pool grant.
Completion-pass fence wakeups, ring switching, synchronized-buffer maintenance,
mailbox sleep and owner/view counters follow upstream. Build and hardware results
are recorded separately in the workspace's CPU/GPU synchronization report.

When a failed ring switch strands work that never executed, recovery resets the completion fence to the predecessor of the oldest outstanding job and replays that job. A task blamed for an actual execution hang follows the existing skip policy. The submission regression checks the emitted replay and keeps the stranded job pending until its fence completes.

## Continuous diagnostic readers

`native_gpu_trace_since` copies a bounded batch using an independent sequence cursor and nonblocking slot reads. It counts overwritten and busy records, leaves the ordinary snapshot unchanged, and performs no allocation, device I/O or GPU lock acquisition. Uke uses it from its independent FUA flight-journal writer. This is a recording interface; rendering and recovery policy are unchanged.
