/* SPDX-License-Identifier: BSD-2-Clause-Patent */
#include "MuyuAw88261.h"
#include "UkeAudioDiag.h"

namespace Aw88261 {
struct RegisterValue { uint8_t reg; uint16_t value; };
#include <MuyuAw88261Music.h>

static constexpr unsigned gpio[] = {30, 149, 123, 124};
static constexpr uint8_t address(unsigned i) { return static_cast<uint8_t>(0x34 + i); }
static constexpr uint16_t PllStable = 0x11, NoClock = 0x20;
static constexpr uint16_t Faults = 0x480a; // UVLS, BSTOCS, OCDS, OTHS

void Quad::resetPins(void (*pin)(unsigned, int), bool high) {
    for (unsigned number : gpio) pin(number, high ? 1 : 0);
}

bool Quad::detect() {
    identified = ready = powered = false;
    audioSet(native_audio_diag.valid, 0);
    audioSet(native_audio_diag.pll, 0);
    audioSet(native_audio_diag.ack, 0);
    audioSet(native_audio_diag.configured, 0);
    audioSet(native_audio_diag.calibrated, 0);
    resetPins(io.pin, false);
    io.sleepMs(15);
    resetPins(io.pin, true);
    io.sleepMs(20);
    unsigned matches = 0;
    for (unsigned i = 0; i < 4; ++i) {
        uint16_t id = 0;
        if (io.read(address(i), Id, id)) {
            audioSet(native_audio_diag.id[i], id);
            audioMark(native_audio_diag.ack, 1u << i);
            if (id == ChipId) ++matches;
        }
    }
    identified = matches == 4;
    if (!identified) resetPins(io.pin, false);
    return identified;
}

bool Quad::write(uint8_t addr, uint8_t reg, uint16_t value, bool clocked) {
    return identified && io.write(addr, reg, masked(reg, value, clocked));
}

bool Quad::verify(unsigned i, bool clocked) {
    uint16_t v;
    constexpr uint8_t controls[] = {SysCtrl, SysCtrl2, I2sCtrl3, I2sCfg1};
    for (uint8_t reg : controls) {
        if (!io.read(address(i), reg, v) || v != masked(reg, v, clocked)) {
            __atomic_fetch_and(&native_audio_diag.muted, ~(1u << i), __ATOMIC_RELEASE);
            return false;
        }
    }
    audioMark(native_audio_diag.muted, 1u << i);
    return true;
}

bool Quad::configure() {
    if (!identified) return false;
    // Establish the safety interlocks on every chip before loading any profile.
    for (unsigned i = 0; i < 4; ++i) {
        const auto a = address(i);
        if (!write(a, Id, Reset)) return false;
        io.sleepMs(2);
        if (!write(a, SysCtrl, 0) || !write(a, SysCtrl2, 0) || !write(a, I2sCtrl3, 0) || !write(a, I2sCfg1, 0) ||
            !verify(i, false)) return false;
    }
    for (unsigned i = 0; i < 4; ++i) {
        const auto a = address(i);
        for (const auto &p : music[i]) {
            if (p.reg < 3 || p.reg > 0x68 || p.reg == VsnTm1 || !write(a, p.reg, p.value)) return false;
        }
        if (!verify(i, false)) return false;
        audioMark(native_audio_diag.configured, 1u << i);
        uint16_t ih, il, vh, vl, check;
        if (!io.read(a, EfrH4, ih) || !io.read(a, EfrL4, il) ||
            !io.read(a, EfrH3, vh) || !io.read(a, EfrL3, vl)) return false;
        const uint16_t cal = vcalb(ih, il, vh, vl);
        if (!write(a, VsnTm1, cal) || !io.read(a, VsnTm1, check) || check != cal) return false;
        audioMark(native_audio_diag.calibrated, 1u << i);
    }
    audioSet(native_audio_diag.attenuationDb, 90);
    ready = true;
    return true;
}

bool Quad::clockDiagnostics() {
    if (!ready) return false;
    for (unsigned i = 0; i < 4; ++i) {
        uint16_t initial;
        if (!io.read(address(i), SysCtrl, initial) || !write(address(i), SysCtrl, initial, true) ||
            !verify(i, true)) return false;
    }
    // AMPPD stays set. Do not wait for boost or switching to start.
    for (unsigned poll = 0; poll < 10; ++poll) {
        io.sleepMs(2);
        for (unsigned i = 0; i < 4; ++i) if (!sample(i, false)) return false;
        if (__atomic_load_n(&native_audio_diag.pll, __ATOMIC_ACQUIRE) == 15) break;
    }
    return true;
}

bool Quad::sample(unsigned i, bool requireClock) {
    uint16_t st;
    if (!io.read(address(i), SysSt, st)) return false;
    auto &d = native_audio_diag;
    audioSet(d.sysst[i], st);
    audioMark(d.valid, 1u << i);
    if ((st & (PllStable | NoClock)) == PllStable) audioMark(d.pll, 1u << i);
    else __atomic_fetch_and(&d.pll, ~(1u << i), __ATOMIC_RELEASE);
    if (st & Faults) {
        audioMark(d.fault, 1u << i);
        return false;
    }
    // Stock pll-check-disable: CLKS and NOCLKS verify the bus independently of PLLS.
    if (requireClock && (st & (0x10 | NoClock)) != 0x10) {
        audioSet(d.clockStatus, (uint32_t)-1);
        return false;
    }
    return true;
}

bool Quad::checkClocks() {
    if (!ready) return false;
    for (unsigned i = 0; i < 4; ++i) if (!sample(i, true)) return false;
    return true;
}

bool Quad::powerUpMuted() {
    if (!checkClocks()) return false;
    for (unsigned i = 0; i < 4; ++i) {
        const auto a = address(i);
        if (!verify(i, true) || !io.read(a, SysCtrl, ctrl[i]) || !io.read(a, SysCtrl2, volume[i])) return false;
        ctrl[i] = (ctrl[i] | HMute | UlsHMute) & ~(AmpPd | Pwdn);
        volume[i] &= 0xfc00;
        uint16_t check;
        if (!io.write(a, SysCtrl, ctrl[i]) || !io.read(a, SysCtrl, check) || check != ctrl[i]) return false;
    }
    io.sleepMs(2);
    db = 90;
    channel = 0;
    unmuting = true;
    powered = checkClocks();
    return powered;
}

bool Quad::advance() {
    constexpr unsigned floorDb = 24;
    const unsigned i = channel;
    if (!powered || !sample(i, true)) return false;
    // Never use the raw ACF gain. Keep I2S TX disabled throughout playback.
    if (unmuting || db > floorDb) {
        const uint8_t reg = unmuting ? SysCtrl : SysCtrl2;
        const unsigned next = db > floorDb + 3 ? db - 3 : floorDb;
        const uint16_t value = unmuting ? ctrl[i] & ~(HMute | UlsHMute) : volume[i] | attenuation(next);
        uint16_t check;
        if (!io.write(address(i), reg, value) || !io.read(address(i), reg, check) || check != value) return false;
        if (unmuting) __atomic_fetch_and(&native_audio_diag.muted, ~(1u << i), __ATOMIC_RELEASE);
        if (i == 3) {
            if (!unmuting) db = next;
            unmuting = false;
            audioSet(native_audio_diag.attenuationDb, db);
        }
    }
    channel = (i + 1) % 4;
    return true;
}

bool Quad::powerDown() {
    bool ok = true;
    powered = false;
    if (identified) {
        // Silence the entire quad before spending time on any individual readback.
        for (unsigned i = 0; i < 4; ++i) ok &= write(address(i), SysCtrl, 0);
        for (unsigned i = 0; i < 4; ++i) {
            const auto a = address(i);
            ok &= write(a, SysCtrl2, 0);
            ok &= write(a, I2sCtrl3, 0);
            ok &= write(a, I2sCfg1, 0);
            ok &= verify(i, false);
        }
    }
    resetPins(io.pin, false); // Independent of bus health. Also safe after an ID mismatch.
    audioSet(native_audio_diag.attenuationDb, 90);
    audioSet(native_audio_diag.muted, 15); // all reset lines asserted
    identified = ready = false;
    return ok;
}
} // namespace Aw88261
