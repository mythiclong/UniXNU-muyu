#!/usr/bin/env python3
"""Host test for the gated GPU power observation sequence (kits/uke/GpuPowerBoard.h) over a software register peer.

Run without the cross-compiler on PATH. A model test; nothing here touches hardware.
"""
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kits/uke'
if not KIT.is_dir():
    # The device repository keeps the package as package/; the build tree
    # links it as kits/<kit>.
    KIT = ROOT / 'package'
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / 'gpb'
    subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O1', '-fsanitize=address,undefined',
                    '-I', str(KIT), str(KIT / 'GpuPowerBoardTests.c'), '-o', str(exe)], check=True)
    print(subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.strip())

    probe = (KIT / 'GpuPowerProbe.cpp').read_text()
    handler = probe[probe.index('volatile uint32_t gIrqCount,'):probe.index('bool cpFence(')]
    publish = (ROOT / 'drivers/Adreno740/NativeAdrenoPublish.cpp').read_text()
    aperture = probe[probe.index('void configureCpAperture('):probe.index('// ARM_SMCCC_CALL_VAL(STD')]
    table_mode = publish[publish.index('static unsigned tableMode()'):publish.index("/* The fence waiters' wake path")]
    harness = r'''
#include <cassert>
#include <cstdint>
static uint32_t native_adreno_cp_aperture[4];
static unsigned modeArg;
static void PE_parse_boot_argn(const char *, unsigned *value, int) { if (modeArg) *value = modeArg; }
struct ScmRes { int64_t x0; uint64_t x1; };
static ScmRes info, mp;
static unsigned calls;
static void IOLog(const char *, ...) {}
static ScmRes sm7675_scm_call(uint32_t svc, uint32_t cmd, uint32_t args, uint64_t a, uint64_t b, uint64_t c, uint64_t d) {
    const uint32_t fn = 0x42000000 | (svc << 8) | cmd;
    if (++calls == 1) {
        assert(fn == 0x42000601 && args == 1 && a == 0x02000c1b && !b && !c && !d);
        return info;
    }
    assert(calls == 2 && fn == 0x42000c1b && args == 4 && a == 0xffff0000u);
    assert(b == 0xffffffffu && c == b && d == b);
    return mp;
}
''' + aperture + table_mode + r'''
enum { A740_RBBM_INT_0_STATUS, A740_RBBM_INT_CLEAR_CMD, A740_RBBM_INT_0_MASK };
static uint32_t pending, forwarded, masks;
static uint64_t ticks;
static uint64_t mach_absolute_time() { return ticks; }
static uint32_t gpuRd(unsigned reg) { assert(reg == A740_RBBM_INT_0_STATUS); return pending; }
static void gpuWr(unsigned reg, uint32_t value) {
    if (reg == A740_RBBM_INT_CLEAR_CMD) {
        assert(value && pending == value);
        pending = 0;
    } else {
        assert(reg == A740_RBBM_INT_0_MASK && !value);
        ++masks;
    }
}
static void (*native_adreno_gpu_interrupt)(uint32_t) = [](uint32_t status) {
    assert(!pending && status == ((1u << 20) | (1u << 8)));
    ++forwarded;
};
using event_t = void *;
enum { THREAD_UNINT, THREAD_WAITING, THREAD_AWAKENED, THREAD_TIMED_OUT, THREAD_CONTINUE_NULL };
static uint64_t native_gpu_vm_wait[3];
static bool masked, in_irq, race, lost, refuse;
static unsigned polls, wakes, cleared;
static event_t waiting;
static bool ml_at_interrupt_context() { return in_irq; }
static bool ml_get_interrupts_enabled() { return !masked; }
static uint64_t ringNow(void *) { return ticks; }
static int ringIdle(void *) { ++polls; return 0; }
static void clock_interval_to_deadline(unsigned n, unsigned scale, uint64_t *out) {
    assert(n * scale == 1000000); *out = ticks + 1000;
}
static void gpuIrq(void *);
static void fenceIrq() { pending = 1u << 20; gpuIrq(nullptr); assert(!pending); }
static int assert_wait_deadline(event_t ev, int how, uint64_t deadline) {
    assert(!waiting && how == THREAD_UNINT && deadline == ticks + 1000);
    if (refuse) return THREAD_TIMED_OUT;
    waiting = ev;
    if (race) fenceIrq();
    return THREAD_WAITING;
}
static int current_thread() { return 1; }
static void clear_wait(int who, int result) {
    assert(waiting && who == 1 && result == THREAD_AWAKENED); waiting = nullptr; ++cleared;
}
static void thread_wakeup(event_t ev) { assert(!pending && waiting == ev); waiting = nullptr; ++wakes; }
static int thread_block(int continuation) {
    assert(waiting && continuation == THREAD_CONTINUE_NULL);
    if (lost) { ticks += 1000; waiting = nullptr; return THREAD_TIMED_OUT; }
    pending = 1u << 8; gpuIrq(nullptr); assert(waiting);
    ticks += 130; fenceIrq(); assert(!waiting);
    return THREAD_AWAKENED;
}
''' + handler + r'''
int main() {
    modeArg = 2;
    assert(tableMode() == 1);
    native_adreno_cp_aperture[0] = 0x80000001u; assert(tableMode() == 1);
    native_adreno_cp_aperture[0] = 1; native_adreno_cp_aperture[1] = 1; assert(tableMode() == 1);
    native_adreno_cp_aperture[1] = 0; assert(tableMode() == 2);
    modeArg = 1; assert(tableMode() == 1);
    modeArg = 0; assert(tableMode() == 2);
    auto check = [](unsigned arg, ScmRes query, int64_t status, unsigned count, unsigned mode) {
        modeArg = arg; info = query; mp = {status, 0x1234}; calls = 0;
        configureCpAperture(0x43030b00, native_adreno_cp_aperture);
        assert(calls == count && tableMode() == mode);
        assert(native_adreno_cp_aperture[0] == (count == 2));
        if (count == 2 && status == int32_t(status)) assert(int32_t(native_adreno_cp_aperture[1]) == status);
    };
    check(0, {0, 1}, 0, 2, 2);
    check(1, {0, 1}, 0, 0, 1);
    check(2, {0, 0}, 0, 1, 1);
    check(2, {-1, 1}, 0, 1, 1);
    check(2, {0, 2}, 0, 1, 1);
    check(2, {0, 1}, -12, 2, 1);
    check(0, {0, 1}, 2, 2, 1);
    check(0, {0, 1}, 1ll << 32, 2, 1);
    check(2, {0, 1}, 0, 2, 2);
    calls = 0;
    configureCpAperture(0x43050a01, native_adreno_cp_aperture);
    assert(!calls && tableMode() == 1);
    gIrqWindowTicks = 24000000;
    pending = 1u << 20;
    gpuIrq(nullptr);
    assert(!pending && !forwarded);
    gGpuIrqPublished = true;
    gpuIrq(nullptr);
    assert(!forwarded);
    for (unsigned event = 0; event < 120000; ++event) {
        ticks += 24000;
        pending = (1u << 20) | (1u << 8);
        gpuIrq(nullptr);
    }
    assert(!masks && forwarded == 120000 && gIrqCount == 120002);
    ticks += gIrqWindowTicks;
    native_adreno_gpu_interrupt = nullptr;
    pending = 1u << 20;
    gpuIrq(nullptr);
    assert(!pending && forwarded == 120000);
    for (unsigned event = 1; event < 100000; ++event) gpuIrq(nullptr);
    assert(!masks);
    gpuIrq(nullptr);
    assert(masks == 1);
    ticks += gIrqWindowTicks;
    gGpuIrqPublished = false;
    assert(!vmDrainIdle(nullptr) && polls == 1);
    gGpuIrqPublished = true; masked = true;
    assert(!vmDrainIdle(nullptr) && polls == 2);
    masked = false; in_irq = true;
    assert(!vmDrainIdle(nullptr) && polls == 3);
    in_irq = false; fenceIrq();
    assert(!vmDrainIdle(nullptr) && !native_gpu_vm_wait[0] && !waiting);
    race = true;
    assert(!vmDrainIdle(nullptr) && !waiting && cleared == 1 && !wakes);
    race = false;
    assert(!vmDrainIdle(nullptr) && wakes == 1 && !waiting);
    lost = true;
    assert(!vmDrainIdle(nullptr) && wakes == 1 && !waiting);
    assert(native_gpu_vm_wait[0] == 2 && native_gpu_vm_wait[1] == 1 && native_gpu_vm_wait[2] == 1130);
    refuse = true;
    assert(!vmDrainIdle(nullptr) && polls == 4 && !waiting && gDrainEvent == DrainIdle);
}
'''
    irq_test = Path(tmp) / 'gpu-irq'
    subprocess.run(['c++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-O1', '-fsanitize=address,undefined',
                    '-xc++', '-', '-o', str(irq_test)], input=harness, text=True, check=True)
    subprocess.run([str(irq_test)], check=True)
    print('PASS: GPU IRQ acknowledgement, publication gate, forwarding, sustained use and storm masking')
    print('PASS: SM8635 SiP arguments, TTBR aperture gate, direct drain wake, early/lost IRQ, registration race and polling fallback')

    hooks = probe[probe.index('static int gDcvsWakeEvent'):probe.index('extern "C" void sheng_display_standby_notify')]
    wake_level = probe[probe.index('        __atomic_store_n(&gDcvsSubmitWakeLevel'):].splitlines()[0]
    policy = probe[probe.index('        const uint64_t clientHint ='):probe.index('        if (want != cur) {')]
    harness = r'''
#include <cassert>
#include <cstdint>
static bool gGpuIrqPublished;
using event_t = void *;
static unsigned wakes;
static uint64_t ticks = 500000000;
static uint64_t mach_absolute_time() { return ticks; }
static void thread_wakeup(event_t) { ++wakes; }
''' + hooks + r'''
static void sleepAtFloor(bool idle) {
    const unsigned kGpuTop = 11, activeFloorCfg = 3;
    gDcvsCurLevel = 3;
''' + wake_level + r'''
    gDcvsWakeState = DcvsRunning;
    dcvsArmWake();
}
static struct {
    bool pending;
    unsigned checks;
    bool checkDisplayWatchLockFree() { ++checks; return pending; }
} gSubmit;
static int32_t temperature[5];
static int32_t (*thermal)[5] = &temperature;
#define native_thermal_now (*thermal)
static uint32_t native_gpu_dcvs_windows[8], native_gpu_dcvs[15];
static unsigned gpuLevelFor(uint64_t mhz) { return mhz ? 5 : 1; }
static void absolutetime_to_nanoseconds(uint64_t ticks, uint64_t *out) { *out = ticks; }
static unsigned sample(uint64_t dispAgeNs, int32_t temp, bool active = false) {
    temperature[4] = temp;
    const bool spanActive = false;
    const unsigned activeFloorCfg = 3, floor = 3, kGpuTop = 11, cur = 3, hold = 0;
    const uint32_t kGpuMHz[12] = {};
    const uint64_t sumBusy = 0, sumNs = 4000000, need = 0, peak = 0, runNs = 0;
    const uint64_t t = ticks, idleNs = 400000000, wakeAbs = 50000000, boostAbs = 0;
    uint64_t idleSince = 0, wakeEnd = 0, touchEnd = 0;
    unsigned down = 0, touches = 0, thermalCaps = 0;
    bool idle = true;
    static bool thermalCooling = false;
    const int32_t maxMc = 95000, hystMc = 5000;
    auto hidActivity = []() { return 0u; };
''' + policy + r'''
    if (producerPending) assert(!idle && idleSince == t && reason == 1);
    assert(want <= effTop && thermalCaps == unsigned(displayBound && effTop < kGpuTop));
    return want;
}
int main() {
    gSubmit.pending = true;
    assert(sample(0, 44900) == 3 && !gSubmit.checks);
    gGpuIrqPublished = true;
    assert(sample(32000001, 44900) == 3 && !gSubmit.checks);
    assert(sample(4000000, 44900) == 11 && gSubmit.checks == 1);
    assert(sample(16000000, 92500) == 7);
    assert(sample(32000000, 96000) == 4);
    gSubmit.pending = false;
    assert(sample(4000000, 44900) == 3);
    assert(sample(100000000, 44900, true) == 11);
    sleepAtFloor(true);
    sheng_sched_note_gpu_client_thread();
    assert(wakes == 1 && sample(UINT64_MAX, 43700) == 5);
    sleepAtFloor(false);
    sheng_sched_note_gpu_client_thread();
    assert(wakes == 1);
    sheng_gpu_note_compositor_submit();
    sheng_gpu_note_display_wait();
    assert(wakes == 2 && gDcvsEarlyWakes == 2);
    assert(sample(UINT64_MAX, 43700) == 11);
    assert(sample(UINT64_MAX, 96000) == 4);
    assert(sample(UINT64_MAX, 91000) == 4); // still cooling
    assert(sample(UINT64_MAX, 90000) == 11);
    ticks += 16000000;
    assert(sample(UINT64_MAX, 43700) == 11);
    ++ticks;
    assert(sample(UINT64_MAX, 43700) == 5);
    ticks += 64000000;
    assert(sample(UINT64_MAX, 43700) == 3);
    sheng_gpu_note_compositor_submit();
    assert(sample(UINT64_MAX, 43700) == 5);
    gDcvsCurLevel = 11; gDcvsWakeState = DcvsWaiting;
    sheng_gpu_note_display_wait();
    assert(native_gpu_display_dcvs[0] == 1 && wakes == 2);
    gDcvsCurLevel = 3; gDcvsWakeState = DcvsRunning;
    sheng_gpu_note_compositor_submit();
    assert(wakes == 2 && gDcvsWakeState == DcvsSignaled);
    dcvsArmWake();
    assert(wakes == 3 && gDcvsWakeState == DcvsSignaled);
}
'''
    dcvs_test = Path(tmp) / 'gpu-dcvs'
    subprocess.run(['c++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-O1', '-fsanitize=address,undefined',
                    '-xc++', '-', '-o', str(dcvs_test)], input=harness, text=True, check=True)
    subprocess.run([str(dcvs_test)], check=True)
    print('PASS: client idle wake, paired compositor ramp, producer pending, expiry, thermal ramp and hysteresis')
