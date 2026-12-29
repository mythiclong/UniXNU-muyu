/* SPDX-License-Identifier: BSD-2-Clause-Patent */
#pragma once
#include <stdint.h>

/* Last observations from the probe and UART worker. No live device pointers. */
typedef struct {
    uint32_t mode, state, stage, error, cleanup, owners, powered, baud;
    uint32_t product, soc, rom, patch, pins, firmware, sent, acks, status;
    uint64_t tx, rx, timeouts, lineErrors, dmaErrors;
} BluetoothDiag;

#ifdef __cplusplus
extern "C" BluetoothDiag native_bt_diag;
template <typename T> inline void btCache(T &field, T value) {
    __atomic_store_n(&field, value, __ATOMIC_RELEASE);
}
#endif
