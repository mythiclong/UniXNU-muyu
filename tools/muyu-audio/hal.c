// Exercise the actual CoreAudio callbacks against process-local ABI buffers.
#include "../../hal/ShengAudioPlugIn.c"
#include <assert.h>
#include <stdio.h>

int main(void) {
    static ShengAudioControl ctl;
    static int16_t pcm[SHENG_AUDIO_RING_FRAMES*2];
    ctl.period_frames = 96;
    ctl.lead_frames = 1152;
    ctl.out_anchor_host = mach_absolute_time() - 400*960;
    ctl.ticks_per_frame_q32 = 400ull << 32;
    ctl.state = ShengAudioOutputReady | ShengAudioOutputRunning;
    control = &ctl; ring = pcm;
    Driver d = ShengAudioFactory(NULL, kAudioServerPlugInTypeUUID);
    assert(d && !ShengAudioFactory(NULL, IUnknownUUID));
    void *iface;
    assert(!(*d)->QueryInterface(d, CFUUIDGetUUIDBytes(kAudioServerPlugInDriverInterfaceUUID), &iface) && iface == d);
    Address a = {kAudioDevicePropertyStreams, kAudioObjectPropertyScopeInput, 0};
    UInt32 size, value;
    assert(!(*d)->GetPropertyDataSize(d, Device, 0, &a, 0, NULL, &size) && !size);
    a.mScope = kAudioObjectPropertyScopeOutput;
    assert(!get(d, Device, 0, &a, 0, NULL, sizeof value, &size, &value) && value == Stream);
    a.mScope = kAudioObjectPropertyScopeGlobal;
    a.mSelector = kAudioStreamPropertyPhysicalFormat;
    AudioStreamBasicDescription desc;
    assert(!get(d, Stream, 0, &a, 0, NULL, sizeof desc, &size, &desc));
    assert(desc.mChannelsPerFrame == 2 && desc.mSampleRate == 48000 && desc.mBytesPerFrame == 8);
    Float64 sample;
    UInt64 ticks, seed;
    assert(!timestamp(d, Device, 0, &sample, &ticks, &seed));
    assert(sample >= 960 && !fmod(sample, 96) && ticks == ctl.out_anchor_host + 400*sample && seed == 1);
    Cycle cycle = {0};
    cycle.mOutputTime.mSampleTime = SHENG_AUDIO_RING_FRAMES-1;
    float data[] = {1.5f, -2, 0.5f, NAN};
    a.mSelector = kAudioLevelControlPropertyScalarValue;
    float volume = 1;
    assert(!set(d, Volume, 0, &a, 0, NULL, sizeof volume, &volume));
    const UInt32 op = kAudioServerPlugInIOOperationWriteMix;
    assert(!(*d)->DoIOOperation(d, Device, Stream, 0, op, 2, &cycle, data, NULL));
    assert(pcm[131070] == 32767 && pcm[131071] == -32767 && pcm[0] == 16383 && !pcm[1]);
    assert(ctl.out_written == 65537 && ctl.out_written_host);
    volume = -20;
    a.mSelector = kAudioLevelControlPropertyDecibelValue;
    assert(!set(d, Volume, 0, &a, 0, NULL, sizeof volume, &volume));
    assert(!mix(d, Device, Stream, 0, op, 2, &cycle, data, NULL) && pcm[131070] == 3276);
    value = 1;
    a.mSelector = kAudioBooleanControlPropertyValue;
    assert(!set(d, Mute, 0, &a, 0, NULL, sizeof value, &value));
    assert(!mix(d, Device, Stream, 0, op, 2, &cycle, data, NULL) && !pcm[131070] && !pcm[0]);
    assert((*d)->Release(iface) == 1 && !(*d)->Release(d));
    puts("PASS: HAL factory, stream scopes, timestamp, output wrap, saturation, volume and mute");
}
