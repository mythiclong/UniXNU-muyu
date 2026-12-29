#!/usr/bin/env python3
"""Exercise the muyu Clutch patch and CPU sysctl formatter on a host with clang++."""
import subprocess
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
patch = (root.parent / 'UniXNU/patches/xnu-12377/muyu-clutch-idle.patch').read_text()
added = '\n'.join(line[1:] for line in patch.splitlines() if line.startswith('+'))
probe = (root / 'package/CpuFreqProbe.cpp').read_text()


def section(source, start, end):
    first = source.index(start)
    return source[first:source.index(end, first)]


program = r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
using cpumap_t = uint64_t;
struct Pset { cpumap_t cpu_state_map[1], recommended, perfcontrol_cpu_migration_bitmask; } ps;
using processor_set_t = Pset *;
struct Cpu { int cpu_id, state; bool is_recommended; processor_set_t processor_set; } cpus[8];
using processor_t = Cpu *;
processor_t processor_array[8];
struct Thread { int base_pri, sched_pri; processor_t bound_processor; } th;
using thread_t = Thread *;
constexpr int PROCESSOR_IDLE = 0, BASEPRI_RTQUEUES = 97, BASEPRI_UTILITY = 20;
constexpr processor_t PROCESSOR_NULL = nullptr;
cpumap_t pset_available_cpumap(processor_set_t p) { return p->recommended; }
bool bit_test(cpumap_t m, int i) { return m & (1ull << i); }
void bit_clear(cpumap_t &m, int i) { m &= ~(1ull << i); }
int lsb_first(cpumap_t m) { return __builtin_ctzll(m); }
int rtBlocked = -1;
bool processor_is_fast_track_candidate_for_realtime_thread(processor_set_t, processor_t p) {
    return p->cpu_id != rtBlocked;
}
bool muyu_prefer_fast_idle;
int bootArg;
bool PE_parse_boot_argn(const char *name, int *value, size_t size) {
    assert(!strcmp(name, "edge-prime-cpu") && size == sizeof(int));
    *value = bootArg;
    return bootArg >= 0;
}
void boot(int arg) {
    bootArg = arg;
''' + section(added, 'int prime_cpu', '#endif') + '}\n' + section(
    added, 'static inline processor_t', '#endif') + r'''
void testPlacement() {
    for (int i = 0; i < 8; i++) {
        cpus[i] = {i, PROCESSOR_IDLE, true, &ps};
        processor_array[i] = &cpus[i];
    }
    th = {31, 3, nullptr}; // Decayed foreground priority.
    boot(7);
    for (unsigned idle = 0; idle < 256; idle++) {
        for (unsigned rec = 0; rec < 256; rec++) {
            ps = {{idle}, rec, 0};
            for (int hint = -1; hint < 8; hint++) {
                const unsigned pool = idle & rec;
                int best = -1;
                for (int i = 6; i >= 3; i--) if (pool & (1u << i)) best = i;
                if (hint >= 3 && (pool & (1u << hint))) best = hint;
                if (pool & 128) best = 7;
                auto got = muyu_fast_idle_processor(&ps, hint < 0 ? nullptr : cpus + hint, &th);
                assert(got == (best < 0 ? nullptr : cpus + best));
            }
        }
    }
    auto pick = [] { return muyu_fast_idle_processor(&ps, cpus, &th); };
    for (int arg = -1; arg <= 8; arg++) {
        boot(arg);
        assert(pick() == (arg == 7 ? cpus + 7 : nullptr));
    }
    boot(7);
    for (int pri = 0; pri <= BASEPRI_UTILITY; pri++) {
        th = {pri, 40, nullptr};
        assert(!pick());
    }
    th = {31, BASEPRI_RTQUEUES, cpus};
    assert(!pick());
    th.bound_processor = nullptr;
    assert(pick() == cpus + 7);
    rtBlocked = 7;
    assert(pick() == cpus + 3);
    cpus[3].state = 1;
    cpus[4].is_recommended = false;
    cpus[5].processor_set = nullptr;
    assert(pick() == cpus + 6);
    ps.perfcontrol_cpu_migration_bitmask = 1u << 6;
    assert(!pick());
    puts("PASS 589824 idle/recommendation/hint combinations, boot gate, QoS, RT, binding and exclusions");
}
constexpr unsigned kCpus = 8;
constexpr uint32_t ''' + section(probe, 'kRegDomainState =', ',') + ';' + section(
    probe, 'constexpr uint32_t kXoKHz', 'constexpr uint32_t kGpllHalfKHz') + section(
    probe, 'uint32_t rd32(', 'void wr32(') + section(probe, 'struct DomainSnapshot', 'struct LutBounds') + r'''
CpuSnapshot gSnapshot;
using IOLock = bool;
IOLock held, *gSnapshotLock;
void IOLockLock(IOLock *p) { assert(!*p); *p = true; }
void IOLockUnlock(IOLock *p) { assert(*p); *p = false; }
volatile uint32_t native_cpufreq_sched_ext[8] = {0,0,0,1593,1593,2,0x7f,5};
''' + section(probe, 'extern "C" int sheng_cpufreq_sched_text', 'extern "C" size_t sheng_cpufreq_snapshot_text') + r'''
int main() {
    testPlacement();
    char buf[384];
    assert(!sheng_cpufreq_sched_text(buf, sizeof(buf)));
    gSnapshotLock = &held;
    gSnapshot.sequence = 42;
    gSnapshot.intervalNs = 4100000;
    gSnapshot.busyValid = 1;
    gSnapshot.domain[1].voteKHz = 2803200;
    gSnapshot.l3.voteKHz = 1593600;
    gSnapshot.memBcm.tier = 2;
    uint32_t regs[1024] = {};
    regs[0x320 / 4] = 19;
    regs[0x20 / 4] = 0xff0049;
    gSnapshot.domain[1].stateKHz = domainStateKHz((uintptr_t)regs);
    regs[0x20 / 4] = 152;
    gSnapshot.domain[2].stateKHz = domainStateKHz((uintptr_t)regs);
    for (int i = 0; i < 8; i++) gSnapshot.cpuBusyPm[i] = i == 7 ? 1000 : i * 100;
    int n = sheng_cpufreq_sched_text(buf, sizeof(buf));
    assert(!held && n == (int)strlen(buf));
    assert(!strcmp(buf, "d0=0MHz d1=2803MHz d2=0MHz l3=1593/1593MHz mem_tier=2 rec_mask=0x7f rec_chg=5"
        " hw0=0MHz hw1=1401MHz hw2=2918MHz seq=42 dt_us=4100 busy_valid=1"
        " c0=0% c1=10% c2=20% c3=30% c4=40% c5=50% c6=60% c7=100%"));
    assert(sheng_cpufreq_sched_text(buf, 8) == n && buf[7] == 0);
    puts("PASS EPSS DOMAIN_STATE vs vote, sample interval, per-CPU percentages, unavailable and short buffers");
}
'''
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / 'test-cpu'
    subprocess.run(['clang++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-O1',
                    '-fsanitize=address,undefined', '-x', 'c++', '-', '-o', exe],
                   input=program, text=True, check=True)
    subprocess.run([exe], check=True)
