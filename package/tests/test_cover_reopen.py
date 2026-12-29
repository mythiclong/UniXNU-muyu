"""Run the public lid notification and contact publication paths without IOKit."""

import os
from pathlib import Path
import subprocess
import tempfile

PACKAGE = Path(__file__).resolve().parents[1]


def section(filename, start, end):
    text = (PACKAGE / filename).read_text(encoding="utf-8")
    first = text.index(start)
    return text[first:text.index(end, first)]


STUBS = r"""
#include "TouchLid.h"
#include <cassert>
#include <cstdint>
#include <cstdio>

#define XNU_TARGET_OS_OSX 1
using UInt32 = uint32_t;
using IOReturn = int;
constexpr int kIOReturnSuccess = 0, kIOPMClamshellClosed = 1, kIOPMClamshellOpened = 2;
static uint64_t now;
static uint64_t nowMs() { return now; }
static bool gCoverClosed, available = true;
static unsigned edges;
static void (*uke_backlight_lid)(bool) = [](bool) { ++edges; };
static void IOLog(const char *, ...) {}
struct Keyboard {
    bool clamshellAnnounced;
    uint64_t clamshellRetryAt;
} keyboard{}, *gKb = &keyboard;
struct IOPMrootDomain {
    int attempts = 0, accepted = 0, error = 0;
    IOReturn receivePowerNotification(UInt32 msg) {
        ++attempts;
        if (!error) accepted = msg;
        return error;
    }
} service;
struct IOService {
    static IOPMrootDomain *getPMRootDomain() { return available ? &service : nullptr; }
};

struct Contact { int tracking_id, x, y; };
constexpr unsigned NVT_SLOTS = 12;
static touch_lid_gate lidGate = TOUCH_LID_GATE_INIT;
static unsigned frames, visibleCount;
static int first;
static void publish(unsigned count, const Contact *c) {
    ++frames;
    visibleCount = count;
    first = count ? c[0].tracking_id : 0;
}
static bool (*uke_keyboard_lid_closed)() = [] { return gCoverClosed; };
static uint64_t mach_absolute_time() { return nowMs(); }
static unsigned native_touch_contacts;
static int native_touch_last_x, native_touch_last_y;
static uint64_t lastContact;
static bool dozeAsked;
"""

CASES = r"""
int main() {
    publishLid(false);
    assert(service.accepted == kIOPMClamshellOpened);
    scan(1);
    assert(first == 1);
    publishLid(true);
    scan(1, 12);
    assert(frames == 2 && visibleCount == 0);
    scan(12, 1);
    assert(frames == 2);
    available = false;
    publishLid(false);
    scan(1, 12);
    assert(!visibleCount && !native_touch_contacts);
    scan(12, 3);
    assert(visibleCount == 1 && first == 3 && native_touch_last_x == 30);
    scan(3, 1);
    assert(visibleCount == 2 && first == 3); // 1 was absent in the previous frame.
    scan(0);
    scan(12);
    assert(first == 12 && visibleCount == 1);

    available = true;
    service.error = -1;
    now = 99;
    publishLid(false);
    assert(service.attempts == 2);
    now = 100;
    publishLid(false);
    assert(service.attempts == 3 && service.accepted == kIOPMClamshellClosed);
    service.error = 0;
    now = 1099;
    publishLid(false);
    assert(service.attempts == 3);
    now = 1100;
    publishLid(false);
    publishLid(false);
    assert(service.attempts == 4 && service.accepted == kIOPMClamshellOpened && edges == 2);

    service.error = -1;
    publishLid(true);
    scan(12);
    scan(0);
    service.error = 0;
    publishLid(false); // A newer edge supersedes any outstanding retry.
    scan(12);
    assert(first == 12 && edges == 4 && service.attempts == 6);
    now += 2000;
    publishLid(false);
    assert(service.attempts == 6 && service.accepted == kIOPMClamshellOpened);
    puts("PASS cover reopen");
}
"""


def fixture():
    lid = section("KeyboardProbe.cpp", "void publishLid(bool closed)", "\nvoid attachCover()")
    frame = section("TouchProbe.cpp", "if (n >= 0) {\n                    const bool lidClosed",
                    "\n                touchCostAdd(8, processAt);")
    return STUBS + lid + r"""
static void scan(int a, int b = 0) {
    Contact out[] = {{a, a*10, 0}, {b, b*10, 0}};
    const int n = (a != 0) + (b != 0);
""" + frame + "\n}\n" + CASES


def main():
    cxx = os.environ.get("CXX", "clang++" if os.name == "nt" else "c++")
    with tempfile.TemporaryDirectory() as work:
        path = Path(work)
        source = path / "reopen.cpp"
        source.write_text(fixture(), encoding="utf-8")
        binary = path / ("reopen.exe" if os.name == "nt" else "reopen")
        subprocess.run([cxx, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", str(PACKAGE),
                        str(source), "-o", str(binary)], cwd=path, check=True)
        subprocess.run([str(binary)], cwd=path, check=True)


if __name__ == "__main__":
    main()
