/* SPDX-License-Identifier: BSD-2-Clause-Patent */
#pragma once
#include <stdint.h>

namespace Aw88261 {
enum Register : uint8_t {
    Id = 0x00, SysSt = 0x01, SysCtrl = 0x04, SysCtrl2 = 0x05,
    I2sCtrl1 = 0x06, I2sCtrl2 = 0x07, I2sCtrl3 = 0x08,
    PwmCtrl1 = 0x11, PwmCtrl2 = 0x12, I2sCfg1 = 0x13, DbgCtrl = 0x14,
    VsnTm1 = 0x50, PllCtrl1 = 0x54, PllCtrl2 = 0x55, PllCtrl3 = 0x56,
    EfrH4 = 0x78, EfrH3 = 0x79, EfrL4 = 0x7c, EfrL3 = 0x7d
};
constexpr uint16_t ChipId = 0x2113, Reset = 0x55aa;
constexpr uint16_t Pwdn = 1, AmpPd = 2, HMute = 1 << 8, UlsHMute = 1 << 14;
constexpr uint16_t Silent = AmpPd | HMute | UlsHMute, TxEnable = 1 << 6;
constexpr uint16_t attenuation(unsigned db) {
    return static_cast<uint16_t>(db >= 90 ? 0x3c0 : (db / 6u) * 64u + (db % 6u) * 8u);
}
inline uint16_t masked(uint8_t reg, uint16_t value, bool clocked = false) {
    switch (reg) {
    case SysCtrl: return (value & ~Pwdn) | Silent | (clocked ? 0 : Pwdn);
    case SysCtrl2: return (value & ~0x3ffu) | attenuation(90);
    case I2sCfg1: return value & ~TxEnable; // aw88261_dev_i2s_tx_enable()
    case I2sCtrl3: return value & ~0x40u; // retain the silent probe profile mask
    default: return value;
    }
}
// Redundant EFUSE slope copies, AND then sign-extend the low ten bits.
inline int slope(uint16_t hi, uint16_t lo) {
    return static_cast<int>(((hi & lo) & 0x3ffu) ^ 0x200u) - 512;
}
inline uint16_t vcalb(uint16_t ih, uint16_t il, uint16_t vh, uint16_t vl) {
    // Both factors are in [488,1511]. The quotient fits a 16-bit register.
    return static_cast<uint16_t>(8192 * (1000 + slope(ih, il)) / (1000 + slope(vh, vl)));
}

struct Bus {
    bool (*read)(uint8_t, uint8_t, uint16_t &);
    bool (*write)(uint8_t, uint8_t, uint16_t);
    void (*pin)(unsigned, int);
    void (*sleepMs)(unsigned);
};
class Quad {
public:
    explicit Quad(const Bus &bus) : io(bus) {}
    static void resetPins(void (*pin)(unsigned, int), bool high);
    bool detect();
    bool configure();
    bool clockDiagnostics();
    bool powerUpMuted();
    bool checkClocks();
    bool advance(); // One fade/monitor operation per DMA completion.
    bool powerDown();
private:
    Bus io;
    bool identified = false, ready = false;
    bool write(uint8_t addr, uint8_t reg, uint16_t value, bool clocked = false);
    uint16_t ctrl[4] = {}, volume[4] = {};
    unsigned channel = 0, db = 90;
    bool powered = false, unmuting = false;
    bool sample(unsigned i, bool requireClock);
    bool verify(unsigned index, bool clocked);
};
} // namespace Aw88261
