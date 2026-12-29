// SPDX-License-Identifier: BSD-2-Clause-Patent
// The touchscreen follows the keyboard cover's lid (macOS). Closed over the screen, the cover lies on the glass and the panel reports
// up to ten contacts that come and go about 120 times a second; macOS's WindowServer takes no touchscreen events ("Invalid event
// type: 11") and its gesture handling stops answering under such a stream. While the lid is closed the first frame is published with
// no contacts, so every contact lifts, and later frames are dropped. On opening, filter contacts still held from the last closed
// frame until each ID goes away. Other fingers can start immediately. KeyboardProbe.cpp owns the
// lid's hall sensor (GPIO 171) and publishes it in native_keyboard_lid_closed once its thread serves the cover, so a cover that never
// comes up leaves the touchscreen as it was. Host-tested by tests/touch_lid_host.c.
#ifndef SHENG_TOUCH_LID_H
#define SHENG_TOUCH_LID_H
#include <stdint.h>
#ifndef __cplusplus
#include <stdbool.h>
#endif

enum touch_lid_action {TouchLidPass, TouchLidRelease, TouchLidDrop};
struct touch_lid_gate {bool released; uint32_t hidden;};
#define TOUCH_LID_GATE_INIT {false, 0}

// NVT tracking IDs are 1-based. Build the next mask separately so order and
// slot reassignment cannot affect which contacts survive the current frame.
static inline bool touch_lid_hide_id(const struct touch_lid_gate *gate, bool closed,
                                     unsigned id, uint32_t *next)
{
    const uint32_t bit = id && id <= 32 ? (uint32_t)1 << (id - 1) : 0;
    if (!closed && !(gate->hidden & bit)) return false;
    *next |= bit;
    return true;
}

// The keyboard probe's word: 1 while the lid sensor sees the cover closed over the screen.
static inline bool touch_lid_closed_word(uint32_t word) {return word == 1;}

// One touch frame: what to do with it given the lid now.
static inline enum touch_lid_action touch_lid_gate_step(struct touch_lid_gate *gate, bool closed)
{
    if (!closed) {
        gate->released = false;
        return TouchLidPass;
    }
    if (!gate->released) {
        gate->released = true;
        return TouchLidRelease;
    }
    return TouchLidDrop;
}

#endif
