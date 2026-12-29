"""Exercise the actual boot-argument paths for muyu cursor slots and boost tails."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
ufs = (root / 'drivers/ShengUfs/NativeUfs.cpp').read_text()
display = (root / 'drivers/GopFramebuffer/NativeLegacyDisplay.cpp').read_text()
cpu = (root / 'package/CpuFreqProbe.cpp').read_text()
gpu = (root / 'package/GpuPowerProbe.cpp').read_text()


def section(text, start, end):
    at = text.index(start)
    return text[at:text.index(end, at)]


program = r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <map>
#include <string>
static std::map<std::string,unsigned> args;
static bool PE_parse_boot_argn(const char *name, unsigned *out, size_t) {
    auto it=args.find(name);
    if(it==args.end())return false;
    *out=it->second;return true;
}
constexpr unsigned kDpuPanelSlots=4,kDpuExternalSlots=6;
static unsigned gDpuExternalCount;
static bool gDpuCursor;
static unsigned mapDpuSlot(unsigned index,const uint64_t *,unsigned){return index;}
unsigned slotCount(){
''' + section(ufs, '  unsigned allocateExternal = 0;', '  const size_t bytes = (2 + slots') + r'''
    return slots;
}
''' + section(ufs, 'extern "C" uint32_t uke_ufs_dpu_map_external', 'extern "C" int native_ufs_part_find') + section(
    display, '    static bool hwCursorWanted()', '    bool startCursor()') + section(
    gpu, 'unsigned bootArg(', 'volatile uint32_t gMetalStage') + r'''
void checkTails(unsigned boost,unsigned frame,unsigned idle,unsigned gpuBoost){
    unsigned gBoostMs,gFrameMs,gFramePct,gHidBoost;
    uint64_t boostAbs;
    auto nanoseconds_to_absolutetime=[](uint64_t n,uint64_t *out){*out=n;};
''' + section(cpu, '    unsigned mode = 0, capMHz', '    gFloorKHz =') + section(
    gpu, '    unsigned idleMs = bootArg(', '    unsigned maxC =') + section(
    gpu, '    nanoseconds_to_absolutetime((uint64_t)bootArg("sheng-gpu-dcvs-boost-ms"',
    '    nanoseconds_to_absolutetime(50000000ull, &wakeAbs)') + r'''
    assert(gBoostMs==boost && gFrameMs==frame && gFramePct==85 && gHidBoost==1);
    assert(idleMs==idle && boostAbs==gpuBoost*1000000ull);
}
int main(){
    checkTails(350,200,200,200);
    args={{"cpufreq-boost-ms",1200},{"cpufreq-frame-ms",400},{"gpu-dcvs-idle-ms",400},{"gpu-dcvs-boost-ms",600}};
    checkTails(1200,400,400,600);
    args["sheng-gpu-dcvs-boost-ms"]=55;args["sheng-gpu-dcvs-idle-ms"]=1;
    checkTails(1200,400,80,55);
    args.clear();
    assert(1018+sizeof(" hc=1")-1==1023);
    for(unsigned mode=0; mode<=3; ++mode)for(unsigned dp=0;dp<=1;++dp)for(unsigned hc=0;hc<=1;++hc){
        args={{"dpu-scanout",mode},{"uke-dp-ext-buffers",dp},{"hc",hc}};
        const bool enabled=mode==2 && hc;
        assert(slotCount()==4+6*dp+enabled && hwCursorWanted()==bool(hc));
        for(unsigned i=0;i<6;++i)assert(uke_ufs_dpu_map_external(i,nullptr,0)==(dp?4+i:0));
        assert(uke_ufs_dpu_map_external(6,nullptr,0)==(enabled?4+6*dp:0));
        assert(!uke_ufs_dpu_map_external(6,nullptr,513) && !uke_ufs_dpu_map_external(7,nullptr,0));
    }
    args={{"dpu-scanout",2}}; assert(!hwCursorWanted() && slotCount()==4);
    args["dpu-hw-cursor"]=1; assert(hwCursorWanted() && slotCount()==5);
    args["hc"]=0; assert(!hwCursorWanted() && slotCount()==4);
    args["hc"]=1;args["uke-dp-dpu"]=1;assert(!hwCursorWanted());
    puts("PASS: cursor gate, slot isolation, CPU/GPU boost defaults and overrides");
}
'''

with tempfile.TemporaryDirectory() as tmp:
    binary = Path(tmp) / 'muyu-perf'
    subprocess.run(['clang++', '-std=c++17', '-fsanitize=address,undefined', '-xc++', '-', '-o', str(binary)],
                   input=program, text=True, check=True)
    subprocess.run([binary], check=True)
