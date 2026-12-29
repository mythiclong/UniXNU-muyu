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
#include <initializer_list>
using cpumap_t = uint64_t;
using thread_t = struct Thread *;
struct Pset {
    cpumap_t cpu_state_map[1], recommended, perfcontrol_cpu_migration_bitmask;
    thread_t rt_runq = nullptr;
} ps;
using processor_set_t = Pset *;
struct Runq { int count, highq; thread_t head; };
using run_queue_t = Runq *;
struct Cpu {
    int cpu_id, state; bool is_recommended; processor_set_t processor_set;
    Runq runq = {};
    bool first_timeslice = true;
} cpus[8];
using processor_t = Cpu *;
processor_t processor_array[8];
using ast_t = unsigned;
constexpr ast_t AST_QUANTUM = 2, AST_PREEMPT = 1;
constexpr int TH_RUN = 1, TH_WAIT = 2, TH_IDLE = 4, TH_SUSP = 8, TH_TERMINATE = 16;
struct Thread {
    int base_pri, sched_pri; processor_t bound_processor;
    int state = TH_RUN;
    processor_t chosen_processor = nullptr;
    uint64_t last_made_runnable_time = 0;
} th;
constexpr thread_t THREAD_NULL = nullptr;
constexpr int PROCESSOR_RUNNING = 1, PROCESSOR_DISPATCHING = 2;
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
constexpr uint64_t expecting_ipi_wfe_timeout_mt = 60;
uint64_t now;
uint64_t mach_absolute_time() { return now; }
using sched_ipi_type_t = int;
constexpr int SCHED_IPI_NONE = 0, SCHED_IPI_IDLE = 1, SCHED_IPI_EVENT_REBALANCE = 5, SCHED_HEADQ = 1;
void pset_assert_locked(processor_set_t p) { assert(p == &ps); }
sched_ipi_type_t sched_ipi_action(processor_t dst, thread_t t, int event) {
    assert(!t && event == SCHED_IPI_EVENT_REBALANCE && dst->state == PROCESSOR_IDLE);
    assert(dst->cpu_id >= 3 && bit_test(ps.recommended & ps.cpu_state_map[0], dst->cpu_id));
    bit_clear(ps.cpu_state_map[0], dst->cpu_id);
    dst->state = PROCESSOR_DISPATCHING;
    return SCHED_IPI_IDLE;
}
thread_t run_queue_dequeue(run_queue_t q, int options) {
    assert(options == SCHED_HEADQ && q->count == 1 && q->head);
    q->count--;
    return q->head;
}
int bootArg;
bool PE_parse_boot_argn(const char *name, int *value, size_t size) {
    assert(!strcmp(name, "edge-prime-cpu") && size == sizeof(int));
    *value = bootArg;
    return bootArg >= 0;
}
void boot(int arg) {
    bootArg = arg;
''' + section(added, 'int prime_cpu', '#endif') + '}\n' + section(
    added, 'static inline bool\nmuyu_fast_thread', '#endif') + r'''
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
// Run the actual pre-removal guard with a one-element shared queue.
thread_t dequeue(processor_t processor, thread_t &head, processor_t *muyu_target) {
    thread_t highest_thread = head;
''' + section(added, 'if (muyu_target && (*muyu_target =', '#endif') + r'''
    head = nullptr;
    return highest_thread;
}
// Exercise thread_select's separate RT path, including its exit before the
// nonempty-queue retry. XNU's actual deadline ordering stays in sched_rt.c.
int rt_runq_count(processor_set_t p) { return p->rt_runq != nullptr; }
thread_t rt_runq_first(thread_t *q) { assert(*q); return *q; }
void rt_clear_pending_spill(processor_t cpu, int reason) {
    assert(cpu->cpu_id < 3 && reason == 5);
}
thread_t dequeueRT(processor_t processor, processor_t &muyu_target) {
    auto pset = processor->processor_set;
    int cpu_id = processor->cpu_id;
    thread_t winner = pset->rt_runq;
''' + section(added, 'if (muyu_prefer_fast_idle && cpu_id < 3 && rt_runq_count', '#endif') + r'''
    pset->rt_runq = nullptr;
    return winner;
muyu_deferred:
    return nullptr;
}
void testDispatch() {
    rtBlocked = -1;
    boot(7);
    for (int i = 0; i < 8; ++i) cpus[i] = {i, PROCESSOR_IDLE, true, &ps};
    unsigned cases = 0;
    Thread workloads[] = {{79,79,nullptr}, {31,3,nullptr}, {4,97,nullptr},
                          {20,79,nullptr}, {4,4,nullptr}, {79,79,cpus}, {97,97,cpus}};
    for (unsigned idle = 0; idle < 256; idle += 8) {
        for (unsigned rec = 0; rec < 256; rec += 8) {
            ps = {{idle}, rec | 7, 0};
            for (auto &cpu : cpus) {
                for (auto &t : workloads) {
                    unsigned pool = idle & rec;
                    bool fast = !t.bound_processor && (t.base_pri > 20 || t.sched_pri >= 97);
                    bool defer = fast && cpu.cpu_id < 3 && pool;
                    processor_t expected = defer ? cpus + ((pool & 128) ? 7 : __builtin_ctz(pool)) : nullptr;
                    thread_t head = &t;
                    processor_t target = nullptr;
                    assert(dequeue(&cpu, head, &target) == (defer ? nullptr : &t));
                    assert(head == (defer ? &t : nullptr) && target == expected);
                    if (t.sched_pri >= BASEPRI_RTQUEUES) {
                        ps.rt_runq = &t;
                        target = nullptr;
                        assert(dequeueRT(&cpu, target) == (defer ? nullptr : &t));
                        assert(ps.rt_runq == (defer ? &t : nullptr) && target == expected);
                    }
                    assert(muyu_avoid_processor(&cpu, &t, AST_QUANTUM | AST_PREEMPT) == defer);
                    assert(!muyu_avoid_processor(&cpu, &t, AST_PREEMPT));
                    ++cases;
                }
            }
        }
    }
    printf("PASS %u dequeue and quantum cases including 16384 RT branch checks\n", cases);
    Thread ws = {79,79,nullptr}, bg = {20,20,nullptr}, bound = {40,40,cpus};
    ps = {{7}, 255, 0};
    assert(!muyu_avoid_processor(cpus, &ws, AST_QUANTUM));
    ps.cpu_state_map[0] |= 128;
    assert(muyu_avoid_processor(cpus, &ws, AST_QUANTUM));
    ps.recommended &= ~128u; // Capacity withdrawn between csw_check and selection.
    assert(!muyu_avoid_processor(cpus, &ws, AST_QUANTUM));
    assert(!muyu_defer_target(cpus, &ws));
    ps.recommended = 255;
    for (int flag : {TH_IDLE, TH_WAIT, TH_SUSP, TH_TERMINATE}) {
        ws.state = TH_RUN | flag;
        assert(!muyu_avoid_processor(cpus, &ws, AST_QUANTUM));
    }
    ws.state = TH_RUN;
    ws.chosen_processor = muyu_fast_idle_processor(&ps, cpus, &ws);
    assert(ws.chosen_processor == cpus + 7);
    sched_ipi_type_t ipi = SCHED_IPI_NONE;
    assert(!muyu_local_thread(cpus, nullptr, ws.chosen_processor, &ipi));
    assert(ipi == SCHED_IPI_IDLE && cpus[7].state == PROCESSOR_DISPATCHING);
    ipi = SCHED_IPI_NONE;
    assert(muyu_defer_target(cpus, &ws) == cpus + 7);
    assert(muyu_local_thread(cpus, &bg, cpus + 7, &ipi) == &bg && !ipi);
    cpus[0].runq = {1,40,&bound};
    assert(muyu_local_thread(cpus, &bg, cpus + 7, &ipi) == &bound && !ipi);
    assert(!cpus[0].runq.count);
    ps.recommended = 127;
    assert(!muyu_defer_target(cpus, &ws));
    ps.recommended = 255;
    now = expecting_ipi_wfe_timeout_mt;
    assert(!muyu_defer_target(cpus, &ws));
    now = 0;
    cpus[7].state = PROCESSOR_RUNNING;
    assert(!muyu_defer_target(cpus, &ws));
    assert(!muyu_avoid_processor(cpus + 7, &ws, AST_QUANTUM));
    ps.cpu_state_map[0] = 0x78;
    ps.perfcontrol_cpu_migration_bitmask = 0x38;
    assert(muyu_defer_target(cpus, &ws) == cpus + 6);
    rtBlocked = 6;
    assert(!muyu_defer_target(cpus, &workloads[2]));
    assert(!muyu_avoid_processor(cpus, &workloads[2], AST_QUANTUM));
    rtBlocked = -1;
    for (int arg : {-1,0,6}) {
        boot(arg);
        assert(!muyu_defer_target(cpus, &ws));
        assert(!muyu_avoid_processor(cpus, &ws, AST_QUANTUM));
        processor_t target = nullptr;
        ps.rt_runq = &workloads[2];
        assert(dequeueRT(cpus, target) == &workloads[2] && !target);
        assert(!dequeueRT(cpus, target) && !target);
    }
    puts("PASS capacity changes, local fallback, IPI deduplication, dispatch timeout, RT exclusions and rollback");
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
    testDispatch();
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
                    '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-x', 'c++', '-', '-o', exe],
                   input=program, text=True, check=True)
    subprocess.run([exe], check=True)
