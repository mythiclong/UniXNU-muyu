"""Exercise UkeVideoProbe's power callbacks with a recording RPMh provider."""
from pathlib import Path
import subprocess
import tempfile

PACKAGE = Path(__file__).resolve().parents[1]
REMOTE = PACKAGE.parent / "kits/Sm7675Platform/remoteproc"

STUBS = r"""
#include <cassert>
#include <cerrno>
#include <cstdlib>
#include <cstring>
#include <cstdio>
#include "Sm7675RemoteProc.h"
#include <QcomRpmh.h>

constexpr unsigned kCmdDb = 0, kCmdDbSize = 4, kLevelNominal = 256, kMvs0Hz = 576000000;
struct Window {};
static void *IOMallocData(size_t n) { return malloc(n); }
static void IOFreeData(void *p, size_t) { free(p); }
static bool mapWindow(Window &, unsigned, unsigned) { return true; }
static void unmap(Window &) {}
static uint32_t rd(Window &, unsigned) { return 0; }
static void wr(Window &, unsigned, unsigned) {}
static void IODelay(unsigned) {}
static void IOSleep(unsigned) {}

static const char *const names[] = {"mxc.lvl", "mmcx.lvl", "MM1", "CN0"};
int qcom_cmd_db_find(const uint8_t *, size_t, const char *name, QcomRpmhResource *r) {
    for (unsigned i = 0; i < 4; ++i) {
        if (strcmp(name, names[i])) continue;
        r->address = i + 1;
        return 0;
    }
    return -1;
}
int qcom_rpmh_level_index(const QcomRpmhResource *, uint32_t level, uint32_t *index) {
    *index = level ? 3 : 0;
    return 0;
}
static unsigned requests;
int sm7675_remote_vote(Sm7675Remote owner, const Sm7675RpmhVote *votes, unsigned count) {
    assert(owner == Sm7675Remote::Video);
    // A replacement implicitly writes OFF for every omitted, otherwise unowned resource.
    bool dropped = false;
    for (unsigned address = 1; address <= 4; ++address) {
        unsigned value = 0;
        for (unsigned i = 0; i < count; ++i)
            if (votes[i].address == address) value = votes[i].value;
        if (!value) { fprintf(stderr, "Iris released %s\n", names[address - 1]); dropped = true; }
    }
    if (dropped) exit(1);
    ++requests;
    return 0;
}

struct Clocks { bool controller_on, hardware_on; unsigned mvs0_div, failed_step, failed_value; };
static struct {
    Window vpu;
    Clocks cc;
    int ccIo, vpuIo;
    bool voted, ready, faulted;
} v;
static int32_t native_video_stats[24];
static bool sm7675_video_cc_configure(int *, Clocks *c, unsigned) { c->mvs0_div = 3; return true; }
static bool sm7675_video_cc_controller_on(int *, Clocks *c) { c->controller_on = true; return true; }
static bool sm7675_video_cc_hardware_on(int *, Clocks *c) { c->hardware_on = true; return true; }
static bool sm7675_video_cc_hardware_mode(int *, Clocks *, bool) { return true; }
static bool sm7675_video_cc_hardware_off(int *, Clocks *c) { c->hardware_on = false; return true; }
static bool qcom_iris_vpu_power_off_controller(int *) { return true; }
static bool sm7675_video_cc_reset_controller(int *) { return true; }
static bool sm7675_video_cc_xo_reset(int *, bool) { return true; }
static bool sm7675_video_cc_controller_off(int *, Clocks *c) {
    assert(!c->hardware_on);
    c->controller_on = false;
    return true;
}
"""

TEST = r"""
int main() {
    // Self-test shutdown followed by repeated session idle/resume cycles.
    for (unsigned i = 0; i < 3; ++i) {
        assert(!powerOnController(nullptr) && !powerOnHardware(nullptr) && !setHwmode(nullptr));
        assert(v.cc.controller_on && v.cc.hardware_on && requests == 1);
        assert(!powerOffHardware(nullptr) && !powerOffController(nullptr));
        assert(!v.cc.controller_on && !v.cc.hardware_on && native_video_stats[21] == 0);
        assert(v.voted && requests == 1);
    }
    puts("PASS Iris shutdown retains mxc.lvl, mmcx.lvl, MM1 and CN0 across three power cycles");
}
"""


def test_iris_power():
    probe = (PACKAGE / "UkeVideoProbe.cpp").read_text()
    callbacks = probe[probe.index("bool vote()") : probe.index("int prepareBoot(")]
    with tempfile.TemporaryDirectory() as work:
        binary = Path(work) / "iris_power"
        subprocess.run(["clang++", "-std=c++20", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=address,undefined", "-I", REMOTE, "-x", "c++", "-", "-o", binary],
                       input=STUBS + callbacks + TEST, text=True, check=True)
        subprocess.run([binary], check=True)


if __name__ == "__main__":
    test_iris_power()
