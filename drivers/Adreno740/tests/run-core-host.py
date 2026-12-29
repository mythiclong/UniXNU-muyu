#!/usr/bin/env python3
"""Run core regressions with ASan/UBSan; poisoned-device fixtures retain quarantined memory."""
from pathlib import Path
import subprocess,os,sys
watch_only=sys.argv[1:]==['--display-watch']
root=Path(__file__).resolve().parents[3];kit=root/'drivers/Adreno740';out=root/'build/upstream-seven-tests/adreno';out.mkdir(parents=True,exist_ok=True)
inc=out/'include'
for n in ['IOKit/IOTypes.h','IOKit/IOReturn.h','IOKit/IOBufferMemoryDescriptor.h','IOKit/IOLib.h','kern/task.h','sys/resource_private.h','IOKit/IOMemoryDescriptor.h']:
 p=inc/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('#include "XnuMemoryFixture.h"\n')
flags=['-O1','-g','-Wall','-Wextra','-Werror','-Wno-missing-designated-field-initializers','-fsanitize=address,undefined','-fno-omit-frame-pointer']
kits=root/'kits' if (root/'kits/ArmSmmu4K').is_dir() else root.parent/'UniXNU/kits'
smmu=kits/'ArmSmmu4K';pm4=kits/'AdrenoPM4'
objects=[]
for src in [smmu/(s+'.c') for s in ['ArmSmmu4KContext','ArmSmmu4KProgram','ArmSmmu4KLive','ArmSmmu4KStreams']]+[pm4/'AdrenoPM4.c']:
 obj=out/(src.stem+'.o');subprocess.run(['clang','-std=c11',*flags,'-c',str(src),'-o',str(obj)],check=True);objects.append(obj)
common=[kit/(s+'.cpp') for s in ['NativeAdrenoMemory','NativeAdrenoSmmuMemory','NativeAdrenoVm','NativeAdrenoRing','NativeAdrenoSubmit','NativeAdrenoPreempt','NativeAdrenoUserClient','NativeAdrenoTimer','NativeAdrenoProfile']]+[kit/'tests/HostKernelHooks.cpp']
publish=(kit/'NativeAdrenoPublish.cpp').read_text()
board=root/'package' if (root/'package/UkeDpu9Sysctl.c').is_file() else root/'kits/uke'
sysctl=(board/'UkeDpu9Sysctl.c').read_text()
(inc/'HostAdmission.inc').write_text(
    publish[publish.index('static IOReturn awaitAdmission('):publish.index('static_assert(uint32_t(kIOReturnAborted)')]+
    publish[publish.index('extern "C" int native_adreno_ring_report('):publish.index('extern "C" bool native_adreno_fences_detail(')]+
    sysctl[sysctl.index('static int uke_gpu_ring_sysctl '):sysctl.index('SYSCTL_PROC(_kern, OID_AUTO, unixnu_gpu_ring')])
if not watch_only:
 (inc/'HostScanout.inc').write_text(publish[publish.index('static_assert(uint32_t(kIOReturnAborted)'):publish.index('static IOReturn runCore(',publish.index('static IOReturn dispatchWithScanoutWait('))])
 # Exercise the actual publication gate without the IOKit service dependencies.
 (inc/'HostCpProbe.inc').write_text(
     publish[publish.index('static unsigned tableMode()'):publish.index("/* The fence waiters' wake path")]+
     publish[publish.index('static IOReturn checkCpSwitch()'):publish.index("/* The GPU interrupt's side of a preemption switch")])

for src in common:
 if watch_only and src.stem=='NativeAdrenoUserClient':continue
 obj=out/(src.stem+'.o');subprocess.run(['clang++','-std=c++23',*flags,*[str(v) for p in [inc,kit/'tests',kit,smmu,pm4] for v in ['-I',p]],'-c',str(src),'-o',str(obj)],check=True);objects.append(obj)
for name in (['test_submit'] if watch_only else ['test_submit','test_userclient','test_vm','test_maintenance','test_obs3_manifest','test_gpuctx','test_ring','test_preempt']):
 binary=out/name
 link=objects
 if name=='test_userclient':
    link=objects+['-DSHENG_DPU9_HOST_TEST=1','-I',root/'drivers/GopFramebuffer','-I',root/'kits/Sm8550Dpu9','-I',board]
 if name=='test_gpuctx':link=objects+[kit/'NativeAdrenoGpuContext.cpp',kit/'NativeAdrenoSmmuContext.cpp']
 if name in ('test_ring','test_preempt'):link=[out/'NativeAdrenoRing.o',out/'NativeAdrenoPreempt.o',out/'AdrenoPM4.o']
 cmd=['clang++','-std=c++23',*flags,*[str(v) for p in [inc,kit/'tests',kit,smmu,pm4] for v in ['-I',p]],str(kit/'tests'/f'{name}.cpp'),*[str(o) for o in link],'-o',str(binary)]
 subprocess.run(cmd,check=True);run=subprocess.run([str(binary)]+(['--display-watch'] if watch_only else []),capture_output=True,text=True,env=dict(os.environ,ASAN_OPTIONS="detect_leaks=0"));(out/(name+'.log')).write_text(run.stdout+run.stderr);print(name,run.returncode,run.stdout[-2000:],run.stderr[-1500:],flush=True)
 if run.returncode:raise SystemExit(run.returncode)
