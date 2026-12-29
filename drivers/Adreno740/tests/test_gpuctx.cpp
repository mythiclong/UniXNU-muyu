/* SPDX-License-Identifier: MIT */
/* The GPU context's kernel buffers over a software SMMU register peer: the bring-up declares them synchronized, a process address
 * space maps and unmaps all of them without CPU cache maintenance, and the one store the driver makes through its own mapping
 * (the table-switch probe) is cleaned where it is made. gpu-maint-all=1 gives the maintenance at every map and unmap back. */
#include "XnuMemoryFixture.h"
#include "NativeAdrenoGpuContext.h"
#include <cstdio>
#include <cstring>
#include <vector>
#define CHECK(x) do {if(!(x)){std::fprintf(stderr,"line %d: %s\n",__LINE__,#x);std::exit(1);}}while(0)
IOReturn NativeAdrenoQueryCpu4K(NativeAdrenoCpuState *state)
{CHECK(state);*state={};return kIOReturnSuccess;}
/* Maintenance through a kernel mapping: every call, with its operation and size. */
struct Call {void *mapping;size_t bytes;unsigned op;};
static std::vector<Call> calls;
IOReturn NativeAdrenoMaintainOwnedPages(void *mapping,size_t bytes,NativeAdrenoCacheOperation op)
{CHECK(mapping && bytes && op<=NativeAdrenoInvalidate);calls.push_back({mapping,bytes,(unsigned)op});return kIOReturnSuccess;}
#define SMMU_BYTES 0x40000
alignas(8) static uint32_t mmio[SMMU_BYTES/4];
static void reset()
{
    std::memset(mmio,0,sizeof(mmio));
    mmio[0]=0x002f0406;mmio[0x20/4]=0x4c017e18;mmio[0x24/4]=0x40000016;mmio[0x28/4]=0x1433;
    for(unsigned i=0;i<24;++i)mmio[(0xc00+4*i)/4]=0x20000;   /* every S2CR FAULT, every SMR invalid */
}
static int read32(void *,size_t at,uint32_t *v){CHECK(at%4==0 && at<=SMMU_BYTES-4);*v=mmio[at/4];return 0;}
static int read64(void *,size_t at,uint64_t *v){CHECK(at%8==0 && at<=SMMU_BYTES-8);std::memcpy(v,mmio+at/4,8);return 0;}
static int write32(void *,size_t at,uint32_t v)
{
    CHECK(at%4==0 && at<=SMMU_BYTES-4);
    if((at&0xfff)==0x58 && at>=0x20000) {mmio[at/4]&=~v;return 0;}   /* context FSR is write-one-to-clear */
    mmio[at/4]=v;return 0;
}
static int write64(void *,size_t at,uint64_t v){CHECK(at%8==0 && at<=SMMU_BYTES-8);std::memcpy(mmio+at/4,&v,8);return 0;}
static int barrier(void *){return 0;}
/* How many of the calls from `first` on were made on one of the context's buffers, and with which operation. */
static unsigned onBuffers(const NativeAdrenoGpuContext &context,size_t first,unsigned op)
{
    unsigned found=0;
    for(size_t c=first;c<calls.size();++c)for(unsigned i=0;i<GpuBufferCount;++i)
        if(calls[c].mapping==context.buffer(i).mapping() && calls[c].op==op)++found;
    return found;
}
#if __has_include("HostCpProbe.inc")
#include "NativeAdrenoSubmit.h"
#include "ArmSmmu4KMmio.h"
// The real MMIO binding is arm64-only. This fixture must only access its register peer.
extern "C" ArmSmmu4KStatus ArmSmmu4KBindMmio(ArmSmmu4KMmio *,ArmSmmu4KIo *) {std::abort();}
extern "C" boolean_t PE_parse_boot_argn(const char *,void *,int);
extern "C" volatile uint32_t native_adreno_table_switches[8];
extern "C" volatile uint64_t native_adreno_vm_drain[3];
static volatile uint32_t native_adreno_cp_aperture[4],native_adreno_cp_image[22],native_adreno_cp_check[6];
static struct {
    NativeAdrenoGpuContext *context;
    NativeAdrenoVm *vm;
    NativeAdrenoSubmit *submit;
    NativeAdrenoRingClock clock;
} g;
#include "HostCpProbe.inc"

enum Probe { Success, WrongAsid, Fault, Timeout };
static uint32_t commands[8192],timestamps[1024],regs[65536];
static uint64_t now;
static int executeProbe(void *cookie)
{
    now+=1000;
    const auto scenario=*static_cast<Probe *>(cookie);
    for(unsigned i=0;i<64;++i) {
        if((commands[i]>>28)!=7 || ((commands[i]>>16)&127)!=0x53)continue;
        CHECK((commands[i]&0x3fff)==4 && commands[i+2]>>16==16 && !commands[i+3] && !commands[i+4]);
        CHECK(((commands[i+5]>>16)&127)==0x17 && commands[i+6]==0x80000001u);
        uint64_t table=commands[i+1]|(uint64_t(commands[i+2])<<32);
        if(scenario==WrongAsid)table^=1ull<<48;
        std::memcpy(mmio+0x20020/4,&table,8);
        if(scenario==Fault)mmio[0x20058/4]=2;
        if(scenario!=Timeout)timestamps[1]=1;
        return 0;
    }
    CHECK(false);return 1;
}
static void probeTables(NativeAdrenoGpuContext &context,Probe scenario)
{
    NativeAdrenoRing ring;
    NativeAdrenoSubmit submit;
    NativeAdrenoRingIo io{nullptr,
        [](void *,uint32_t r,uint32_t v){regs[r]=v;return 0;},
        [](void *,uint32_t r,uint32_t *v){*v=regs[r];return 0;},barrier,nullptr,nullptr};
    NativeAdrenoRingCache cache{nullptr,[](void *,const volatile uint32_t *,size_t){return 0;},
        [](void *,volatile uint32_t *,size_t){return 0;}};
    CHECK(!ring.attach(&io,&cache,commands,sizeof commands,GpuRingIova,timestamps,sizeof timestamps,GpuMemptrsIova));
    CHECK(!submit.attach(context.vm(),&ring));
    g={&context,context.vm(),&submit,{&scenario,[](void *){return now;},executeProbe}};
    native_adreno_cp_aperture[0]=1;
    configureTables();
    CHECK(!submit.poisoned() && !submit.preemption() && ring.lastSubmitted()==1 && !ring.tablePending());
    CHECK(submit.tableMode()==(scenario==Success?2u:1u) && native_adreno_cp_aperture[3]==submit.tableMode());
    CHECK((native_adreno_cp_aperture[2]==0)==(scenario==Success));
    uint64_t seen=0;
    CHECK(!context.readTtbr0(&seen));
    if(scenario==Timeout) {
        CHECK(submit.outstanding()==1 && context.liveVms()==1 && seen>>48==16);
        // A late completion allows the CPU path to continue. Keep the old ASID reserved.
        timestamps[1]=1;
    } else {
        CHECK(!submit.outstanding() && !context.liveVms() && seen==context.vm()->ttbr0());
        CHECK(!mmio[0x20058/4] && mmio[0x20610/4]==16 && mmio[0x207f0/4]==UINT32_MAX);
    }
    if(scenario!=Success) {
        const auto packets=native_adreno_table_switches[0];
        NativeAdrenoProcessVm *next=nullptr;
        CHECK(!context.createVm(&next) && next->vm()->ttbr0()>>48==(scenario==Timeout?17u:16u));
        NativeAdrenoSubmitBuffer ib{};
        uint32_t fence=0;
        CHECK(!context.probeBuffer(next,&ib.handle,&ib.iova,&ib.bytes));
        CHECK(!submit.submit(next->vm(),&ib,1,0,&fence,&g.clock));
        CHECK(!context.readTtbr0(&seen) && seen==next->vm()->ttbr0() && native_adreno_table_switches[0]==packets);
        timestamps[1]=fence;
        CHECK(!submit.forgetVm(next->vm(),&g.clock,1000) && !context.destroyVm(next));
        return;
    }
    NativeAdrenoProcessVm *a=nullptr,*b=nullptr;
    CHECK(!context.createVm(&a) && !context.createVm(&b));
    CHECK(a->vm()->ttbr0()>>48==16 && b->vm()->ttbr0()>>48==17);
    const auto drains=native_adreno_vm_drain[0];
    const auto packets=native_adreno_table_switches[0];
    uint32_t fence=0;
    for(auto *space:{a,b,b,a}) {
        NativeAdrenoSubmitBuffer ib{};
        CHECK(!context.probeBuffer(space,&ib.handle,&ib.iova,&ib.bytes));
        CHECK(!submit.submit(space->vm(),&ib,1,0,&fence,&g.clock));
    }
    CHECK(submit.outstanding()==4 && fence==5 && native_adreno_table_switches[0]==packets+3);
    CHECK(native_adreno_vm_drain[0]==drains);
    timestamps[1]=fence;
    CHECK(!submit.forgetVm(a->vm(),&g.clock,1000) && !context.destroyVm(a) && !context.destroyVm(b));
}
#endif
int main()
{
    const ArmSmmu4KIo io{mmio,SMMU_BYTES,read32,read64,write32,write64,barrier};
    const unsigned slots[2]={0,1};const uint16_t sids[2]={0,UINT16_MAX}; // muyu routes user SID 0 only
    native_adreno_maint_all=0;
    reset();
    static NativeAdrenoGpuContext context;
    NativeAdrenoGmuContextReport report;
    CHECK(context.bringUp(&io,0,2,slots,sids,nullptr,&report)==kIOReturnSuccess && context.ready());
    size_t kib=0;
    for(unsigned i=0;i<GpuBufferCount;++i) {CHECK(context.buffer(i).synchronized());kib+=context.buffer(i).bytes()>>10;}
    CHECK(kib==8548);   /* what every submission used to clean and invalidate in each process table */
    /* Each buffer: the zero fill cleaned, then cleaned and dropped as it is declared; the map into the kernel table adds nothing. */
    CHECK(onBuffers(context,0,NativeAdrenoClean)==GpuBufferCount && onBuffers(context,0,NativeAdrenoCleanInvalidate)==GpuBufferCount &&
        onBuffers(context,0,NativeAdrenoInvalidate)==0);
    constexpr unsigned shared=GpuBufferCount+1; // includes the read-only zero page
    CHECK(native_adreno_sync_skips[0]==shared);
    CHECK(context.enableSwitching()==kIOReturnSuccess);
    /* A process address space maps every buffer at its fixed address and no CPU cache line is touched for it. */
    NativeAdrenoProcessVm *space=nullptr;
    size_t mark=calls.size();
    CHECK(context.createVm(&space)==kIOReturnSuccess && space && space->vm() && space->vm()->objectCount()==shared);
    for(unsigned op=NativeAdrenoClean;op<=NativeAdrenoInvalidate;++op)CHECK(onBuffers(context,mark,op)==0);
    CHECK(native_adreno_sync_skips[0]==2*shared);
    /* A submission's pass over that table: nothing to visit, twelve mappings left alone. */
    const uint64_t left=native_adreno_maint_kind[NativeAdrenoKindDriver][2],visited=native_adreno_maint_walk[1];
    mark=calls.size();
    CHECK(space->vm()->publishMapped()==kIOReturnSuccess && calls.size()==mark);
    CHECK(native_adreno_maint_kind[NativeAdrenoKindDriver][2]==left+shared && native_adreno_maint_walk[1]==visited);
    /* The probe's store goes through the kernel's mapping of the scratch page: that page is cleaned there. */
    uint64_t handle=0,iova=0;size_t bytes=0;
    mark=calls.size();
    CHECK(context.probeBuffer(space,&handle,&iova,&bytes)==kIOReturnSuccess && handle && iova==GpuScratchIova+0xF00 && bytes==4);
    CHECK(calls.size()==mark+1 && calls[mark].mapping==context.buffer(4).mapping() && calls[mark].bytes==GpuPageBytes &&
        calls[mark].op==NativeAdrenoClean);
    CHECK(static_cast<const uint32_t *>(context.buffer(4).mapping())[0xF00/4]!=0);
    /* Its teardown unmaps them without invalidating: ten are writable, the SQE is not. */
    mark=calls.size();
    CHECK(context.destroyVm(space)==kIOReturnSuccess && onBuffers(context,mark,NativeAdrenoInvalidate)==0);
    CHECK(native_adreno_sync_skips[1]==GpuBufferCount-1 && context.liveVms()==0);
    /* The comparison: every map cleans and invalidates what the GPU may write (and cleans the read-only SQE), every unmap
     * invalidates the writable ones. */
    native_adreno_maint_all=1;
    mark=calls.size();
    CHECK(context.createVm(&space)==kIOReturnSuccess);
    CHECK(onBuffers(context,mark,NativeAdrenoCleanInvalidate)==GpuBufferCount-1 && onBuffers(context,mark,NativeAdrenoClean)==1);
    mark=calls.size();
    CHECK(space->vm()->publishMapped()==kIOReturnSuccess && onBuffers(context,mark,NativeAdrenoCleanInvalidate)==GpuBufferCount);
    mark=calls.size();
    CHECK(context.destroyVm(space)==kIOReturnSuccess && onBuffers(context,mark,NativeAdrenoInvalidate)==GpuBufferCount-1);
    native_adreno_maint_all=0;
#if __has_include("HostCpProbe.inc")
    for(auto result:{Success,WrongAsid,Fault,Timeout})probeTables(context,result);
    std::puts("PASS CP NOP, queued VM changes, ASID reuse, wrong ASID, fault and timeout fallback");
#endif
    std::printf("PASS: GPU context bring-up declares its 11 buffers (8548 KiB) synchronized; a process address space maps, submits over "
        "and unmaps them with no CPU cache maintenance; the probe cleans the page it stored into; gpu-maint-all restores the passes\n");
}
IOReturn NativeAdrenoSetPagesCacheMode(const NativeAdrenoPhysicalSpan *spans,size_t count,bool){return spans && count?kIOReturnSuccess:kIOReturnBadArgument;}
IOReturn NativeAdrenoReassertWriteCombined(const NativeAdrenoPhysicalSpan *spans,size_t count,uint32_t *reset)
{return spans && count && reset?kIOReturnSuccess:kIOReturnBadArgument;}
IOReturn NativeAdrenoMaintainPhysicalPages(uint64_t physical,size_t bytes,NativeAdrenoCacheOperation op)
{
    if(!physical || !bytes || ((physical|bytes)&4095) || op>NativeAdrenoInvalidate)std::abort();
    ++fixture.physical_calls;fixture.physical_bytes+=bytes;return kIOReturnSuccess;
}
