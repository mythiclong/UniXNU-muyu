// SPDX-License-Identifier: BSD-2-Clause-Patent
// Sysctl interface for SM7675 DPU 9.x UBWC 4.0 direct scanout (matches UniXNU-sheng BootDiagExport.c ABI):
//   - hw.unixnu_dpu_ubwc_scanout (RW int: 0=off, 1=apps, 2=all)
//   - kern.unixnu_dpu9_ubwc_diag (RD string: live MDSS UBWC 4.0 register & flip diagnostics)
#include <sys/types.h>
#include <sys/sysctl.h>
#include <sys/errno.h>
#include <sys/proc.h>
#include <sys/kauth.h>
#include <libkern/libkern.h>
#include <stdint.h>
#include <stdbool.h>

extern volatile int32_t native_dpu9_ubwc_mode;
extern volatile int32_t native_dpu9_stats[8];
extern volatile uint32_t native_dpu9_ubwc_diag[10];
extern volatile uint32_t native_adreno_ubwc_requests[4] __attribute__((weak_import));
extern volatile uint32_t native_legacy_direct[14];
extern volatile uint64_t native_legacy_e1_stats[16];
extern volatile uint64_t native_legacy_fence_hist[8];
extern int native_adreno_ring_report(char *,size_t) __attribute__((weak_import));
extern volatile uint64_t native_adreno_fence_wake[8] __attribute__((weak_import));
extern unsigned native_legacy_prepare_report(char *out, unsigned cap);
extern volatile int32_t native_gpu_dcvs_ext[8];
extern volatile uint32_t native_gpu_display_dcvs[4], native_gpu_perf_vote[2], native_gpu_dcvs[15];
extern volatile uint32_t native_adreno_cp_aperture[4] __attribute__((weak_import));
extern volatile uint32_t native_adreno_table_switches[8] __attribute__((weak_import));
extern volatile uint64_t native_adreno_vm_drain[3] __attribute__((weak_import));
extern volatile uint64_t native_gpu_vm_wait[3];
extern volatile uint64_t native_adreno_submit_us[8] __attribute__((weak_import));
extern volatile uint32_t native_cpufreq_sched_ext[8];
extern bool native_dpu_ubwc_ready(void);

extern volatile uint32_t native_wifi_stats[29] __attribute__((weak_import));
extern volatile uint32_t native_wifi_ep[16] __attribute__((weak_import));
extern volatile uint32_t native_wifi_mhi[16] __attribute__((weak_import));
extern volatile uint32_t native_wifi_pon[12] __attribute__((weak_import));
extern char native_wifi_note[128][112] __attribute__((weak_import));
extern volatile uint32_t native_wifi_note_n __attribute__((weak_import));
extern volatile uint32_t native_ufs_extra_stream __attribute__((weak_import));

struct nw_wifi_stats_diag { uint32_t stage, scans, frames, beacons, bss_seen; int last_err; };
struct nw_buffer_stats_diag {
    uint64_t skb_allocations, skb_frees, dma_allocations, dma_frees;
    uint64_t live_dma, peak_dma, clones, cow, expansions, copied_bytes, allocation_failures;
    uint64_t pool_hits, pool_misses, pool_cached_bytes, pool_cached_blocks;
};
struct nw_wifi_status_diag {
    uint32_t state; int32_t result; uint8_t bssid[6]; uint8_t ssid_len; uint8_t ssid[32];
    uint32_t freq_mhz; int8_t signal_dbm; uint8_t mac[6]; uint32_t channels, tx_rate_100kbps;
};
extern struct nw_wifi_stats_diag nw_wifi_stats __attribute__((weak_import));
extern void nw_wifi_status_get(struct nw_wifi_status_diag *st) __attribute__((weak_import));
extern void nw_wifi_buffer_stats_get(struct nw_buffer_stats_diag *out) __attribute__((weak_import));
extern void nw_wifi_tx_reasons(char *text, int size) __attribute__((weak_import));

static int uke_dpu_ubwc_scanout_sysctl SYSCTL_HANDLER_ARGS {
#pragma unused(oidp, arg1, arg2)
    const bool ready = native_dpu_ubwc_ready();
    int value = ready ? (int)__atomic_load_n(&native_dpu9_ubwc_mode, __ATOMIC_ACQUIRE) : 0;
    const int error = sysctl_handle_int(oidp, &value, 0, req);
    if (error || !req->newptr) return error;
    if (kauth_cred_getuid(kauth_cred_get()) != 0) return EPERM;
    if (value < 0 || value > 2) return EINVAL;
    if (value && !ready) return ENOTSUP;
    __atomic_store_n(&native_dpu9_ubwc_mode, (int32_t)value, __ATOMIC_RELEASE);
    return 0;
}

SYSCTL_PROC(_hw, OID_AUTO, unixnu_dpu_ubwc_scanout,
            CTLTYPE_INT | CTLFLAG_RW | CTLFLAG_LOCKED,
            NULL, 0, uke_dpu_ubwc_scanout_sysctl, "I",
            "Enable DPU UBWC 4.0 direct scanout (0=off, 1=apps, 2=all)");

static int uke_dpu9_ubwc_diag_sysctl SYSCTL_HANDLER_ARGS {
#pragma unused(oidp, arg1, arg2)
    char buf[384];
    const volatile uint32_t *requests = native_adreno_ubwc_requests;
    const int n = snprintf(buf, sizeof(buf),
        "reg=%d ready=%u mode=%d dec=0x%08x mdss144=0x%08x ctrl2=0x%08x pred=0x%08x hbb=%u flips=%u errs=%u errmask=0x%x entries=%u"
        " dpuq=%u ubw4_req=%u companion_req=%u stored=%u",
        (int)native_dpu9_stats[0],
        native_dpu_ubwc_ready() ? 1u : 0u,
        (int)__atomic_load_n(&native_dpu9_ubwc_mode, __ATOMIC_ACQUIRE),
        native_dpu9_ubwc_diag[1],
        native_dpu9_ubwc_diag[2],
        native_dpu9_ubwc_diag[3],
        native_dpu9_ubwc_diag[4],
        native_dpu9_ubwc_diag[9],
        native_dpu9_ubwc_diag[5],
        native_dpu9_ubwc_diag[6],
        native_dpu9_ubwc_diag[7],
        native_dpu9_ubwc_diag[8], requests ? requests[0] : 0, requests ? requests[1] : 0,
        requests ? requests[2] : 0, requests ? requests[3] : 0);
    if (n <= 0) return ENOTSUP;
    const size_t len = (size_t)n < sizeof(buf) ? (size_t)n : sizeof(buf) - 1;
    return SYSCTL_OUT(req, buf, len + 1);
}

SYSCTL_PROC(_kern, OID_AUTO, unixnu_dpu9_ubwc_diag,
            CTLTYPE_STRING | CTLFLAG_RD | CTLFLAG_LOCKED,
            NULL, 0, uke_dpu9_ubwc_diag_sysctl, "A",
            "SM7675 DPU 9.x UBWC 4.0 live diagnostics");

static int uke_display_sysctl SYSCTL_HANDLER_ARGS {
#pragma unused(oidp, arg1, arg2)
    char buf[1280];
    const int prefix = snprintf(buf, sizeof(buf),
        "presents=%u latches=%u ubwc=%u map_fail=%u fallback=%u latch_50ms=%u fence_wait=%u fence_8ms=%u "
        "fence_irq=%llu watch_wake=%llu watch_timeout=%llu fence_us=%u fence_max_us=%u latch_us=%u latch_max_us=%u "
        "timeout_pending=%llu timeout_ready=%llu surface_fallback=%llu | ",
        (uint32_t)native_dpu9_stats[1], (uint32_t)native_dpu9_stats[4], native_dpu9_ubwc_diag[5],
        native_legacy_direct[2], native_legacy_direct[7], native_legacy_direct[3],
        native_legacy_direct[9], native_legacy_direct[13],
        (unsigned long long)(native_adreno_fence_wake ? native_adreno_fence_wake[1] : 0),
        (unsigned long long)native_legacy_e1_stats[12], (unsigned long long)native_legacy_e1_stats[13],
        native_legacy_direct[10], native_legacy_direct[11], native_legacy_direct[5], native_legacy_direct[4],
        (unsigned long long)native_legacy_e1_stats[14], (unsigned long long)native_legacy_e1_stats[15],
        (unsigned long long)native_legacy_e1_stats[5]);
    if (prefix < 0 || (size_t)prefix >= sizeof(buf)) return EOVERFLOW;
    const unsigned room = (unsigned)sizeof(buf) - (unsigned)prefix;
    const unsigned used = native_legacy_prepare_report(buf + prefix, room);
    if (used >= room) return EOVERFLOW;
    return SYSCTL_OUT(req, buf, (size_t)prefix + used + 1);
}

SYSCTL_PROC(_kern, OID_AUTO, unixnu_display,
            CTLTYPE_STRING | CTLFLAG_RD | CTLFLAG_LOCKED,
            NULL, 0, uke_display_sysctl, "A",
            "DPU9 presentation, producer waits, software vsync and scanout path counters");

static int uke_gpu_ring_sysctl SYSCTL_HANDLER_ARGS {
#pragma unused(oidp, arg1, arg2)
    char buf[1536];
    if (!native_adreno_ring_report) return ENOTSUP;
    const int n = native_adreno_ring_report(buf, sizeof(buf));
    if (!n) return ENOTSUP;
    if (n < 0 || (size_t)n >= sizeof(buf)) return EOVERFLOW;
    // Snapshot each bin once. Nearest rank ceil(0.95 * count), since boot.
    unsigned long long h[8], samples = 0;
    const char *const bucket[] = {"lt2", "lt4", "lt8", "lt12", "lt16", "lt32", "lt64", "ge64"};
    for (unsigned i = 0; i < 8; ++i) {
        h[i] = native_legacy_fence_hist[i];
        samples += h[i];
    }
    unsigned long long rank = samples - samples / 20;
    unsigned p = 0;
    while (p < 7 && rank > h[p]) rank -= h[p++];
    const int extra = snprintf(buf + n, sizeof(buf) - n,
        " fence_p95_bucket=%s fence_hist_ms=%llu/%llu/%llu/%llu/%llu/%llu/%llu/%llu",
        samples ? bucket[p] : "na", h[0], h[1], h[2], h[3], h[4], h[5], h[6], h[7]);
    if (extra < 0 || (size_t)extra >= sizeof(buf) - n) return EOVERFLOW;
    return SYSCTL_OUT(req, buf, (size_t)n + extra + 1);
}

SYSCTL_PROC(_kern, OID_AUTO, unixnu_gpu_ring,
            CTLTYPE_STRING | CTLFLAG_RD | CTLFLAG_LOCKED,
            NULL, 0, uke_gpu_ring_sysctl, "A",
            "Muyu CP execution, admission and display fence waits");

static int uke_gpu_dcvs_sysctl SYSCTL_HANDLER_ARGS {
#pragma unused(oidp, arg1, arg2)
    char buf[768];
    const int32_t mc = native_gpu_dcvs_ext[5];
    const int n = (mc == (-2147483647 - 1))
        ? snprintf(buf, sizeof(buf),
            "lvl=%d mhz=%d busy=%d%% active_floor=%d eff_top=%d temp=na early_wakes=%d therm_caps=%d",
            native_gpu_dcvs_ext[0], native_gpu_dcvs_ext[1], native_gpu_dcvs_ext[2],
            native_gpu_dcvs_ext[3], native_gpu_dcvs_ext[4], native_gpu_dcvs_ext[6], native_gpu_dcvs_ext[7])
        : snprintf(buf, sizeof(buf),
            "lvl=%d mhz=%d busy=%d%% active_floor=%d eff_top=%d temp=%d.%dC early_wakes=%d therm_caps=%d",
            native_gpu_dcvs_ext[0], native_gpu_dcvs_ext[1], native_gpu_dcvs_ext[2],
            native_gpu_dcvs_ext[3], native_gpu_dcvs_ext[4], mc / 1000, (mc < 0 ? -mc : mc) % 1000 / 100,
            native_gpu_dcvs_ext[6], native_gpu_dcvs_ext[7]);
    if (n <= 0 || (size_t)n >= sizeof(buf)) return EOVERFLOW;
    const int extra = snprintf(buf + n, sizeof(buf) - n,
        " bw_idx=%u vote_fail=%u wait_top=%u pending_samples=%u pending_top=%u paired_ramps=%u"
        " ttbr=%u vm_drains=%llu vm_drain_us=%llu vm_drain_8ms=%llu submits=%llu submit_us=%llu publish_us=%llu"
        " vm_blocks=%llu vm_rechecks=%llu vm_block_us=%llu"
        " cp_ap=%u/%d cp_check=0x%x cp_switches=%u",
        native_gpu_perf_vote[1], native_gpu_dcvs[3], native_gpu_display_dcvs[0], native_gpu_display_dcvs[1],
        native_gpu_display_dcvs[2], native_gpu_display_dcvs[3],
        native_adreno_cp_aperture ? native_adreno_cp_aperture[3] : 0,
        (unsigned long long)(native_adreno_vm_drain ? native_adreno_vm_drain[0] : 0),
        (unsigned long long)(native_adreno_vm_drain ? native_adreno_vm_drain[1] : 0),
        (unsigned long long)(native_adreno_vm_drain ? native_adreno_vm_drain[2] : 0),
        (unsigned long long)(native_adreno_submit_us ? native_adreno_submit_us[0] : 0),
        (unsigned long long)(native_adreno_submit_us ? native_adreno_submit_us[6] : 0),
        (unsigned long long)(native_adreno_submit_us ? native_adreno_submit_us[3] : 0),
        (unsigned long long)native_gpu_vm_wait[0], (unsigned long long)native_gpu_vm_wait[1],
        (unsigned long long)native_gpu_vm_wait[2],
        native_adreno_cp_aperture ? native_adreno_cp_aperture[0] : 0,
        native_adreno_cp_aperture ? (int32_t)native_adreno_cp_aperture[1] : INT32_MIN,
        native_adreno_cp_aperture ? native_adreno_cp_aperture[2] : UINT32_MAX,
        native_adreno_table_switches ? native_adreno_table_switches[0] : 0);
    if (extra < 0 || (size_t)extra >= sizeof(buf) - n) return EOVERFLOW;
    return SYSCTL_OUT(req, buf, (size_t)n + extra + 1);
}

SYSCTL_PROC(_kern, OID_AUTO, unixnu_gpu_dcvs,
            CTLTYPE_STRING | CTLFLAG_RD | CTLFLAG_LOCKED,
            NULL, 0, uke_gpu_dcvs_sysctl, "A",
            "SM7675 Adreno 732 GPU DCVS & scheduler live diagnostics");

static int uke_cpu_sched_sysctl SYSCTL_HANDLER_ARGS {
#pragma unused(oidp, arg1, arg2)
    char buf[256];
    const int n = snprintf(buf, sizeof(buf),
        "d0=%uMHz d1=%uMHz d2=%uMHz l3=%u/%uMHz mem_tier=%u rec_mask=0x%02x rec_chg=%u",
        native_cpufreq_sched_ext[0], native_cpufreq_sched_ext[1], native_cpufreq_sched_ext[2],
        native_cpufreq_sched_ext[3], native_cpufreq_sched_ext[4],
        native_cpufreq_sched_ext[5], native_cpufreq_sched_ext[6], native_cpufreq_sched_ext[7]);
    if (n <= 0) return ENOTSUP;
    const size_t len = (size_t)n < sizeof(buf) ? (size_t)n : sizeof(buf) - 1;
    return SYSCTL_OUT(req, buf, len + 1);
}

SYSCTL_PROC(_kern, OID_AUTO, unixnu_cpu_sched,
            CTLTYPE_STRING | CTLFLAG_RD | CTLFLAG_LOCKED,
            NULL, 0, uke_cpu_sched_sysctl, "A",
            "SM7675 big.LITTLE AMP scheduler, dynamic L3 and memory BCM live diagnostics");

static int uke_wifi_diag_sysctl SYSCTL_HANDLER_ARGS {
#pragma unused(oidp, arg1, arg2)
    char buf[1024];
    int32_t st = (&native_wifi_stats[0] != NULL) ? (int32_t)native_wifi_stats[0] : -999;
    uint32_t ep = (&native_wifi_ep[0] != NULL) ? native_wifi_ep[0] : 0u;
    uint32_t id = (&native_wifi_stats[0] != NULL) ? native_wifi_stats[15] : 0u;
    uint32_t mhi = (&native_wifi_mhi[0] != NULL) ? native_wifi_mhi[0] : 0u;
    uint32_t smmu = (&native_ufs_extra_stream != NULL) ? native_ufs_extra_stream : 0u;
    uint32_t pwr = (&native_wifi_stats[0] != NULL) ? native_wifi_stats[11] : 0u;
    uint32_t phy = (&native_wifi_stats[0] != NULL) ? native_wifi_stats[12] : 0u;
    uint32_t ltssm = (&native_wifi_stats[0] != NULL) ? native_wifi_stats[13] : 0u;
    uint32_t noc = (&native_wifi_pon[0] != NULL) ? native_wifi_pon[9] : 0u;
    uint32_t notes = (&native_wifi_note_n != NULL) ? __atomic_load_n(&native_wifi_note_n, __ATOMIC_ACQUIRE) : 0u;
    int off = snprintf(buf, sizeof(buf),
        "st=%d ep=%u id=0x%x mhi=0x%x smmu=0x%x pwr=0x%x phy=0x%x ltssm=0x%x noc=0x%x notes=%u",
        st, ep, id, mhi, smmu, pwr, phy, ltssm, noc, notes);
    if (off < 0) return ENOTSUP;
    if ((size_t)off >= sizeof(buf)) off = (int)sizeof(buf) - 1;
    if (&native_wifi_note[0][0] != NULL && notes > 0) {
        uint32_t count = notes < 6u ? notes : 6u;
        uint32_t start = notes - count;
        for (uint32_t k = 0; k < count && (size_t)off + 4 < sizeof(buf); ++k) {
            const char *line = native_wifi_note[(start + k) & 127u];
            if (!line[0]) continue;
            int w = snprintf(buf + off, sizeof(buf) - (size_t)off, " | %.111s", line);
            if (w <= 0) break;
            if ((size_t)w >= sizeof(buf) - (size_t)off) { off = (int)sizeof(buf) - 1; break; }
            off += w;
        }
    }
    return SYSCTL_OUT(req, buf, (size_t)off + 1);
}

SYSCTL_PROC(_kern, OID_AUTO, unixnu_wifi_diag,
            CTLTYPE_STRING | CTLFLAG_RD | CTLFLAG_LOCKED,
            NULL, 0, uke_wifi_diag_sysctl, "A",
            "muyu WCN7850 PCIe0/SMMU/MHI/ath12k live diagnostics");

static int uke_wifi_tx_sysctl SYSCTL_HANDLER_ARGS {
#pragma unused(oidp, arg1, arg2)
    char buf[2048];
    int off = 0;
    struct nw_wifi_status_diag st;
    memset(&st, 0, sizeof(st));
    if (nw_wifi_status_get != NULL) nw_wifi_status_get(&st);
    uint32_t stage = 0, scans = 0, frames = 0, beacons = 0, bss = 0;
    int last_err = 0;
    if (&nw_wifi_stats != NULL) {
        stage = nw_wifi_stats.stage; scans = nw_wifi_stats.scans;
        frames = nw_wifi_stats.frames; beacons = nw_wifi_stats.beacons;
        bss = nw_wifi_stats.bss_seen; last_err = nw_wifi_stats.last_err;
    }
    int w = snprintf(buf + off, sizeof(buf) - (size_t)off,
        "sta=%u res=%d mac=%02x:%02x:%02x:%02x:%02x:%02x bssid=%02x:%02x:%02x:%02x:%02x:%02x freq=%u rssi=%d ch=%u rate=%u | stage=%u scans=%u frames=%u beacons=%u bss=%u err=%d\n",
        st.state, st.result,
        st.mac[0], st.mac[1], st.mac[2], st.mac[3], st.mac[4], st.mac[5],
        st.bssid[0], st.bssid[1], st.bssid[2], st.bssid[3], st.bssid[4], st.bssid[5],
        st.freq_mhz, (int)st.signal_dbm, st.channels, st.tx_rate_100kbps,
        stage, scans, frames, beacons, bss, last_err);
    if (w > 0) off += ((size_t)w < sizeof(buf) - (size_t)off) ? w : (int)(sizeof(buf) - (size_t)off - 1);

    if (nw_wifi_tx_reasons != NULL && (size_t)off + 8 < sizeof(buf)) {
        char tx[192];
        tx[0] = '\0';
        nw_wifi_tx_reasons(tx, (int)sizeof(tx));
        w = snprintf(buf + off, sizeof(buf) - (size_t)off, "tx: %s\n", tx);
        if (w > 0) off += ((size_t)w < sizeof(buf) - (size_t)off) ? w : (int)(sizeof(buf) - (size_t)off - 1);
    }

    if (nw_wifi_buffer_stats_get != NULL && (size_t)off + 16 < sizeof(buf)) {
        struct nw_buffer_stats_diag bs;
        memset(&bs, 0, sizeof(bs));
        nw_wifi_buffer_stats_get(&bs);
        w = snprintf(buf + off, sizeof(buf) - (size_t)off,
            "buf: skb=%llu/%llu dma=%llu/%llu live=%llu peak=%llu fail=%llu\n",
            (unsigned long long)bs.skb_allocations, (unsigned long long)bs.skb_frees,
            (unsigned long long)bs.dma_allocations, (unsigned long long)bs.dma_frees,
            (unsigned long long)bs.live_dma, (unsigned long long)bs.peak_dma,
            (unsigned long long)bs.allocation_failures);
        if (w > 0) off += ((size_t)w < sizeof(buf) - (size_t)off) ? w : (int)(sizeof(buf) - (size_t)off - 1);
    }

    uint32_t notes = (&native_wifi_note_n != NULL) ? __atomic_load_n(&native_wifi_note_n, __ATOMIC_ACQUIRE) : 0u;
    if (&native_wifi_note[0][0] != NULL && notes > 0) {
        uint32_t count = notes < 14u ? notes : 14u;
        uint32_t start = notes - count;
        for (uint32_t k = 0; k < count && (size_t)off + 4 < sizeof(buf); ++k) {
            const char *line = native_wifi_note[(start + k) & 127u];
            if (!line[0]) continue;
            w = snprintf(buf + off, sizeof(buf) - (size_t)off, "%.111s\n", line);
            if (w <= 0) break;
            if ((size_t)w >= sizeof(buf) - (size_t)off) { off = (int)sizeof(buf) - 1; break; }
            off += w;
        }
    }
    return SYSCTL_OUT(req, buf, (size_t)off + 1);
}

SYSCTL_PROC(_kern, OID_AUTO, unixnu_wifi_tx,
            CTLTYPE_STRING | CTLFLAG_RD | CTLFLAG_LOCKED,
            NULL, 0, uke_wifi_tx_sysctl, "A",
            "muyu WCN7850 TX/RX/buffer/notes live diagnostics");

void uke_dpu9_sysctl_anchor(void) {}
