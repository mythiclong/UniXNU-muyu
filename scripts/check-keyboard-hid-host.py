#!/usr/bin/env python3
"""Replay WN8030 frames through the cover translator with a virtual IOKit timer."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'package' if (ROOT / 'package/KeyboardCover.cpp').is_file() else ROOT / 'kits/uke'
cover = (KIT / 'KeyboardCover.cpp').read_text()
hid = (ROOT / 'drivers/ShengHidInput/NativeHidInput.cpp').read_text()


def section(source, start, end):
    pos = source.index(start)
    return source[pos:source.index(end, pos)]


# Keep the real report descriptors, gesture code, serializer, timer callback and
# submit path. Replace the clock, IOKit report sink and kernel work loop.
harness = r'''
#include "KeyboardTelemetry.h"
#include <cassert>
#include <cstdio>
#include <vector>
using Bytes = std::vector<uint8_t>;
using IOReturn = int;
enum { kIOReturnSuccess, kIOReturnBadArgument, kIOReturnNotReady };
struct OSObject {};
#define OSDynamicCast(T, obj) static_cast<T *>(obj)
static uint64_t now;
static uint64_t coverNowUs() { return now; }
static void PE_parse_boot_argn(const char *, unsigned *, unsigned) {}
struct IOTimerEventSource {
    uint64_t due = 0;
    bool fail = false;
    int setTimeoutUS(unsigned us) { assert(!due && us); if (fail) return 1; due = now + us; return 0; }
    void cancelTimeout() { due = 0; }
};
struct UkeMagicTrackpad {
    int frames = 0;
    bool isReady() { return true; }
    void submitTouchpadFrame(const uint8_t *, bool) { ++frames; }
};
PointerStats keyboardPointerStats{};
''' + section(cover, 'constexpr uint8_t kPowerId', 'static inline uint64_t coverNowUs') + section(
    cover, 'static inline uint64_t trackpadFrameUs', 'struct OutputSink') + section(
    hid, '#define FINGER_DESC', '// Report 3 (macOS mode') + section(
    hid, '#define TOUCH_FINGERS', '// Edge contacts') + r'''
namespace edge { unsigned native_touch_hid_multi[3]; }
struct Screen {
    Bytes last;
    uint32_t touchRotationActive=0;
''' + section(hid, '    int prevIds[', '    // One finger set') + r'''
    void send(unsigned count, int *ids, int *xs, int *ys) {
        Screen *self=this;
        last.clear();
''' + section(hid, '        // Sizes follow the axis maxima', '        IOBufferMemoryDescriptor *buffer=') + r'''
        last.assign(report, report+sizeof report);
    }
};
struct ShengKeyboardCover : OSObject {
    IOTimerEventSource timer;
    std::vector<Bytes> reports;
    bool inputReport = true, lidSensor = false, stopping = false, reporting = false;
    uint8_t surfaceEnabled = 1;
    UkeMagicTrackpad *mt2 = nullptr;
    ShengKeyboardCover() { motionTimer = &timer; keyboardPointerStats = {}; }
    int dispatchRawReport(const uint8_t *bytes, uintptr_t count) {
        reports.emplace_back(bytes, bytes + count);
        return 0;
    }
''' + section(cover, '    struct TouchpadState', '    IOReturn dispatchRawReport') + section(
    cover, '    IOReturn handleTouchpadFrame', '    bool publishLidProperties') + r'''
    void advance(unsigned us) {
        uint64_t end = now + us;
        if (timer.due && timer.due <= end) {
            now = timer.due;
            timer.due = 0;
            motionDue(this, &timer);
        }
        now = end;
    }
    void send(uint8_t *bytes, size_t len, bool cancel=false) {
        assert(!submitAction(this, bytes, reinterpret_cast<void *>(len), cancel ? this : nullptr, nullptr));
    }
    void frame(unsigned fingers, int x=0, int y=0, int buttons=0, int firstId=1, bool cancel=false) {
        uint8_t raw[WN8030_TOUCHPAD_REPORT] = {WN8030_TOUCHPAD_ID, uint8_t(buttons)}, report[sizeof raw];
        raw[20] = fingers;
        for (unsigned i=0; i<fingers; ++i) {
            auto *p = raw + 2 + 6*i;
            p[0]=7; p[1]=firstId+i; p[2]=x; p[3]=x>>8; p[4]=y; p[5]=y>>8;
        }
        wn8030_touchpad_report(raw, report);
        send(report, sizeof report, cancel);
    }
    void pointer(size_t i, int buttons, int x=0, int y=0, int v=0, int h=0) {
        const auto &r = reports.at(i);
        assert(r.size()==8 && r[0]==0x1a && r[1]==buttons);
        assert(int16_t(r[2] | r[3]<<8)==x && int16_t(r[4] | r[5]<<8)==y);
        assert(int8_t(r[6])==v && int8_t(r[7])==h);
    }
};

// HID short items. Accumulate input fields by report ID, respecting PUSH/POP.
static void descriptor(const Bytes &d, bool touch) {
    struct Globals { unsigned size=0, count=0, id=0, page=0; } g;
    std::vector<Globals> stack;
    unsigned bits[256]={}, fingers=0, screens=0, depth=0;
    for (size_t i=0; i<d.size();) {
        unsigned item=d.at(i++), n=item&3, value=0;
        if (n==3) n=4;
        for (unsigned j=0;j<n;++j) value |= unsigned(d.at(i++))<<(j*8);
        switch (item&0xfc) {
        case 0x04: g.page=value; assert(touch || value!=13); break;
        case 0x08: if (g.page==13) { fingers+=value==0x22; screens+=value==4; } break;
        case 0x74: g.size=value; break;
        case 0x84: g.id=value; assert(g.id<256); break;
        case 0x94: g.count=value; break;
        case 0x80: bits[g.id]+=g.size*g.count; break;
        case 0xa0: ++depth; break;
        case 0xc0: assert(depth); --depth; break;
        case 0xa4: stack.push_back(g); break;
        case 0xb4: assert(!stack.empty()); g=stack.back(); stack.pop_back(); break;
        }
    }
    assert(!depth && stack.empty());
    if (touch) assert(screens==1 && fingers==10 && bits[3]==61*8);
    else assert(bits[5]==64 && bits[6]==16 && bits[0x1a]==56 && !bits[0x19]);
}

int main() {
    descriptor(Bytes(kDescriptor,kDescriptor+sizeof kDescriptor),false);
    descriptor(Bytes(touchDescriptor,touchDescriptor+sizeof touchDescriptor),true);
    puts("PASS cover and touchscreen descriptor layouts");
    {
        Screen s;
        int ids[]={1,12}, xs[]={30479,0}, ys[]={0,20319};
        s.send(2,ids,xs,ys);
        assert(s.last.size()==62 && s.last.back()==2);
        assert(Bytes(s.last.begin(),s.last.begin()+13)==Bytes({3,3,1,255,127,0,0,3,12,0,0,255,127}));
        s.send(1,ids+1,xs+1,ys+1);
        assert(s.last.back()==2 && s.last[1]==3 && s.last[2]==12 && s.last[7]==2 && s.last[8]==1);
        assert(s.last[9]==255 && s.last[10]==127);
        s.send(0,ids,xs,ys);
        assert(s.last.back()==1 && s.last[1]==2 && s.last[2]==12);
        s.send(0,ids,xs,ys); assert(s.last.empty());
    }
    puts("PASS digitizer report 3 coordinates, contact count, lift by ID and idle");
    using Pad = ShengKeyboardCover;
    {
        Pad p;
        p.frame(1,0,1100);
        for (int i=1;i<=1000;++i) { p.advance(1000); p.frame(1,i,1100-i); }
        p.advance(8333);
        int total=0;
        for (size_t i=0;i<p.reports.size();++i) {
            int x=p.reports[i][2]; p.pointer(i,0,x,-x); total+=x;
        }
        auto s=keyboardPointerStats;
        assert(total==1000 && !p.timer.due && s.raw==1001 && s.moves==1000);
        assert(s.sent==121 && s.sent==p.reports.size() && s.saved==879);
        printf("PASS 1 kHz trace, %u moves -> %u reports, %u saved, exact (+1000,-1000) including tail\n",s.moves,s.sent,s.saved);
    }
    {
        Pad p;
        p.frame(1); p.frame(1,10); p.advance(1000); p.frame(1,20); p.frame(1,25);
        p.frame(1,25,0,1); p.pointer(1,0,15); p.pointer(2,1);
        p.frame(1,30,0,1); p.frame(1,40,0,1); p.frame(1,41,0,1);
        p.frame(1,41); p.pointer(3,1,5); p.pointer(4,1,11); p.pointer(5,0);
        p.frame(0); p.advance(10000); assert(p.reports.size()==6);
    }
    for (int n: {1,2}) {
        Pad p;
        p.frame(n); p.frame(n,3); p.frame(n,8); p.frame(0);
        size_t start=n==1?2:0;
        if (n==1) p.pointer(1,0,5);
        p.pointer(start,n); p.pointer(start+1,0); assert(!p.timer.due);
    }
    puts("PASS physical edges, held drag, single and two-finger tap");
    {
        Pad p;
        p.frame(1); p.frame(1,10); p.frame(1,18); p.frame(2,18,500); p.pointer(1,0,8);
        for (int i=1;i<=12;++i) p.frame(2,18+13*i,500-19*i);
        p.frame(3,200,500); p.pointer(2,0,0,0,1,0); p.pointer(3,0,0,0,5,4);
        p.frame(3,200,250); p.frame(3,200,10); p.frame(0);
        assert(p.reports.size()==6 && p.reports[4]==Bytes({5,1,0,0x52,0,0,0,0,0}));
        assert(p.reports[5]==Bytes({5,0,0,0,0,0,0,0,0}));
    }
    puts("PASS phase changes, two-axis scroll remainder, three-finger Ctrl+Up");
    {
        Pad p;
        p.frame(1); p.frame(1,1); p.frame(1,3); p.frame(1,4,0,0,2);
        p.pointer(1,0,2); assert(!p.timer.due);
        p.frame(1,8,0,0,2); p.frame(1,14,0,0,2);
        uint8_t key[9]={5,2}; p.send(key,sizeof key); p.pointer(3,0,6);
        assert(p.reports[4]==Bytes(key,key+9));
        p.frame(1,21,0,0,2); p.frame(0,0,0,0,1,true); p.pointer(5,0,7);
        assert(!p.timer.due && p.reports.size()==6 && keyboardPointerStats.raw==7);
    }
    puts("PASS same-count ID replacement, keyboard order, cancellation without tap");
    {
        Pad p;
        p.queueMotion(now,1,1,0,0);
        for (int i=0;i<56;++i) p.queueMotion(now,590,-590,0,0);
        p.flushMotion(); p.pointer(1,0,32450,-32450); p.pointer(2,0,590,-590);
        for (int i=0;i<9;++i) p.queueMotion(now,0,0,15,-15);
        p.flushMotion(); p.pointer(3,0,0,0,120,-120); p.pointer(4,0,0,0,15,-15);
        p.queueMotion(now,2,0,0,0); p.queueMotion(now,-2,0,0,0); p.advance(8333);
        assert(p.reports.size()==5 && !p.timer.due);
        p.timer.fail=true; p.frame(1); p.frame(1,1); p.frame(1,2); p.pointer(6,0,1);
        p.motionTimer=nullptr; p.frame(1,3); p.pointer(7,0,1);
        UkeMagicTrackpad mt; p.mt2=&mt; p.frame(1,4); assert(mt.frames==1 && p.reports.size()==8);
    }
    puts("PASS HID bounds, cancellation to zero, timer fallback, MT2 bypass");
}
'''

with tempfile.TemporaryDirectory() as tmp:
    src = Path(tmp) / 'cover.cpp'
    src.write_text(harness)
    obj = Path(tmp) / 'wn.o'
    exe = Path(tmp) / 'cover'
    flags = ['-Wall', '-Wextra', '-Werror', '-O1', '-fsanitize=address,undefined', '-I', KIT]
    subprocess.run(['cc', '-std=c11', *flags, '-c', KIT / 'Wn8030.c', '-o', obj], check=True)
    subprocess.run(['c++', '-std=c++17', *flags, '-Wno-unused-const-variable', src, obj, '-o', exe], check=True)
    subprocess.run([exe], check=True)
