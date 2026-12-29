#!/usr/bin/env python3
"""Check production GIC SPI dispatch (INTID 616/240) and shared SM7675 QUP1 GCC voting used by Bluetooth."""
from pathlib import Path
import argparse
import hashlib
import json
import subprocess

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--tree', type=Path, default=root,
                    help='UniXNU or device tree containing drivers/ArmCpu/ArmCpu.cpp')
tree = parser.parse_args().tree.resolve()
cpu = tree / 'drivers/ArmCpu/ArmCpu.cpp'
pkg = root / 'package'
s = cpu.read_text()
a = s[s.index('#define ARMCPU_SPI_SLOTS'):s.index('IOService *ArmCpu::probe')]
b = s[s.index('static IOReturn spiAttachUnlocked'):s.index('extern "C" uint64_t armcpu_spi_count')]
gcc = (pkg / 'Sm7675BtGcc.c').read_text().replace('#include <IOKit/IOLocks.h>', '')
probe = (pkg / 'BluetoothProbe.cpp').read_text()
pads = probe[probe.index('constexpr uint32_t kBtEnableCfg'):probe.index('// Cliffs pinctrl')]
mode = probe[probe.index('static unsigned bluetoothMode()'):probe.index('extern "C" void uke_bluetooth_probe')]
usb = (pkg / 'UkeUsbBoard.cpp').read_text()
vote = usb[usb.index('bool uke_bluetooth_clock_vote'):usb.index('bool uke_usb_reset_controller')]
body = a + b + gcc + pads + mode + vote
body = body.replace('__asm__ volatile ("dsb sy" ::: "memory");', '__atomic_thread_fence(__ATOMIC_SEQ_CST);')
body = body.replace('__asm__ volatile("dsb sy" ::: "memory");', '__atomic_thread_fence(__ATOMIC_SEQ_CST);')

prefix = r'''
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <mutex>
#include <thread>
#include <cstdio>
#include <cstring>
static int shortArg = -1, longArg = -1;
static bool PE_parse_boot_argn(const char *name, unsigned *value, size_t size) {
    assert(size == sizeof(*value));
    assert(!strcmp(name, "bt") || !strcmp(name, "bluetooth"));
    int arg = !strcmp(name, "bt") ? shortArg : longArg;
    if (arg < 0) return false;
    *value = arg;
    return true;
}
struct AppsSmmuLock { AppsSmmuLock() {} };
static void sync() { __atomic_thread_fence(__ATOMIC_SEQ_CST); }
using IOLock = std::mutex;
static IOLock *IOLockAlloc() { return new IOLock; }
static void IOLockFree(IOLock *l) { delete l; }
static void IOLockLock(IOLock *l) { l->lock(); }
static void IOLockUnlock(IOLock *l) { l->unlock(); }
using IOReturn = int;
enum {
    kIOReturnSuccess, kIOReturnNotReady, kIOReturnBadArgument,
    kIOReturnExclusiveAccess, kIOReturnNoResources, kIOReturnTimeout, kIOReturnNotFound
};
static uint32_t memory[0x10000 / 4];
static uintptr_t gDist = reinterpret_cast<uintptr_t>(memory);
static unsigned armcpu_gic_ready = 1;
static uint8_t read8(uintptr_t base, unsigned offset) {
    assert(base == gDist && offset < sizeof(memory));
    return reinterpret_cast<uint8_t *>(memory)[offset];
}
static void write8(uintptr_t base, unsigned offset, uint8_t value) {
    assert(base == gDist && offset < sizeof(memory));
    reinterpret_cast<uint8_t *>(memory)[offset] = value;
}
static uint32_t read32(uintptr_t base, unsigned offset) {
    assert(base == gDist && offset < sizeof(memory));
    return memory[offset / 4];
}
static void write32(uintptr_t base, unsigned offset, uint32_t value) {
    assert(base == gDist && offset < sizeof(memory));
    if (offset >= 0x100 && offset < 0x180) memory[offset / 4] |= value;
    else if (offset >= 0x180 && offset < 0x200) memory[(offset - 0x80) / 4] &= ~value;
    else memory[offset / 4] = value;
}
static uint64_t read64(uintptr_t base, unsigned offset) {
    return read32(base, offset) | (uint64_t(read32(base, offset + 4)) << 32);
}
static void write64(uintptr_t base, unsigned offset, uint64_t value) {
    write32(base, offset, uint32_t(value));
    write32(base, offset + 4, uint32_t(value >> 32));
}
static bool waitClear(uintptr_t base, unsigned reg, uint32_t bits) {
    return !(read32(base, reg) & bits);
}
'''

tests = r'''
static void count(void *p) { ++*static_cast<unsigned *>(p); }
int main() {
    assert(bluetoothMode() == 0);
    longArg = 1;
    assert(bluetoothMode() == 2);
    for (shortArg = 0; shortArg <= 3; ++shortArg)
        assert(bluetoothMode() == (shortArg == 3 ? 0u : unsigned(shortArg)));
    assert(btEnableControl(0x3ff) == 0x3c0);
    assert(btEnableControl(0x8800) == 0x9bc0);
    uint32_t boardVotes = 0x20010;
    assert(uke_bluetooth_clock_vote(&boardVotes, true) && boardVotes == 0x2005f);
    assert(uke_bluetooth_clock_vote(&boardVotes, false) && boardVotes == 0x2001f);
    memory[1] = 31;
    gBootAffinity = 0x100000002ULL;
    unsigned a = 0, b = 0, c = 0, d = 0;
    uint32_t flags = 0;
    uint64_t router = 0;
    /* uke UART10 INTID 616 (exclusive level), TLMM summary INTID 240 (shared level). */
    assert(!armcpu_spi_attach(616, false, count, &a, &flags, &router));
    assert(flags == 0xa003 && router == gBootAffinity);
    assert(!armcpu_spi_share(240, count, &b));
    assert(!armcpu_spi_share(240, count, &c));
    unsigned used = gSpiUsed;
    assert(!armcpu_spi_share(240, count, &c) && gSpiUsed == used);
    assert(spiDispatch(240) && b == 1 && c == 1 && !a);
    assert(spiDispatch(616) && a == 1);
    assert(!spiDispatch(619));
    assert(armcpu_spi_attach(240, false, count, &d, nullptr, nullptr) == kIOReturnExclusiveAccess);
    assert(!armcpu_spi_attach(620, true, count, &d, nullptr, nullptr));
    assert(armcpu_spi_share(620, count, &a) == kIOReturnBadArgument);
    assert(!armcpu_spi_mask(616, true));
    assert(!(memory[(0x100 + (616 / 32) * 4) / 4] & (1u << (616 % 32))));
    assert(!armcpu_spi_mask(616, false));
    assert(memory[(0x100 + (616 / 32) * 4) / 4] & (1u << (616 % 32)));
    assert(armcpu_spi_mask(621, true) == kIOReturnNotFound);
    std::thread first([&] { assert(!armcpu_spi_attach(617, false, count, &a, nullptr, nullptr)); });
    std::thread second([&] { assert(!armcpu_spi_attach(618, false, count, &d, nullptr, nullptr)); });
    first.join();
    second.join();
    assert(gSpiUsed == used + 3);

    /* SM7675 QUP1 vote register 0x52010: SE2 = BIT(6) = 0x40, bus = 0x0f, other wrap1 clients = 0x1e0207b0. */
    uint32_t votes = 0xf;
    assert(sm7675_geni_uart10_vote(&votes, false) && votes == 0xf);
    votes = 0;
    assert(sm7675_geni_uart10_vote(&votes, true) && votes == 0x4f);
    assert(sm7675_geni_uart10_vote(&votes, false) && votes == 0);
    assert(sm7675_geni_uart10_vote(&votes, true));
    assert(sm7675_bt_gcc_update32(&votes, 0, 0x10));
    assert(sm7675_geni_uart10_vote(&votes, false) && votes == 0x1f);
    assert(sm7675_geni_uart10_vote(&votes, true));
    assert(sm7675_bt_gcc_update32(&votes, 0x10, 1u << 17));
    assert(sm7675_geni_uart10_vote(&votes, false) && votes == 0x2000f);
    assert(sm7675_bt_gcc_update32(&votes, 1u << 17, 0));
    assert(sm7675_geni_uart10_vote(&votes, false) && votes == 0);
    uart10_claimed = false;
    votes = 0xf;
    assert(sm7675_geni_uart10_vote(&votes, true) && votes == 0x4f);
    assert(sm7675_geni_uart10_vote(&votes, false) && votes == 0xf);

    delete gSpiRegistrationLock;
    delete bt_gcc_lock;
    puts("PASS: BT modes, BT_EN, IRQ 240/616 dispatch and masking, concurrent registration and QUP1 votes");
}
'''

out = root / 'drivers/QcaBluetooth/out/shared-test'
out.mkdir(parents=True, exist_ok=True)
(out / 'shared.cpp').write_text(prefix + body + tests)
subprocess.run(
    ['clang++', '-std=c++17', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
     '-fsanitize=address,undefined', '-I' + str(pkg), str(out / 'shared.cpp'),
     '-o', str(out / 'shared')],
    check=True,
)
result = subprocess.run([out / 'shared'], text=True, capture_output=True)
(out / 'output.txt').write_text(result.stdout + result.stderr)
if result.returncode:
    raise SystemExit(result.stdout + result.stderr)
(out / 'report.json').write_text(json.dumps(dict(
    passed=True,
    registers_simulated=True,
    hardware_verified=False,
    inputs={
        str(cpu): hashlib.sha256((a + b).encode()).hexdigest(),
        str(pkg / 'Sm7675BtGcc.c'): hashlib.sha256(gcc.encode()).hexdigest(),
        str(pkg / 'BluetoothProbe.cpp'): hashlib.sha256((pads + mode).encode()).hexdigest(),
        str(pkg / 'UkeUsbBoard.cpp'): hashlib.sha256(vote.encode()).hexdigest(),
    },
    output=result.stdout,
), indent=2) + '\n')
print(result.stdout, end='')
