/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/* cc -std=c11 -Ipackage package/Wn8030.c package/tests/wn8030_hotkeys.c -o hotkeys */
#include "Wn8030.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static void exercise(uint8_t key, uint8_t bit, unsigned slot)
{
    uint16_t fn = 0;
    uint8_t held = 0;
    uint8_t raw[WN8030_KEYBOARD_REPORT] = {WN8030_KEYBOARD_ID, 0x13, 0};
    uint8_t out[WN8030_KEYBOARD_REPORT];
    raw[slot] = key;
    wn8030_keyboard_report(&fn, raw, out);
    assert(wn8030_backlight_hotkeys(&held, raw[1] & 0x10, out) == bit);
    assert(!out[slot] && held == bit && out[1] == 0x13);

    /* Neither a repeat nor an error report is a release. */
    for (uint8_t error = 1; error <= 3; ++error) {
        uint8_t bad[WN8030_KEYBOARD_REPORT] = {WN8030_KEYBOARD_ID, 0, 0, 0, 0, 0, 0, 0, error};
        wn8030_keyboard_report(&fn, bad, out);
        assert(!wn8030_backlight_hotkeys(&held, 0, out));
        assert(held == bit && !memcmp(out, bad, sizeof out));
        wn8030_keyboard_report(&fn, raw, out);
        assert(!wn8030_backlight_hotkeys(&held, 1, out) && !out[slot]);
    }

    /* Fn is released first. The held usage moves as another key is pressed. */
    const unsigned next = slot == 8 ? 3 : slot + 1;
    raw[1] = 0x03;
    raw[slot] = 0x04;
    raw[next] = key;
    wn8030_keyboard_report(&fn, raw, out);
    assert(!wn8030_backlight_hotkeys(&held, 0, out));
    assert(held == bit && out[slot] == 0x04 && !out[next] && out[1] == 0x03);

    raw[next] = 0;
    wn8030_keyboard_report(&fn, raw, out);
    assert(!wn8030_backlight_hotkeys(&held, 0, out) && !held);
    raw[next] = key;
    wn8030_keyboard_report(&fn, raw, out);
    assert(!wn8030_backlight_hotkeys(&held, 0, out));
    assert(!memcmp(out, raw, sizeof out));
}

int main(void)
{
    for (unsigned i = 3; i < WN8030_KEYBOARD_REPORT; ++i) {
        exercise(0x2c, 1, i);
        exercise(0x52, 2, i);
        exercise(0x51, 4, i);
    }
    /* Number-row mapping consumes the modifier before hotkey filtering. */
    uint16_t fn = 0;
    uint8_t held = 0;
    uint8_t raw[WN8030_KEYBOARD_REPORT] = {WN8030_KEYBOARD_ID, 0x10, 0, 0x1e, 0x2c, 0x52};
    uint8_t out[WN8030_KEYBOARD_REPORT];
    wn8030_keyboard_report(&fn, raw, out);
    assert(!out[1] && out[3] == 0x3a);
    assert(wn8030_backlight_hotkeys(&held, raw[1] & 0x10, out) == 3);
    assert(!out[4] && !out[5]);
    raw[1] = 0;
    raw[4] = 0x51;
    wn8030_keyboard_report(&fn, raw, out);
    assert(!wn8030_backlight_hotkeys(&held, 0, out));
    assert(held == 2 && out[3] == 0x3a && out[4] == 0x51 && !out[5]);
    puts("PASS WN8030 backlight keys");
    return 0;
}
