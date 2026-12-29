// Host substitutes for the XNU transport and time source. The functions
// under test are extracted verbatim by run.sh, as in check-wcn-power.py.
#include "UkeAudioDiag.h"
#include "ShengAudioAbi.h"
#include "MuyuAw88261.h"
#include "ShengAudioReach.h"
#include "ShengGpr.h"
#include <cassert>
#include <cstdio>
#include <cstring>
#include <deque>

UkeAudioDiag native_audio_diag;
int32_t native_audio_probe_stats[8];
constexpr bool kMuyu = true;
constexpr unsigned kDmaSlots = 8, kPeriodBytes = 768, kPeriodFrames = 96, kInFlight = 3;
constexpr unsigned kReplySlots = 16, kPort = 0x2001;
constexpr unsigned kRingFrames = 65536;
static int16_t ring[kRingFrames * 2];
alignas(16) static uint8_t buffer[kDmaSlots * kPeriodBytes];
struct State {
    uint8_t *bufferVa = buffer;
    uint64_t dspAddr = 0x1d0000000ULL, next = 0, done = 0;
    uint32_t pendingMask = 0, pending[kDmaSlots] = {}, inFlight = 0, handle = 9;
    bool running = false, writeFailed = false;
    uint32_t dmaToken = 0, token = 0, want = 1, up = 1;
    bool tone = false;
    int16_t *out = ring;
    struct Control { uint64_t out_frames, out_written; uint32_t out_late, state; } *ctl = nullptr;
} gAudio;

static void captured(const ArAnswer &) { assert(false); }
static void cacheClean(const void *p, size_t n) {
    assert(n == kPeriodBytes);
    if (gAudio.running) return;
    for (unsigned i = 0; i < n; ++i) assert(static_cast<const uint8_t *>(p)[i] == 0);
}
enum Mode { Normal, Burst, Error, Timeout, Flood, Rejected, Live, StartFailure, Electrical };
static Mode mode;
static std::deque<ArAnswer> replies;
static uint64_t ticks;
static uint64_t nowMs() { return ++ticks; }
static bool nextAnswer(ArAnswer &a, uint32_t wait) {
    if (mode == Flood) { a = {}; return true; }
    if (mode == Timeout || replies.empty() || (!wait && mode != Burst)) return false;
    a = replies.front(); replies.pop_front(); return true;
}
static uint16_t regs[4][128];
static bool high;
static unsigned stops, starts;
static bool readReg(uint8_t a, uint8_t r, uint16_t &v) {
    assert(high && a >= 0x34 && a <= 0x37);
    v = regs[a-0x34][r];
    if (mode == Electrical && r == Aw88261::SysSt && gAudio.done >= 6) v |= 8;
    return true;
}
static bool writeReg(uint8_t a, uint8_t r, uint16_t v) {
    assert(high);
    if (r == Aw88261::SysCtrl && !(v & Aw88261::HMute)) assert(gAudio.done && gAudio.inFlight);
    if (r != Aw88261::Id) regs[a-0x34][r] = v;
    return true;
}
static void stage(int value) { if (value < 0) native_audio_diag.error = (uint32_t)value; }
static uint64_t framesNow() { return 0; }
constexpr unsigned kRate = 48000;
#define IOLog(...) ((void)0)
static bool sendPkt(const uint8_t *b, uint32_t len) {
    GprPacket p;
    assert(gpr_decode(b, len, &p) == GprOk);
    if (p.opcode != AR_OP_WRITE) {
        ArAnswer a = {};
        a.opcode = GPR_OP_BASIC_RESULT; a.token = p.token; a.result_opcode = p.opcode;
        if (p.opcode == AR_OP_GRAPH_STOP) {
            assert(!high && native_audio_diag.muted == 15 && !native_audio_diag.running);
            ++stops;
        } else if (p.opcode == AR_OP_GRAPH_START) {
            ++starts;
            if (mode == StartFailure && starts == 2) a.status = 0x80001234u;
        } else assert(p.opcode == AR_OP_GRAPH_PREPARE);
        replies.push_back(a);
        return true;
    }
    if (mode == Live && gAudio.done >= 100) gAudio.want = 0;
    if (gAudio.running) gAudio.ctl->out_written = 50000;
    assert(gAudio.inFlight < 3 && p.token / kDmaSlots == native_audio_diag.submitted);
    if (mode == Rejected) return false;
    ArAnswer a = {};
    a.opcode = AR_OP_WRITE_DONE; a.token = p.token;
    memcpy(&a.address, p.payload, 8); memcpy(&a.handle, p.payload + 8, 4);
    assert(a.address == gAudio.dspAddr + (p.token % kDmaSlots) * kPeriodBytes && a.handle == 9);
    if (mode == Normal) {
        auto stale = a; stale.address++; replies.push_back(stale);
        stale = a; stale.handle++; replies.push_back(stale);
        stale = a; stale.token += 8; replies.push_back(stale);
        replies.push_back(a); // duplicate the real completion
    }
    if (mode == Error) a.status = 7;
    replies.push_back(a);
    return true;
}
#include "dma-functions.inc"
static void lifecycle() {
    for (Mode m : {Live, StartFailure, Electrical, Burst, Error, Rejected}) {
        mode = m; ticks = starts = stops = 0; replies.clear(); gAudio = {}; native_audio_diag = {};
        State::Control ctl = {}; gAudio.ctl = &ctl;
        for (auto &reg : regs) { reg[Aw88261::Id] = Aw88261::ChipId; reg[Aw88261::SysSt] = 0x11; }
        Aw88261::Quad amps({readReg,writeReg,[](unsigned,int val){ high = val; },[](unsigned){}});
        bool started = false;
        int rc = streamMuyu(amps, started);
        assert(started && starts == 2);
        if (m == Live) assert(!rc && !native_audio_diag.muted && native_audio_diag.attenuationDb == 24);
        if (m == StartFailure) assert(rc == -17 && native_audio_diag.cmdStatus == 0x80001234u);
        if (m == Electrical) assert(rc == -28 && native_audio_diag.fault);
        if (m == Burst) assert(rc == -24 && native_audio_diag.underruns == 1);
        if (m == Error) assert(rc == -26 && native_audio_diag.writeStatus == 7);
        if (m == Rejected) assert(rc == -25);
        stopEndpoint(amps, started);
        assert(stops == 2 && !gAudio.running && !gAudio.inFlight && !ctl.state && !native_audio_diag.cleanup);
    }
    puts("PASS: DMA-gated unmute, partial graph start, DSP status, fault and starvation shutdown order");
}
int main() {
    lifecycle();
    for (Mode m : {Normal, Burst, Error, Timeout, Flood, Rejected}) {
        mode = m; ticks = 0; replies.clear(); gAudio = {}; native_audio_diag = {};
        memset(buffer, 0x5a, sizeof buffer);
        auto &d = native_audio_diag;
        assert(silentDma() == (m == Normal || m == Burst));
        if (m == Normal || m == Burst) {
            assert(d.completed == 8 && d.submitted == 8 && !gAudio.inFlight);
            assert(d.underruns == (m == Burst ? 2u : 0u));
            for (uint8_t byte : buffer) assert(!byte);
        } else {
            assert(!d.completed && d.submitted == (m == Rejected ? 0u : 3u));
            assert(d.writeStatus == (m == Error ? 7u : 0u));
            assert(d.timeouts == (m == Timeout || m == Flood ? 1u : 0u));
        }
    }
    mode = Burst; gAudio = {}; native_audio_diag = {}; replies.clear();
    State::Control ctl = {0, 65568, 0, 0}; gAudio.ctl = &ctl; gAudio.running = true;
    for (unsigned i = 0; i < kRingFrames; ++i) { ring[2*i] = 100; ring[2*i+1] = -200; }
    assert(submit(682)); // 65472 ... 65567 wraps the stereo ring
    const auto *data = reinterpret_cast<int16_t *>(buffer + 2*kPeriodBytes);
    for (unsigned i = 0; i < 96; ++i) {
        assert(data[4*i] == 100 && data[4*i+1] == -200 && data[4*i+2] == 100 && data[4*i+3] == -200);
    }
    assert(!ring[0] && !ring[1] && !ring[131071]);
    handleAsync(replies.front()); assert(ctl.out_frames == 96 && !gAudio.inFlight);
    puts("PASS: zero DMA, duplicate/stale replies, starvation, WRITE_DONE errors, timeout, flood, send failure");
}
