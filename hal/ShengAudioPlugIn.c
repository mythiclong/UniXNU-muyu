// SPDX-License-Identifier: BSD-2-Clause-Patent
// Output-only AudioServerPlugIn for the ShengAudio shared-memory ABI.
#include <CoreAudio/AudioServerPlugIn.h>
#include <CoreFoundation/CFPlugInCOM.h>
#include <IOKit/IOKitLib.h>
#include <mach/mach_time.h>
#include <math.h>
#include <pthread.h>
#include <stdatomic.h>
#include <string.h>
#include <unistd.h>
#include "ShengAudioAbi.h"

typedef AudioServerPlugInDriverRef Driver;
typedef AudioServerPlugInClientInfo Client;
typedef AudioServerPlugInIOCycleInfo Cycle;
typedef AudioObjectPropertyAddress Address;
enum { Plugin = kAudioObjectPlugInObject, Device, Stream, Volume, Mute };
#define UID CFSTR("org.unixnu.ShengAudio.muyu.speakers")
#define UNUSED __attribute__((unused))
static AudioServerPlugInDriverInterface methods;
static AudioServerPlugInDriverInterface *driver = &methods;
static AudioServerPlugInHostRef host;
static io_connect_t connection;
static ShengAudioControl *control;
static int16_t *ring;
static _Atomic UInt32 clients, refs, muted;
static _Atomic UInt32 enabled = 1;
static _Atomic float scalar = 0.5f;
static pthread_mutex_t lifecycle = PTHREAD_MUTEX_INITIALIZER;
static const AudioStreamBasicDescription format = {
    SHENG_AUDIO_RATE, kAudioFormatLinearPCM, kAudioFormatFlagsNativeFloatPacked, 8, 1, 8, 2, 32, 0
};

static ULONG addRef(void *self UNUSED) { return ++refs; }
static ULONG release(void *self UNUSED) { return --refs; }
static HRESULT query(void *self, REFIID id, LPVOID *out) {
    if (!out) return E_POINTER;
    *out = NULL;
    CFUUIDRef uuid = CFUUIDCreateFromUUIDBytes(NULL, id);
    bool supported = CFEqual(uuid, IUnknownUUID) || CFEqual(uuid, kAudioServerPlugInDriverInterfaceUUID);
    CFRelease(uuid);
    if (!supported) return E_NOINTERFACE;
    addRef(self);
    *out = &driver;
    return S_OK;
}

__attribute__((visibility("default")))
void *ShengAudioFactory(CFAllocatorRef allocator UNUSED, CFUUIDRef type) {
    if (!type || !CFEqual(type, kAudioServerPlugInTypeUUID)) return NULL;
    addRef(NULL);
    return &driver;
}

static OSStatus initialize(Driver self UNUSED, AudioServerPlugInHostRef server) {
    if (control) return noErr;
    io_service_t service = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching(SHENG_AUDIO_CLASS));
    if (!service) return kAudioHardwareNotRunningError;
    kern_return_t kr = IOServiceOpen(service, mach_task_self(), 0, &connection);
    IOObjectRelease(service);
    if (kr != KERN_SUCCESS) return kAudioHardwareNotRunningError;
    mach_vm_address_t address[3] = {0};
    const size_t minimum[] = {sizeof(ShengAudioControl), SHENG_AUDIO_RING_FRAMES*4, SHENG_AUDIO_RING_FRAMES*2};
    for (unsigned i = 0; i < 3; ++i) {
        mach_vm_size_t size = 0;
        if (IOConnectMapMemory64(connection, i, mach_task_self(), &address[i], &size, kIOMapAnywhere) ||
            !address[i] || size < minimum[i]) goto fail;
    }
    ShengAudioControl *c = (void *)address[ShengAudioMemoryControl];
    if (__atomic_load_n(&c->magic, __ATOMIC_ACQUIRE) != SHENG_AUDIO_MAGIC || c->version != SHENG_AUDIO_VERSION ||
        c->rate != SHENG_AUDIO_RATE || c->out_channels != 2 || c->ring_frames != SHENG_AUDIO_RING_FRAMES ||
        !c->ticks_per_frame_q32 || !c->period_frames || c->period_frames > c->ring_frames / 4 ||
        c->lead_frames > c->ring_frames / 2 || !(c->state & ShengAudioOutputReady)) goto fail;
    host = server;
    control = c;
    ring = (int16_t *)address[ShengAudioMemoryOutput];
    return noErr;
fail:
    for (unsigned i = 0; i < 3; ++i) if (address[i]) IOConnectUnmapMemory64(connection, i, mach_task_self(), address[i]);
    IOServiceClose(connection);
    connection = IO_OBJECT_NULL;
    return kAudioHardwareNotRunningError;
}

static OSStatus create(Driver d UNUSED, CFDictionaryRef desc UNUSED, const Client *c UNUSED, UInt32 *id UNUSED) {
    return kAudioHardwareUnsupportedOperationError;
}
static OSStatus destroy(Driver d UNUSED, UInt32 id UNUSED) { return kAudioHardwareUnsupportedOperationError; }
static OSStatus client(Driver d UNUSED, UInt32 id, const Client *c UNUSED) {
    return id == Device ? noErr : kAudioHardwareBadDeviceError;
}
static OSStatus change(Driver d UNUSED, UInt32 id, UInt64 action UNUSED, void *info UNUSED) {
    return id == Device ? noErr : kAudioHardwareBadDeviceError;
}

static float unit(float v) { return fminf(1, fmaxf(0, v)); }
static float toDB(float v) { return unit(v)*60 - 60; }
static float fromDB(float v) { return unit((v + 60)/60); }

// HasProperty, size and reads all use the same object/scope table. A NULL
// destination asks for size only, including for empty input and box lists.
static OSStatus readProperty(UInt32 id, const Address *a, UInt32 qs, const void *q,
                             UInt32 capacity, UInt32 *size, void *dst) {
    if (id < Plugin || id > Mute) return kAudioHardwareBadObjectError;
    if (a->mElement != kAudioObjectPropertyElementMain) return kAudioHardwareUnknownPropertyError;
    const bool input = a->mScope == kAudioObjectPropertyScopeInput;
    const UInt32 key = a->mSelector;
    UInt32 values[] = {Stream, Volume, Mute};
    UInt32 word = 0;
    Float32 f = 0;
    Float64 rate = SHENG_AUDIO_RATE;
    AudioValueRange range = {rate, rate};
    AudioStreamRangedDescription available = {format, range};
    CFStringRef string = NULL;
    const void *data = &word;
    *size = sizeof word;
    switch (key) {
    case kAudioObjectPropertyBaseClass:
        word = id == Volume ? kAudioLevelControlClassID : id == Mute ? kAudioBooleanControlClassID : kAudioObjectClassID;
        break;
    case kAudioObjectPropertyClass:
        word = (UInt32[]){0,kAudioPlugInClassID,kAudioDeviceClassID,kAudioStreamClassID,kAudioVolumeControlClassID,kAudioMuteControlClassID}[id];
        break;
    case kAudioObjectPropertyOwner: word = id == Plugin ? kAudioObjectUnknown : id == Device ? Plugin : Device; break;
    case kAudioObjectPropertyManufacturer: string = CFSTR("Xiaomi"); break;
    case kAudioObjectPropertyName:
        string = id == Plugin ? CFSTR("ShengAudio") : id == Volume ? CFSTR("Volume") : id == Mute ? CFSTR("Mute") : CFSTR("Xiaomi Pad 7 Pro Speakers");
        break;
    case kAudioObjectPropertyOwnedObjects:
        if (id == Plugin) word = Device;
        else if (id == Device && !input) { data = values; *size = sizeof values; }
        else *size = 0;
        break;
    default:
        if (id == Plugin) switch (key) {
        case kAudioPlugInPropertyBundleID: string = CFSTR("org.unixnu.ShengAudio"); break;
        case kAudioPlugInPropertyResourceBundle: string = CFSTR(""); break;
        case kAudioPlugInPropertyDeviceList: word = Device; break;
        case kAudioPlugInPropertyBoxList: case kAudioPlugInPropertyClockDeviceList: *size = 0; break;
        case kAudioPlugInPropertyTranslateUIDToDevice:
            if (dst && (!q || qs != sizeof(CFStringRef))) return kAudioHardwareBadPropertySizeError;
            if (dst && *(CFStringRef const *)q && CFEqual(*(CFStringRef const *)q, UID)) word = Device;
            break;
        default: return kAudioHardwareUnknownPropertyError;
        } else if (id == Device) switch (key) {
        case kAudioDevicePropertyDeviceUID: string = UID; break;
        case kAudioDevicePropertyModelUID: string = CFSTR("Xiaomi.muyu"); break;
        case kAudioDevicePropertyTransportType: word = kAudioDeviceTransportTypeBuiltIn; break;
        case kAudioDevicePropertyRelatedDevices: word = Device; break;
        case kAudioDevicePropertyClockDomain: case kAudioDevicePropertyIsHidden: break;
        case kAudioDevicePropertyDeviceIsAlive: word = control && (control->state & ShengAudioOutputReady); break;
        case kAudioDevicePropertyClockIsStable: word = 1; break;
        case kAudioDevicePropertyDeviceIsRunning: word = clients != 0; break;
        case kAudioDevicePropertyDeviceCanBeDefaultDevice:
        case kAudioDevicePropertyDeviceCanBeDefaultSystemDevice: word = !input; break;
        case kAudioDevicePropertyLatency: word = input ? 0 : 3 * control->period_frames; break;
        case kAudioDevicePropertySafetyOffset: word = input ? 0 : control->lead_frames; break;
        case kAudioDevicePropertyStreams: word = Stream; if (input) *size = 0; break;
        case kAudioObjectPropertyControlList: data = values+1; *size = input ? 0 : 2*sizeof(UInt32); break;
        case kAudioDevicePropertyNominalSampleRate: data = &rate; *size = sizeof rate; break;
        case kAudioDevicePropertyAvailableNominalSampleRates: data = &range; *size = sizeof range; break;
        case kAudioDevicePropertyZeroTimeStampPeriod: word = control->period_frames; break;
        case kAudioDevicePropertyPreferredChannelsForStereo:
            if (input) return kAudioHardwareUnknownPropertyError;
            values[0] = 1; values[1] = 2; data = values; *size = 2*sizeof(UInt32); break;
        default: return kAudioHardwareUnknownPropertyError;
        } else if (id == Stream) switch (key) {
        case kAudioStreamPropertyIsActive: word = enabled; break;
        case kAudioStreamPropertyDirection: case kAudioStreamPropertyLatency: break;
        case kAudioStreamPropertyTerminalType: word = kAudioStreamTerminalTypeSpeaker; break;
        case kAudioStreamPropertyStartingChannel: word = 1; break;
        case kAudioStreamPropertyVirtualFormat: case kAudioStreamPropertyPhysicalFormat:
            data = &format; *size = sizeof format; break;
        case kAudioStreamPropertyAvailableVirtualFormats: case kAudioStreamPropertyAvailablePhysicalFormats:
            data = &available; *size = sizeof available; break;
        default: return kAudioHardwareUnknownPropertyError;
        } else if (key == kAudioControlPropertyScope) word = kAudioObjectPropertyScopeOutput;
        else if (key == kAudioControlPropertyElement) word = kAudioObjectPropertyElementMain;
        else if (id == Mute && key == kAudioBooleanControlPropertyValue) word = muted;
        else if (id == Volume) {
            data = &f;
            switch (key) {
            case kAudioLevelControlPropertyScalarValue: f = scalar; break;
            case kAudioLevelControlPropertyDecibelValue: f = toDB(scalar); break;
            case kAudioLevelControlPropertyDecibelRange: range = (AudioValueRange){-60, 0}; data = &range; *size = sizeof range; break;
            case kAudioLevelControlPropertyConvertScalarToDecibels:
            case kAudioLevelControlPropertyConvertDecibelsToScalar:
                if (dst && capacity >= sizeof f) {
                    memcpy(&f, dst, sizeof f);
                    f = key == kAudioLevelControlPropertyConvertScalarToDecibels ? toDB(f) : fromDB(f);
                }
                break;
            default: return kAudioHardwareUnknownPropertyError;
            }
        } else return kAudioHardwareUnknownPropertyError;
    }
    if (string) { data = &string; *size = sizeof string; }
    if (dst) {
        if (capacity < *size) return kAudioHardwareBadPropertySizeError;
        if (string) CFRetain(string);
        memcpy(dst, data, *size);
    }
    return noErr;
}

static Boolean has(Driver d UNUSED, UInt32 id, pid_t pid UNUSED, const Address *a) {
    UInt32 size;
    return readProperty(id, a, 0, NULL, 0, &size, NULL) == noErr;
}
static OSStatus writable(Driver d, UInt32 id, pid_t pid, const Address *a, Boolean *yes) {
    if (!has(d, id, pid, a)) return kAudioHardwareUnknownPropertyError;
    UInt32 key = a->mSelector;
    *yes = (id == Volume && (key == kAudioLevelControlPropertyScalarValue || key == kAudioLevelControlPropertyDecibelValue)) ||
           (id == Mute && key == kAudioBooleanControlPropertyValue) || (id == Stream && key == kAudioStreamPropertyIsActive);
    return noErr;
}
static OSStatus dataSize(Driver d UNUSED, UInt32 id, pid_t pid UNUSED, const Address *a,
                         UInt32 qs, const void *q, UInt32 *size) {
    return readProperty(id, a, qs, q, 0, size, NULL);
}
static OSStatus get(Driver d UNUSED, UInt32 id, pid_t pid UNUSED, const Address *a,
                    UInt32 qs, const void *q, UInt32 cap, UInt32 *size, void *dst) {
    return readProperty(id, a, qs, q, cap, size, dst);
}
static OSStatus set(Driver d, UInt32 id, pid_t pid, const Address *a, UInt32 qs UNUSED, const void *q UNUSED,
                    UInt32 size, const void *src) {
    Boolean yes = false;
    if (writable(d, id, pid, a, &yes) || !yes) return kAudioHardwareIllegalOperationError;
    if (size != sizeof(UInt32)) return kAudioHardwareBadPropertySizeError;
    Address changed[2] = {*a, *a};
    if (id == Volume) {
        float v;
        memcpy(&v, src, sizeof v);
        if (!isfinite(v)) return kAudioHardwareIllegalOperationError;
        scalar = a->mSelector == kAudioLevelControlPropertyScalarValue ? unit(v) : fromDB(v);
        changed[0].mSelector = kAudioLevelControlPropertyScalarValue;
        changed[1].mSelector = kAudioLevelControlPropertyDecibelValue;
    } else {
        UInt32 v;
        memcpy(&v, src, sizeof v);
        if (id == Mute) muted = !!v;
        else enabled = !!v;
    }
    if (host) host->PropertiesChanged(host, id, id == Volume ? 2 : 1, changed);
    return noErr;
}

static kern_return_t request(UInt32 selector) {
    return IOConnectCallScalarMethod(connection, selector, NULL, 0, NULL, NULL);
}
static OSStatus start(Driver d UNUSED, UInt32 id, UInt32 cid UNUSED) {
    if (id != Device || !control) return kAudioHardwareBadDeviceError;
    pthread_mutex_lock(&lifecycle);
    OSStatus err = noErr;
    if (!clients) {
        if (request(ShengAudioStartOutput)) err = kAudioHardwareNotRunningError;
        else {
            // StartOutput is asynchronous. Never enter IO against an unprimed ring.
            for (unsigned i = 0; i < 2000 && !(control->state & ShengAudioOutputRunning); ++i) usleep(1000);
            if (!(control->state & ShengAudioOutputRunning)) {
                request(ShengAudioStopOutput);
                err = kAudioHardwareNotRunningError;
            }
        }
    }
    if (!err) ++clients;
    pthread_mutex_unlock(&lifecycle);
    return err;
}
static OSStatus stop(Driver d UNUSED, UInt32 id, UInt32 cid UNUSED) {
    if (id != Device) return kAudioHardwareBadDeviceError;
    pthread_mutex_lock(&lifecycle);
    OSStatus err = noErr;
    if (clients && !--clients && request(ShengAudioStopOutput)) err = kAudioHardwareNotRunningError;
    pthread_mutex_unlock(&lifecycle);
    return err;
}

static OSStatus timestamp(Driver d UNUSED, UInt32 id, UInt32 cid UNUSED, Float64 *sample, UInt64 *ticks, UInt64 *seed) {
    if (id != Device || !control) return kAudioHardwareBadDeviceError;
    const UInt64 anchor = control->out_anchor_host, now = mach_absolute_time();
    const double step = control->ticks_per_frame_q32 / 4294967296.0;
    const UInt32 period = control->period_frames;
    *sample = floor((now >= anchor ? now-anchor : 0) / (step * period)) * period;
    *ticks = anchor + (UInt64)(*sample * step);
    *seed = 1;
    return noErr;
}
static OSStatus will(Driver d UNUSED, UInt32 id, UInt32 cid UNUSED, UInt32 op, Boolean *perform, Boolean *inPlace) {
    *perform = op == kAudioServerPlugInIOOperationWriteMix;
    *inPlace = true;
    return id == Device ? noErr : kAudioHardwareBadDeviceError;
}
static OSStatus boundary(Driver d UNUSED, UInt32 id, UInt32 cid UNUSED, UInt32 op UNUSED, UInt32 n UNUSED, const Cycle *cycle UNUSED) {
    return id == Device ? noErr : kAudioHardwareBadDeviceError;
}
static OSStatus mix(Driver d UNUSED, UInt32 id, UInt32 stream, UInt32 cid UNUSED, UInt32 op, UInt32 n,
                    const Cycle *cycle, void *buffer, void *secondary UNUSED) {
    if (id != Device || stream != Stream || op != kAudioServerPlugInIOOperationWriteMix || !buffer ||
        !control || !(control->state & ShengAudioOutputRunning)) return kAudioHardwareNotRunningError;
    const double t = cycle->mOutputTime.mSampleTime;
    if (!isfinite(t) || t < 0 || t >= 0x1p53 || n > SHENG_AUDIO_RING_FRAMES) return kAudioHardwareIllegalOperationError;
    const uint64_t first = (uint64_t)t;
    const float v = scalar;
    const float gain = !enabled || muted || !v ? 0 : powf(10, toDB(v)/20);
    const float *in = buffer;
    for (UInt32 i = 0; i < n*2; ++i) {
        float x = isfinite(in[i]) ? fminf(1, fmaxf(-1, in[i])) : 0;
        ring[(2*first+i) % (SHENG_AUDIO_RING_FRAMES*2)] = (int16_t)(x*gain*32767);
    }
    __atomic_store_n(&control->out_written_host, mach_absolute_time(), __ATOMIC_RELAXED);
    __atomic_store_n(&control->out_written, first+n, __ATOMIC_RELEASE);
    return noErr;
}
static AudioServerPlugInDriverInterface methods = {
    NULL, query, addRef, release, initialize, create, destroy, client, client, change, change,
    has, writable, dataSize, get, set, start, stop, timestamp, will, boundary, mix, boundary
};
