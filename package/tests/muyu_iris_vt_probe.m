// SPDX-License-Identifier: BSD-2-Clause-Patent
#import <Foundation/Foundation.h>
#import <VideoToolbox/VideoToolbox.h>
#include <sys/sysctl.h>

typedef struct {
    const char *name;
    FourCharCode codec;
    NSString *__unsafe_unretained atom;
    unsigned char *record;
    size_t recordSize;
    unsigned char *sample;
    size_t size;
} Vector;
static const Vector vectors[] = {
#include "vectors.inc"
};

static void stats(void) {
    char buf[512];
    size_t length = sizeof buf;
    if (!sysctlbyname("kern.unixnu_iris", buf, &length, NULL, 0)) puts(buf);
}

static int probe(const Vector *v) {
    NSData *record = [NSData dataWithBytes:v->record length:v->recordSize];
    NSDictionary *extensions = @{(__bridge id)kCMFormatDescriptionExtension_SampleDescriptionExtensionAtoms:
                                 @{v->atom:record}};
    NSDictionary *spec = @{(__bridge id)kVTVideoDecoderSpecification_RequireHardwareAcceleratedVideoDecoder:@YES};
    CMVideoFormatDescriptionRef desc = NULL;
    VTDecompressionSessionRef session = NULL;
    CMBlockBufferRef data = NULL;
    CMSampleBufferRef sample = NULL;
    CFTypeRef hardware = NULL;
    __block BOOL received = NO;
    __block OSStatus callback = 0;
    OSStatus status = CMVideoFormatDescriptionCreate(NULL, v->codec, 640, 480,
                                                     (__bridge CFDictionaryRef)extensions, &desc);
    printf("%s format=%d ", v->name, (int)status);
    if (!status) {
        status = VTDecompressionSessionCreate(NULL, desc, (__bridge CFDictionaryRef)spec, NULL, NULL, &session);
        printf("create=%d ", (int)status);
    }
    if (!status) status = CMBlockBufferCreateWithMemoryBlock(NULL, v->sample, v->size, kCFAllocatorNull,
                                                             NULL, 0, v->size, 0, &data);
    CMSampleTimingInfo timing = {CMTimeMake(1, 25), kCMTimeZero, kCMTimeInvalid};
    if (!status) status = CMSampleBufferCreateReady(NULL, data, desc, 1, 1, &timing, 1, &v->size, &sample);
    if (!status) status = VTDecompressionSessionDecodeFrameWithOutputHandler(session, sample, 0, NULL,
        ^(OSStatus result, VTDecodeInfoFlags flags, CVImageBufferRef image, CMTime pts, CMTime duration) {
            callback = result;
            received = !result && image && !(flags & kVTDecodeInfo_FrameDropped) &&
                       CVPixelBufferGetWidth(image) == 640 && CVPixelBufferGetHeight(image) == 480;
            if (image) printf("pixel=%08x ", (unsigned)CVPixelBufferGetPixelFormatType(image));
        });
    if (session) {
        OSStatus finish = VTDecompressionSessionFinishDelayedFrames(session);
        OSStatus wait = VTDecompressionSessionWaitForAsynchronousFrames(session);
        if (!status) status = finish ? finish : wait;
        VTSessionCopyProperty(session, kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder, NULL, &hardware);
        VTDecompressionSessionInvalidate(session);
        CFRelease(session);
    }
    BOOL accelerated = hardware && CFEqual(hardware, kCFBooleanTrue);
    printf("status=%d callback=%d hardware=%d frame=%d\n", (int)status, (int)callback, accelerated, received);
    if (hardware) CFRelease(hardware);
    if (sample) CFRelease(sample);
    if (data) CFRelease(data);
    if (desc) CFRelease(desc);
    return status || !received || !accelerated;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        setbuf(stdout, NULL);
        int result = 0, count = 0;
        stats();
        for (unsigned i = 0; i < sizeof vectors / sizeof vectors[0]; ++i) {
            if (argc > 1 && (argc != 2 || strcmp(argv[1], vectors[i].name))) continue;
            count++;
            result |= probe(&vectors[i]);
            stats();
        }
        if (!count) { fprintf(stderr, "usage: iris-vt-probe [h264|hevc|main10|av1]\n"); return 2; }
        return result;
    }
}
