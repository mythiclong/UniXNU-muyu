#pragma once

#include "MuyuLayout.h"

enum : unsigned { kBootDataReady = 1, kBootRootsReady = 2 };

static bool muyuPublicationReady (unsigned &events, unsigned event)
{
  constexpr unsigned both = kBootRootsReady | kBootDataReady;
  unsigned prior = __atomic_fetch_or (&events, event, __ATOMIC_ACQ_REL);
  return (prior | event) == both && prior != both;
}

static bool muyuBootRange (uint64_t block, uint64_t count)
{
  return count && block < MUYU_BOOT_BLOCKS && count <= MUYU_BOOT_BLOCKS - block;
}

static bool muyuBootLba (uint64_t lba, uint64_t count)
{
  return lba >= MUYU_BOOT_FIRST && muyuBootRange (lba - MUYU_BOOT_FIRST, count);
}

static bool muyuBootGeometry (uint64_t first, uint64_t last, uint64_t rootBytes,
                              uint64_t dataFirst, uint64_t dataBlocks, uint64_t reserve)
{
  if (first != MUYU_LINUX_FIRST || last != MUYU_LINUX_END - 1 ||
      rootBytes != MUYU_ROOT_BYTES || rootBytes >= MUYU_BOOT_OFFSET ||
      dataBlocks != MUYU_DATA_PAGES + MUYU_DATA_METADATA || reserve != MUYU_RESERVE_BLOCKS) return false;
  const uint64_t end = last + 1;
  return MUYU_BOOT_FIRST >= first && MUYU_BOOT_FIRST < end && MUYU_BOOT_BLOCKS <= end - MUYU_BOOT_FIRST &&
         dataFirst == end - reserve - dataBlocks && dataFirst > MUYU_BOOT_FIRST + MUYU_BOOT_BLOCKS;
}

template <class Buffer, class Transport>
static IOReturn muyuBootTransfer (Buffer &buffer, Transport &transport, bool write, uint64_t block,
                                  uint64_t count, uint8_t *bounce, uint64_t &done)
{
  done = 0;
  if (!bounce || !muyuBootRange (block, count) || buffer.getLength () != count * MUYU_BLOCK_BYTES)
    return kIOReturnBadArgument;
  while (count) {
    const uint32_t chunk = static_cast<uint32_t> (count > kDataMax / MUYU_BLOCK_BYTES ? kDataMax / MUYU_BLOCK_BYTES : count);
    const uint64_t length = chunk * MUYU_BLOCK_BYTES;
    const uint64_t lba = MUYU_BOOT_FIRST + block;
    if (!muyuBootLba (lba, chunk)) return kIOReturnBadArgument;
    if (write && buffer.readBytes (done, bounce, length) != length) return kIOReturnIOError;
    IOReturn status = transport.transfer (write, lba, chunk, bounce);
    if (status != kIOReturnSuccess) return status;
    if (!write && buffer.writeBytes (done, bounce, length) != length) return kIOReturnIOError;
    done += length;
    block += chunk;
    count -= chunk;
  }
  return kIOReturnSuccess;
}
