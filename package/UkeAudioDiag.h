/* SPDX-License-Identifier: BSD-2-Clause-Patent */
#pragma once
#include <stdint.h>

/* Independent of the legacy eight-word probe ABI. Masks use address - 0x34.
 * Values are last observations, including after reset and graph teardown. */
typedef struct {
    uint32_t glink, spf, stage, error, rail, ack, id[4], configured, calibrated;
    uint32_t smmu, prm, tdm, graph, mapped, pll, sysst[4], valid, fault, muted;
    uint32_t submitted, completed, timeouts, underruns, writeStatus, cleanup;
    uint32_t running, clockStatus, cmdOp, cmdStatus, cmdFailure, cmdToken, attenuationDb;
} UkeAudioDiag;

#ifdef __cplusplus
extern "C" UkeAudioDiag native_audio_diag;
inline void audioSet(uint32_t &field, uint32_t value) {
    __atomic_store_n(&field, value, __ATOMIC_RELEASE);
}
inline void audioMark(uint32_t &field, uint32_t mask) {
    __atomic_fetch_or(&field, mask, __ATOMIC_RELEASE);
}
inline void audioCount(uint32_t &field) {
    __atomic_fetch_add(&field, 1u, __ATOMIC_RELAXED);
}
#endif
