// Host-only capacity check. No disk access or image inputs.
#include <charconv>
#include <cstdio>
#include <cstring>
#include <system_error>
#include "../../drivers/ShengUfs/MuyuLayout.h"

using Bytes = unsigned long long;
constexpr Bytes block = MUYU_BLOCK_BYTES;
constexpr Bytes gib = 1ULL << 30;
constexpr Bytes bootEnd = MUYU_BOOT_OFFSET + MUYU_BOOT_BYTES;
constexpr Bytes reserve = MUYU_RESERVE_BLOCKS * block;
constexpr Bytes reference = (MUYU_LINUX_END - MUYU_LINUX_FIRST) * block;

static constexpr Bytes metadata (Bytes pages)
{
  return 1 + (pages + 32767) / 32768;
}

static_assert (block == 4096 && gib % block == 0);
static_assert (metadata (MUYU_DATA_PAGES) == MUYU_DATA_METADATA);
static_assert (bootEnd + reserve < reference);
static_assert (reference - reserve - (MUYU_DATA_PAGES + MUYU_DATA_METADATA) * block ==
               (MUYU_DATA_FIRST - MUYU_LINUX_FIRST) * block);

static bool positive (const char *text, Bytes &value)
{
  const char *end = text + std::strlen (text);
  const auto parsed = std::from_chars (text, end, value);
  return parsed.ec == std::errc () && parsed.ptr == end && value != 0;
}

int main (int argc, char **argv)
{
  Bytes capacity, dataGiB;
  const bool geometryOnly = argc == 4 && !std::strcmp (argv[3], "--geometry-only");
  if ((argc != 3 && !geometryOnly) || !positive (argv[1], capacity) ||
      !positive (argv[2], dataGiB) || capacity % block) {
    std::fprintf (stderr, "usage: check-layout PARTITION_BYTES DATA_GIB [--geometry-only]\n"
                          "Use positive decimal integers and a 4096-byte aligned partition length.\n");
    return 2;
  }

  // Work in blocks, subtracting only after the corresponding bound check.
  // MuyuLayout.h checks the fixed root clearance and boot window alignment.
  if (capacity <= bootEnd + reserve || dataGiB > (capacity - bootEnd - reserve) / gib) {
    std::fprintf (stderr, "No room for boot, Data and the tail reserve.\n");
    return 1;
  }
  const Bytes available = (capacity - bootEnd - reserve) / block;
  const Bytes pages = dataGiB * (gib / block);
  const Bytes extra = metadata (pages);
  // The driver requires at least one block between the two windows.
  if (available - pages <= extra) {
    std::fprintf (stderr, "Data metadata touches or overlaps the boot window.\n");
    return 1;
  }
  const Bytes gap = (available - pages - extra) * block;
  const bool match = capacity == reference && pages == MUYU_DATA_PAGES;
  std::printf ("Fits by size. Metadata %llu bytes, boot-to-Data gap %llu bytes.\n"
               "Reference partition length and Data size: %s. No GPT, seed or device checks.\n",
               extra * block, gap, match ? "match" : "mismatch");
  return match || geometryOnly ? 0 : 1;
}
