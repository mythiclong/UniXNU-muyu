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
    harness = r'''
#include <cassert>
#include <cstdint>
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
''' + handler + r'''
int main() {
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
}
'''
    irq_test = Path(tmp) / 'gpu-irq'
    subprocess.run(['c++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-O1', '-fsanitize=address,undefined',
                    '-xc++', '-', '-o', str(irq_test)], input=harness, text=True, check=True)
    subprocess.run([str(irq_test)], check=True)
    print('PASS: GPU IRQ acknowledgement, publication gate, forwarding, sustained use and storm masking')

    policy = probe[probe.index('        const bool producerPending ='):probe.index('        if (want != cur) {')]
    harness = r'''
#include <cassert>
#include <cstdint>
static bool gGpuIrqPublished;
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
    const bool lightActive = false, clientRecent = false, spanActive = false;
    const unsigned activeFloorCfg = 3, floor = 3, kGpuTop = 11, cur = 3, hold = 0;
    const uint32_t kGpuMHz[12] = {};
    const uint64_t sumBusy = 0, sumNs = 4000000, need = 0, peak = 0, runNs = 0;
    const uint64_t t = 500000000, idleNs = 400000000, wakeAbs = 50000000, boostAbs = 0;
    uint64_t idleSince = 0, wakeEnd = 0, touchEnd = 0;
    unsigned down = 0, touches = 0, thermalCaps = 0;
    bool idle = true, thermalCooling = false;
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
}
'''
    dcvs_test = Path(tmp) / 'gpu-dcvs'
    subprocess.run(['c++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-O1', '-fsanitize=address,undefined',
                    '-xc++', '-', '-o', str(dcvs_test)], input=harness, text=True, check=True)
    subprocess.run([str(dcvs_test)], check=True)
    print('PASS: pending producer boost, publication, expiry, idle, thermal ramp and cap')
