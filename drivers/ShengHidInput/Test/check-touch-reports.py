#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the digitizer report writer against an in-memory report sink."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

source = Path(__file__).resolve().parents[1] / "NativeHidInput.cpp"
text = source.read_text(encoding="utf-8")


def fragment(begin, end):
    start = text.index(begin)
    return text[start:text.index(end, start)]


methods = fragment("    int prevIds[", "    // One finger set")
methods += """
    void send(unsigned count, const int *ids, const int *xs, const int *ys, uint32_t before) {
        auto *self = this;
        (void)before;
"""
methods += fragment("        // Sizes follow the axis maxima", "    // The button driver")

harness = r"""
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <vector>

#include "capacity.inc"
using IOReturn = int;
constexpr int kIOReturnSuccess = 0, kIOReturnNoMemory = -1, kIODirectionNone = 0;
using Report = std::array<unsigned char, 62>;
static uint32_t native_touch_hid_reports;
namespace edge { static uint32_t native_touch_hid_multi[3]; }
static void native_hid_input_observed(int event, IOReturn) { assert(event == 6); }
static bool noMemory;
struct IOBufferMemoryDescriptor {
    Report bytes{};
    static IOBufferMemoryDescriptor *withBytes(const void *src, size_t size, int) {
        static IOBufferMemoryDescriptor buffer;
        assert(size == buffer.bytes.size());
        if (noMemory) return nullptr;
        std::memcpy(buffer.bytes.data(), src, size);
        return &buffer;
    }
};
#define OSSafeReleaseNULL(p) do { (p) = nullptr; } while (0)

struct Writer {
    uint32_t touchRotationActive = 0, lastSeq = 0;
    unsigned attempts = 0, failAt = 0;
    std::vector<Report> reports;
    IOReturn submitReport(IOBufferMemoryDescriptor *b) {
        if (++attempts == failAt) return -2;
        assert(b->bytes[0] == 3 && b->bytes.back() > 0 && b->bytes.back() <= TOUCH_FINGERS);
        reports.push_back(b->bytes);
        return kIOReturnSuccess;
    }
#include "methods.inc"
};

static const unsigned char *contact(const Report &report, int id, int flags) {
    const unsigned char *found = nullptr;
    for (unsigned i = 0; i < report.back(); ++i) {
        const auto *p = report.data() + 1 + i * 6;
        if (p[1] != id) continue;
        assert(!found && p[0] == flags);
        found = p;
    }
    assert(found);
    return found;
}

int main() {
    static_assert(TOUCH_FINGERS == 10, "check the report descriptor");
    int ids[12], x[12], y[12];
    for (int i = 0; i < 12; ++i) { ids[i] = i + 1; x[i] = 1200 + 850 * i; y[i] = 30 + 950 * i; }
    Writer w;
    w.send(10, ids, x, y, 2);
    w.send(10, ids+1, x+1, y+1, 4);
    assert(w.reports.size() == 3);
    const auto &middle = w.reports[1];
    assert(middle.back() == 10 && w.reports[2].back() == 10);
    assert(!std::memcmp(contact(w.reports[0], 1, 3)+2, contact(middle, 1, 2)+2, 4));
    for (int i = 2; i <= 10; ++i) contact(middle, i, 3);
    for (int i = 2; i <= 11; ++i) contact(w.reports[2], i, 3);
    assert(edge::native_touch_hid_multi[2] == 1);
    w.send(9, ids+2, x+2, y+2, 6);
    assert(w.reports.size() == 4 && w.reports.back().back() == 10);
    contact(w.reports.back(), 2, 2);
    w.send(0, ids, x, y, 8);
    w.send(0, ids, x, y, 10);
    assert(w.reports.size() == 5 && w.reports.back().back() == 9 && w.lastSeq == 10);
    for (int i = 3; i <= 11; ++i) contact(w.reports.back(), i, 2);
    assert(native_touch_hid_reports == 5 && edge::native_touch_hid_multi[0] == 4);
    assert(edge::native_touch_hid_multi[1] == 10 && edge::native_touch_hid_multi[2] == 11);

    Writer moving;
    moving.send(10, ids, x, y, 2);
    moving.send(10, ids+2, x, y, 4);
    assert(moving.reports.size() == 3);
    for (int i = 1; i <= 10; ++i) {
        const auto *oldPos = contact(moving.reports[0], i, 3) + 2;
        const auto *between = contact(moving.reports[1], i, i <= 2 ? 2 : 3) + 2;
        assert(!std::memcmp(oldPos, between, 4));
        assert(!std::memcmp(oldPos, contact(moving.reports[2], i+2, 3)+2, 4));
    }

    // Never forget an undelivered tip-up or repeat one the receiver already saw.
    for (unsigned fail : {2u, 3u}) {
        Writer t;
        t.send(10, ids, x, y, 2);
        t.failAt = fail;
        t.send(10, ids+1, x+1, y+1, 4);
        assert(t.lastSeq == 2 && t.prevIds[0] == (fail == 2 ? 1 : 2));
        t.send(10, ids+1, x+1, y+1, 4);
        assert(t.lastSeq == 4 && t.reports.size() == 3);
        contact(t.reports[1], 1, 2);
        contact(t.reports[2], 11, 3);
        noMemory = true;
        t.send(0, ids, x, y, 6);
        assert(t.prevIds[0] == 2 && t.lastSeq == 4);
        noMemory = false;
        t.send(0, ids, x, y, 6);
        assert(t.prevIds[0] == -1 && t.lastSeq == 6 && t.reports.back().back() == 10);
    }
    Writer interrupted;
    interrupted.failAt = 3;
    interrupted.send(10, ids, x, y, 2);
    interrupted.send(10, ids+2, x+2, y+2, 4);
    interrupted.send(0, ids, x, y, 6);
    assert(interrupted.reports.size() == 3 && interrupted.reports.back().back() == 8);
    for (int i = 3; i <= 10; ++i) contact(interrupted.reports.back(), i, 2);
    std::puts("PASS digitizer turnover, retained contacts, releases and failed submissions");
}
"""

with tempfile.TemporaryDirectory(prefix="hid-contact-test-") as folder:
    root = Path(folder)
    (root / "capacity.inc").write_text(fragment("#define TOUCH_FINGERS ", "\n"), encoding="utf-8")
    (root / "methods.inc").write_text(methods, encoding="utf-8")
    (root / "test.cpp").write_text(harness, encoding="utf-8")
    exe = root / ("test.exe" if os.name == "nt" else "test")
    flags = ["-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror"]
    if os.name != "nt":
        flags += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-fno-omit-frame-pointer"]
    if sys.platform.startswith("linux"):
        flags += ["-no-pie"]
    subprocess.run([os.environ.get("CXX", "clang++" if os.name == "nt" else "c++"),
                    *flags, str(root / "test.cpp"), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
