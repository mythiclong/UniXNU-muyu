#!/usr/bin/env python3
"""Exercise the rotation helper's timer and display callbacks with C host fixtures."""

import os
from pathlib import Path
import subprocess
import tempfile

SOURCE = Path(__file__).resolve().parents[1] / "uke-rotationsync.m"


def callbacks(source):
    # Preserve the display setter's post-API path, including its return value.
    start = source.index("static uint32_t get_display_rotation(")
    setter = source.index("static int set_display_rotation(", start)
    body = source.index("{", setter) + 1
    pool = source.index("@autoreleasepool {", body)
    after_pool = source.index("\n    }\n", pool) + len("\n    }")
    reader = source.index("static int read_orient_state(", after_pool)
    mapping = source.index("static int orient_to_deg(", reader)
    end = source.index("\nint main(", mapping)
    return (source[start:body] + "\n    request_display(deg);" + source[after_pool:reader]
            + source[mapping:end])


FIXTURES = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
typedef double CFAbsoluteTime;
typedef uint32_t CGDirectDisplayID, CGDisplayChangeSummaryFlags;
typedef void *CFRunLoopTimerRef;
#define access(path, mode) (-1) /* Automatic rotation enabled. */

static uint32_t display, requested, orientation, last_touch;
static int offline, deferred, requests, writes;
static double now;

static uint32_t CGMainDisplayID(void) { return 1; }
static double CGDisplayRotation(uint32_t id) { assert(id == 1); return display; }
static double CFAbsoluteTimeGetCurrent(void) { return now; }
static int read_orient_state(uint32_t *state, uint32_t *seq) {
    *state = orientation;
    *seq = 1;
    return 0;
}
static int set_touch_rotation(uint32_t deg) {
    ++writes;
    last_touch = deg;
    return offline ? -1 : 0;
}
static void request_display(uint32_t deg) {
    ++requests;
    requested = deg;
    if (!deferred) display = deg;
}
"""

CASES = r"""
static void tick(double at) {
    now = at;
    on_timer(NULL, NULL);
}
int main(void) {
    orientation = 1; /* Portrait */
    tick(10.0);
    assert(writes == 1 && last_touch == 0 && requests == 0);
    offline = 1;
    tick(10.15);
    assert(display == 90 && requests == 1 && writes == 2);
    for (int i = 1; i <= 10; ++i) {
        tick(10.15 + 0.1 * i);
        assert(writes == 2 + i && last_touch == 90 && requests == 1);
    }
    offline = 0;
    tick(11.25);
    tick(11.35);
    on_reconfig(1, 0, NULL);
    assert(writes == 13 && requests == 1);

    /* When the screen turns back during a failure, retry the current angle. */
    offline = 1;
    orientation = 2;
    tick(12.0);
    tick(12.15);
    assert(display == 270 && requests == 2 && writes == 14 && last_touch == 270);
    orientation = 1;
    display = 90;
    offline = 0;
    on_reconfig(1, 0, NULL);
    tick(12.25);
    assert(last_touch == 90 && writes == 15 && requests == 2);

    /* A deferred display change must not mark an unobserved angle as synced. */
    deferred = 1;
    orientation = 4;
    tick(13.0);
    tick(13.15);
    assert(requests == 3 && requested == 180 && display == 90 && writes == 15);
    tick(13.25);
    display = requested;
    on_reconfig(1, 0, NULL);
    tick(13.35);
    tick(14.35);
    assert(writes == 16 && last_touch == 180 && requests == 3);

    /* A callback failure also recovers on the timer, even when face up. */
    orientation = 5;
    offline = 1;
    display = 0;
    on_reconfig(1, 0, NULL);
    offline = 0;
    tick(15.0);
    tick(15.1);
    assert(writes == 18 && last_touch == 0 && requests == 3);
    puts("PASS rotation sync: outage, recovery, reversal, deferred change, external rotation");
    return 0;
}
"""


def main():
    text = FIXTURES + callbacks(SOURCE.read_text(encoding="utf-8")) + CASES
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory)
        case = path / "rotation.c"
        case.write_text(text, encoding="utf-8")
        exe = path / ("rotation.exe" if os.name == "nt" else "rotation")
        cc = os.environ.get("CC", "clang" if os.name == "nt" else "cc")
        subprocess.run([cc, "-std=c11", "-Wall", "-Wextra", "-Werror", str(case), "-o", str(exe)],
                       check=True, cwd=path)
        subprocess.run([str(exe)], check=True, cwd=path)


if __name__ == "__main__":
    main()
