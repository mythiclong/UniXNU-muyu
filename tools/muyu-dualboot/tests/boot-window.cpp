#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <initializer_list>
#define COMMON_DIGEST_FOR_OPENSSL
#include <CommonCrypto/CommonDigest.h>
#include "RootDiagnostics.h"
#include "RootTransportLayout.h"

using IOReturn = int;
constexpr int kIOReturnSuccess = 0, kIOReturnBadArgument = 1, kIOReturnIOError = 2;
#include "BootWindow.h"

static UfsRootDiagnostics gRootDiagnostic;
static uint8_t header[4096], entries[16384], manifest[4096], bounce[kDataMax];

static int hostRead4k (uint8_t lun, uint64_t lba, uint32_t blocks, void *out)
{
  assert (!lun);
  if (lba == 1 && blocks == 1) memcpy (out, header, sizeof (header));
  else if (lba == 2 && blocks == 4) memcpy (out, entries, sizeof (entries));
  else if (lba == MUYU_LINUX_FIRST && blocks == 1) memcpy (out, manifest, sizeof (manifest));
  else return kIOReturnIOError;
  return kIOReturnSuccess;
}

#include "RootLayout.h"

static void put (uint8_t *out, uint64_t value, unsigned bytes = 4)
{
  for (unsigned index = 0; index < bytes; ++index) out[index] = value >> (index * 8);
}

static bool eligible ()
{
  put (header + 88, rootCrc32 (entries, sizeof (entries)));
  put (header + 16, rootCrc32 (header, 92, true));
  RootLayout layout;
  const char *why = nullptr;
  return findRootLayout (&layout, &why, "linux") && layout.muyuLinux &&
         muyuBootGeometry (layout.userdataFirst, layout.userdataLast, layout.imageBytes,
                           MUYU_DATA_FIRST, MUYU_DATA_PAGES + MUYU_DATA_METADATA, MUYU_RESERVE_BLOCKS);
}

static void layoutTests ()
{
  assert (fread (manifest, 1, sizeof (manifest), stdin) == sizeof (manifest));
  memcpy (header, "EFI PART", 8);
  put (header + 8, 0x10000);
  put (header + 12, 92);
  put (header + 24, 1);
  put (header + 32, MUYU_LUN_BLOCKS - 1);
  put (header + 40, 6);
  put (header + 48, MUYU_LINUX_END - 1);
  put (header + 72, 2);
  put (header + 80, 128);
  put (header + 84, 128);
  uint8_t *entry = entries + 32 * 128;
  memcpy (entry, "\xaf\x3d\xc6\x0f\x83\x84\x72\x47\x8e\x79\x3d\x69\xd8\x47\x7d\xe4"
                 "\x1c\x01\x1a\xd1\xe4\x5b\xc1\x49\x8e\x55\x26\xe8\x01\xfa\x49\x0a", 32);
  put (entry + 32, MUYU_LINUX_FIRST);
  put (entry + 40, MUYU_LINUX_END - 1);
  memcpy (entry + 56, u"linux", 12);
  assert (eligible ());
  for (unsigned offset : {0, 16, 32, 40, 56}) {
    entry[offset] ^= 1;
    assert (!eligible ());
    entry[offset] ^= 1;
  }
  memcpy (entries, entry, 128);
  assert (!eligible ());
  memset (entries, 0, 128);
  manifest[4064] ^= 1;
  assert (!eligible ());
  put (manifest + 16, MUYU_BOOT_OFFSET, 8);
  CC_SHA256 (manifest, 4064, manifest + 4064);
  assert (!eligible ());
  constexpr uint64_t store = MUYU_DATA_PAGES + MUYU_DATA_METADATA;
  auto allowed = [] (uint64_t last, uint64_t root, uint64_t first, uint64_t blocks, uint64_t reserve) {
    return muyuBootGeometry (MUYU_LINUX_FIRST, last, root, first, blocks, reserve);
  };
  const uint64_t end = MUYU_LINUX_END - 1;
  assert (!allowed (MUYU_BOOT_FIRST, MUYU_ROOT_BYTES, MUYU_DATA_FIRST, store, MUYU_RESERVE_BLOCKS));
  assert (!allowed (end, MUYU_BOOT_OFFSET, MUYU_DATA_FIRST, store, MUYU_RESERVE_BLOCKS));
  assert (!allowed (end, MUYU_ROOT_BYTES, MUYU_BOOT_FIRST + MUYU_BOOT_BLOCKS, store, MUYU_RESERVE_BLOCKS));
  assert (!allowed (end, MUYU_ROOT_BYTES, MUYU_DATA_FIRST, store - 1, MUYU_RESERVE_BLOCKS));
  assert (!allowed (end, MUYU_ROOT_BYTES, MUYU_DATA_FIRST, store, 0));
  uint8_t data[4096] = {};
  memcpy (data, "SHNGDATA", 8);
  put (data + 8, 1);
  put (data + 12, 64);
  put (data + 16, MUYU_DATA_PAGES, 8);
  put (data + 60, rootCrc32 (data, 60));
  assert (muyuDataHeader (data));
  for (unsigned offset : {0, 8, 12, 16, 20, 60}) {
    data[offset] ^= 1;
    if (offset != 60) put (data + 60, rootCrc32 (data, 60));
    assert (!muyuDataHeader (data));
    data[offset] ^= 1;
    put (data + 60, rootCrc32 (data, 60));
  }
}

struct Fake {
  uint64_t length, next;
  bool writing;
  unsigned calls = 0;
  uint64_t getLength () { return length; }
  uint64_t readBytes (uint64_t, void *, uint64_t bytes) { assert (writing); return bytes; }
  uint64_t writeBytes (uint64_t, void *, uint64_t bytes) { assert (!writing); return bytes; }
  int transfer (bool write, uint64_t lba, uint32_t blocks, uint8_t *) {
    assert (write == writing && lba == next && blocks && blocks <= kDataMax / 4096);
    assert (lba >= 46221056 && lba + blocks <= 46352128);
    next += blocks;
    ++calls;
    return kIOReturnSuccess;
  }
};

int main ()
{
  static_assert (MUYU_BOOT_OFFSET == 0x500000000ULL && MUYU_BOOT_BYTES == 536870912 && MUYU_BOOT_BLOCKS == 131072);
  layoutTests ();
  for (unsigned first : {kBootDataReady, kBootRootsReady}) {
    unsigned events = 0;
    assert (!muyuPublicationReady (events, first));
    assert (!muyuPublicationReady (events, first));
    assert (muyuPublicationReady (events, first == kBootDataReady ? kBootRootsReady : kBootDataReady));
    assert (!muyuPublicationReady (events, first));
  }
  assert (!muyuBootLba (MUYU_BOOT_FIRST - 1, 1) && !muyuBootLba (MUYU_DATA_FIRST, 1));
  for (bool write : {false, true}) {
    auto check = [write] (uint64_t block, uint64_t count, bool valid, bool shortBuffer = false) {
      Fake fake { count * 4096 - shortBuffer, MUYU_BOOT_FIRST + block, write };
      uint64_t done;
      auto status = muyuBootTransfer (fake, fake, write, block, count, bounce, done);
      if (valid) assert (!status && fake.calls && done == count * 4096 && fake.next == MUYU_BOOT_FIRST + block + count);
      else assert (status == kIOReturnBadArgument && !fake.calls && !done);
    };
    check (0, 1, true);
    check (131071, 1, true);
    check (0, 131072, true);
    check (131039, 33, true);
    check (0, 0, false);
    check (0, 1, false, true);
    check (131071, 2, false);
    check (131072, 1, false);
    check (UINT64_MAX, 1, false);
    check (1, UINT64_MAX, false);
  }
  puts ("PASS live GPT, SHNGROOT, SHNGDATA, 4K I/O and overflow refusals");
}
