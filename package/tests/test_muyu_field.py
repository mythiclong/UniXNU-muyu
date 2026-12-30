"""Host regressions for cover recovery, L7B backoff and charger policy."""
from pathlib import Path
import subprocess
import tempfile

package = Path(__file__).resolve().parents[1]
audio = (package / 'UkeAudioProbe.cpp').read_text()
battery = (package / 'ShengBattery.cpp').read_text()
program = r'''
#include <cassert>
#include <cerrno>
#include <cstring>
#include "KeyboardService.h"
#include "ShengBattmgr.h"
#include "QcomUcsi.h"
extern "C" {
#include "ShengChargeAuth.h"
}
static int failures, calls, error;
static unsigned elapsed;
int muyu_audio_l7b_get() { return ++calls <= failures ? error : 0; }
void IOSleep(unsigned ms) { elapsed += ms; }
''' + audio[audio.index('int acquireAudioRail()'):audio.index('bool silentProbe(Aw88261')] + r'''
struct Cover {
    uint64_t ms = 0;
    unsigned votes = 0, attempts = 0, releases = 0;
    bool present = false, responsive = true;
    uint64_t now() {return ms;}
    unsigned irqs() {return 0;}
    bool attached() {return present;}
    int read() {return -1;} // normal empty background FIFO
    void consumed(unsigned) {assert(false);}
    void release() {++releases;}
    bool power() {++votes; return responsive;}
    bool apply() {return true;}
    bool recover() {return ++attempts >= 8;}
};
static uint64_t chargeNowMs() {return 42;}
static bool qcom_ucsi_connection(uint32_t *, uint32_t *) {assert(false); return false;}
struct Port {
    bool usbOtg = false, ucsiActive = true, cableKnown = false, usbDisconnected = false;
    struct Timer {void cancelTimeout() {}} *authTimer = nullptr;
    uint32_t cableGeneration = 0;
    QcomUcsi chargePort{};
    ShengChargeAuth auth{};
    ShengBattmgr bm{};
''' + battery[battery.index('    bool connection('):battery.index('    static void authAction(')] + r'''
};
void charger(int type, int limit, unsigned cap, bool expectLower) {
    ShengBattmgr b;
    sheng_battmgr_init(&b);
    b.sdp_limit_ua = cap;
    sheng_battmgr_refresh(&b, 1);
    uint8_t data[24];
    while (!b.cycles_done) {
        assert(sheng_battmgr_next(&b,data) == sizeof data);
        int value = 0;
        switch (b.cursor) {
        case BmUsbOnline: case BmInputSuspend: case BmThermalLevel: value=1; break;
        case BmTemperature: value=3880; break;
        case BmUsbType: value=type; break;
        case BmUsbMax: value=5000000; break;
        case BmUsbLimit: value=limit; break;
        }
        ucsi_put32(data+12,ucsi_get32(data+16));
        ucsi_put32(data+16,value);
        assert(sheng_battmgr_receive(&b,data,sizeof data) != BmIgnored);
    }
    assert(!!sheng_battmgr_next(&b,data) == expectLower);
    if (expectLower) assert(b.set_opcode == SHENG_BATTMGR_OP_USB_SET && b.set_property == 5 && b.set_value == cap);
}
int main() {
    Cover io;
    KeyboardService service;
    service.recovering = true;
    for (int i=0;i<7;++i) {
        service.step(io);
        assert(service.recovering && service.recoveryDue > io.ms && service.recoveryDue-io.ms <= 32000);
        io.ms = service.recoveryDue;
    }
    service.step(io);
    assert(!service.recovering && !io.votes);
    io.ms = service.powerDue;
    service.step(io);
    assert(io.votes == 1 && !io.present && !service.recovering);
    io.present = true;
    io.responsive = false;
    for (int i=0;i<3;++i) {io.ms=service.powerDue; service.step(io);}
    assert(service.recovering && io.releases == 1);
    io.ms=service.recoveryDue;
    service.step(io);
    assert(!service.recovering && !service.powerFailures);
    error=EIO; failures=2;
    assert(!acquireAudioRail() && calls==3 && elapsed==30);
    failures=9; calls=elapsed=0;
    assert(acquireAudioRail()==EIO && calls==4 && elapsed==70);
    error=ENOMEM; calls=elapsed=0;
    assert(acquireAudioRail()==ENOMEM && calls==1 && !elapsed);
    for (int t=0;t<=8;++t) charger(t,500000,0,false);
    charger(1,500000,900000,false);
    charger(1,900000,500000,true);
    charger(2,900000,500000,false);
    Port p;
    sheng_battmgr_init(&p.bm);
    p.auth.enabled = 1;
    p.auth.crypto.random = [](void *, uint32_t) {assert(false);};
    p.auth.crypto.hmac = [](const uint8_t *,uint32_t,const uint8_t *,uint32_t,uint8_t *) {assert(false);};
    p.chargePort.status_valid=1;
    p.chargePort.state=kUcsiReady;
    p.chargePort.status=1u<<19;
    p.observeCable(); assert(p.auth.state==ChargeIdle);
    p.chargePort.status |= 3u<<16 | 1u<<20;
    p.observeCable(); assert(p.auth.state==ChargeIdle);
    p.chargePort.status &= ~(1u<<20);
    p.observeCable(); assert(p.auth.state==ChargeGaugeCheck);
    p.chargePort.status=0;
    p.observeCable(); assert(p.auth.state==ChargeIdle);
}
'''
with tempfile.TemporaryDirectory() as tmp:
    flags = ['-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined', '-I', str(package)]
    objects = []
    for stem in ('ShengBattmgr', 'ShengChargeAuth'):
        obj = Path(tmp) / (stem + '.o')
        subprocess.run(['clang', '-std=c11', *flags, '-c', package / (stem + '.c'), '-o', obj], check=True)
        objects.append(obj)
    binary = Path(tmp) / 'field'
    subprocess.run(['clang++', '-std=c++17', *flags, '-I', package.parent / 'drivers/QcomDwc3',
                    *objects, '-xc++', '-', '-o', binary], input=program, text=True, check=True)
    subprocess.run([binary], check=True)
print('PASS cover recovery, L7B backoff, charger limits and PD sink detection')
