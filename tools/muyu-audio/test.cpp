#include "MuyuAw88261.h"
#include "UkeAudioDiag.h"
#include "ShengAudioReach.h"
#include "ShengGpr.h"
#include <cassert>
#include <cstdio>
#include <cstring>
#include <initializer_list>

UkeAudioDiag native_audio_diag;
using namespace Aw88261;

static void mathTests() {
    assert(attenuation(90) == 0x3c0 && attenuation(60) == 0x280);
    assert(attenuation(48) == 0x200 && attenuation(36) == 0x180 && attenuation(24) == 0x100);
    assert(attenuation(0) == 0 && attenuation(7) == 72 && attenuation(91) == 0x3c0);
    for (unsigned v = 0; v <= 65535; ++v) {
        assert(masked(4, v) == (v | 0x4103u));
        assert(masked(4, v, true) == ((v | 0x4102u) & ~1u));
        for (bool clk : {false, true}) {
            assert(masked(5, v, clk) == ((v & 0xfc00) | 0x3c0));
            assert(masked(8, v, clk) == (v & 0xffbf));
            assert(masked(I2sCfg1, v, clk) == (v & 0xffbf));
            assert(masked(6, v, clk) == v);
        }
    }
    assert(slope(0xffff, 0xffff) == -1 && slope(0xff00, 0x200) == -512);
    assert(slope(0x155, 0x2aa) == 0 && slope(0x1ff, 0xffff) == 511);
    assert(vcalb(0, 0, 0, 0) == 8192 && vcalb(0, 0, 1, 1) == 8183);
    for (int i = -512; i < 512; ++i) for (int v = -512; v < 512; ++v)
        assert(vcalb(i, 0xffff, 0xffff, v) == 8192LL * (1000+i) / (1000+v));
}

struct Device {
    uint16_t reg[4][128] = {};
    unsigned high = 0, pins = 0, reads = 0, writes = 0, failWrite = 0, failRead = 0;
    bool clock = false, corrupt = false, playback = false;
} dev;
static void init() {
    dev = {};
    native_audio_diag = {};
    for (auto &r : dev.reg) { r[Id] = ChipId; r[SysSt] = 0x11; }
}
static bool readReg(uint8_t a, uint8_t r, uint16_t &v) {
    assert(dev.high == 15);
    if (++dev.reads == dev.failRead) return false;
    v = dev.reg[a - 0x34][r];
    if (dev.corrupt && r == SysCtrl) v &= ~HMute;
    return true;
}
static bool writeReg(uint8_t a, uint8_t r, uint16_t v) {
    assert(dev.high == 15 && dev.reads >= 4 && r <= 0x68);
    if (++dev.writes == dev.failWrite) return false;
    if (r == Id) { assert(v == Reset && !dev.clock); return true; }
    if (r == SysCtrl) {
        if (!dev.playback) assert((v & 0x4102) == 0x4102);
        if (!(v & HMute)) assert((dev.reg[a-0x34][SysCtrl2] & 0x3ff) >= attenuation(24));
        assert((v & 1) || dev.clock);
    }
    if (r == SysCtrl2) assert((v & 0x3ff) >= (dev.playback ? attenuation(24) : 0x3c0));
    if (r == I2sCtrl3 || r == I2sCfg1) assert(!(v & 0x40));
    dev.reg[a - 0x34][r] = v;
    return true;
}
static void pin(unsigned gpio, int value) {
    const unsigned expected[] = {30, 149, 123, 124};
    unsigned i = dev.pins++ % 4;
    assert(gpio == expected[i]);
    if (value) dev.high |= 1u << i;
    else dev.high &= ~(1u << i);
}
static const Bus bus = {readReg, writeReg, pin, [](unsigned) {}};
static void quadTests() {
    auto &d = native_audio_diag;
    for (unsigned ch = 0; ch < 4; ++ch) {
        init(); Quad q(bus);
        dev.reg[ch][Id] = 0x1234;
        assert(!q.detect() && d.ack == 15 && d.id[ch] == 0x1234);
        assert(!q.configure() && !q.clockDiagnostics() && q.powerDown());
        assert(!dev.writes && !dev.high);
        init(); dev.failRead = ch + 1;
        assert(!q.detect() && d.ack == (15u ^ (1u << ch)) && !dev.writes && !dev.high);
    }
    init(); Quad q(bus);
    assert(q.detect() && q.configure());
    assert(d.configured == 15 && d.calibrated == 15 && d.muted == 15);
    for (auto &r : dev.reg) assert(r[VsnTm1] == 8192 && (r[SysCtrl] & Pwdn));
    dev.clock = true;
    assert(q.clockDiagnostics() && d.pll == 15 && !d.fault && d.valid == 15);
    for (auto &r : dev.reg) assert(!(r[SysCtrl] & Pwdn));
    unsigned reads = dev.reads, writes = dev.writes;
    assert(q.powerDown() && !dev.high);
    for (auto &r : dev.reg) assert((r[SysCtrl] & 0x4103) == 0x4103);
    // Interrupt each bus operation in turn, including the last PLL sample.
    for (unsigned i = 1; i <= reads + writes; ++i) {
        init(); Quad broken(bus);
        if (i <= reads) dev.failRead = i;
        else dev.failWrite = i - reads;
        if (broken.detect() && broken.configure()) {
            dev.clock = true;
            assert(!broken.clockDiagnostics());
        }
        assert(broken.powerDown() && !dev.high);
    }
    init(); assert(q.detect() && q.configure()); dev.clock = true;
    dev.reg[1][SysSt] = 0x31;
    unsigned before = dev.reads;
    assert(q.clockDiagnostics() && d.pll == 13 && dev.reads - before == 60);
    dev.reg[2][SysSt] = 0x19;
    assert(!q.clockDiagnostics() && d.fault == 4 && d.sysst[2] == 0x19);
    dev.failWrite = dev.writes + 1;
    assert(!q.powerDown() && !dev.high);
    init(); assert(q.detect()); dev.corrupt = true;
    assert(!q.configure() && !q.powerDown() && !dev.high);
}

static void playbackTests() {
    auto &d = native_audio_diag;
    for (unsigned bit : {2u, 8u, 0x800u, 0x4000u, 0x20u, 0u}) {
        init(); Quad q(bus);
        assert(!q.advance() && !q.powerUpMuted());
        assert(q.detect() && q.configure());
        dev.clock = dev.playback = true;
        for (auto &r : dev.reg) r[SysSt] = 0x10; // CLKS, no PLLS
        assert(q.clockDiagnostics() && q.powerUpMuted() && d.pll == 0 && d.muted == 15);
        for (unsigned step = 0; step < 100; ++step) {
            assert(q.advance());
            if (step >= 3) assert(!d.muted);
            if (step < 4) assert(d.attenuationDb == 90);
        }
        assert(d.attenuationDb == 24);
        for (auto &r : dev.reg) {
            assert(!(r[SysCtrl] & (Silent | Pwdn)) && !(r[I2sCfg1] & TxEnable));
            assert((r[SysCtrl2] & 0x3ff) == 0x100);
        }
        if (bit) dev.reg[0][SysSt] |= bit;
        else dev.failRead = dev.reads + 1;
        assert(!q.advance());
        assert(d.fault == (bit && bit != 0x20 ? 1u : 0u));
        assert(q.powerDown() && !dev.high && d.muted == 15 && !q.advance());
    }
    puts("PASS: muted start, missing PLLS, fade cap, OC/OT/UVLO, lost clock, I2C failure, reset");
}

static void packets() {
    uint8_t b[GPR_MAX_PACKET];
    ArAnswer a = {};
    a.token = 22;
    a.opcode = GPR_OP_BASIC_RESULT;
    a.result_opcode = AR_OP_GRAPH_OPEN;
    assert(ar_matches(&a, 22, AR_OP_GRAPH_OPEN) && !ar_matches(&a, 23, AR_OP_GRAPH_OPEN));
    assert(!ar_matches(&a, 22, AR_OP_SET_CFG));
    a.result_opcode = AR_OP_MEM_MAP;
    assert(!ar_matches(&a, 22, AR_OP_MEM_MAP));
    a.status = 1;
    assert(ar_matches(&a, 22, AR_OP_MEM_MAP));
    for (auto op : {AR_OP_MEM_MAP, AR_OP_PRM_REQUEST, AR_OP_PRM_RELEASE}) {
        a.opcode = op == AR_OP_MEM_MAP ? AR_OP_MEM_MAP_DONE :
            op == AR_OP_PRM_REQUEST ? AR_OP_PRM_REQUEST_DONE : AR_OP_PRM_RELEASE_DONE;
        assert(ar_matches(&a, 22, op) && !ar_matches(&a, 23, op));
    }
    GprPacket p = {};
    p.opcode = AR_OP_WRITE_DONE; p.token = 3;
    uint8_t payload[16] = {0,0,0,0xd0,1,0,0,0,9,0,0,0,42,0,0,0};
    auto n = gpr_encode(b, sizeof b, &p, payload, sizeof payload);
    assert(ar_parse(b, n, &a) == ArWriteDone && a.status == 42 && a.token == 3);
    assert(a.handle == 9 && a.address == 0x1d0000000ULL);
    n = gpr_encode(b, sizeof b, &p, payload, 15);
    assert(ar_parse(b, n, &a) == ArBad);
    n = ar_prm_clock(b, sizeof b, 2, 9, AR_CLK_VA_QAIF_IF0_IBIT, 6144000);
    assert(gpr_decode(b, n, &p) == GprOk && p.opcode == AR_OP_PRM_REQUEST && p.token == 9);
    n = ar_write_uke(b, sizeof b, 0x2001, 11, 0x1d0000000ULL, 9, 768);
    assert(gpr_decode(b, n, &p) == GprOk && p.opcode == AR_OP_WRITE && p.token == 11);
    assert(p.dst_port == AR_IID_UKE_SHMEM && p.payload_bytes == 44);
}
int main() {
    mathTests(); quadTests(); playbackTests(); packets();
    puts("PASS: volume, exhaustive masks and VCALB, quad lifecycle, I2C fault injection, AudioReach");
}
