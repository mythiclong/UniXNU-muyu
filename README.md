# macOS 27.3 on Xiaomi Pad 7 Pro (`muyu`)

[中文](#中文) · [English](#english) · [Dual-Boot & Wireless Updater](tools/muyu-dualboot/) · [Porting Record](porting.toml)

---

<a id="中文"></a>
## 中文

在 **小米平板 7 Pro（`muyu` / Snapdragon 8s Gen 3 SM8635）** 上移植运行 **macOS 27.3（`26C5035r`）** 的源码仓库（基于 UniXNU，不分发系统镜像与闭源固件）。

目前已经打通 **Slot B 独立冷启动 + 全无线双内核更新**（A 槽原厂 HyperOS 3 零触碰），日常上网、键鼠、触控、Wi-Fi 自动回连和电池显示都可以直接用。放出来方便同机型的朋友复现，也欢迎大家一起把剩下的高刷、MT2 触控板、12 GB 内存和声音/蓝牙补齐。

### 当前真机状态（2026-12-28）

测试机型：小米平板 7 Pro 12 GB（天马 `o81` 3200×2136 屏 / Adreno 735 / WCN7850 / 原装 WN8030 磁吸键盘）

| 模块 | 状态 | 说明 |
| --- | --- | --- |
| **独立双系统与冷启动** | ✅ 可用 | `boot_b` 刷入 1.95 MiB 纯 UEFI 镜像即可脱机冷启；音量键上下选条目，电源键确认；A 槽 HyperOS 完好不动 |
| **无线双内核更新** | ✅ 可用 | 在 80 GiB `linux` 分区内隔离出 512 MiB `MUYUBOOT` FAT32 窗口，Wi-Fi 推送内核并保留 Current / Previous 双项回退 |
| **WCN7850 Wi-Fi** | ✅ 可用 | 5 GHz 连接、DHCP、SSH 稳定，开机和息屏唤醒后均可自动回连 |
| **原装 WN8030 键盘 & 电池** | ✅ 可用 | 接入本机 QTEE `devauth` 后彻底解决 2 分钟断连；唤醒即用；电池充放电状态实时更新 |
| **触屏 & 触控板** | ⚠️ 部分可用 | 原生触屏正常；触控板在指针模式（`uke-mt2=0`）下单击、拖拽、常规双指/三指可用，但暂不支持双指右划关通知、原生压感和键盘按键亮屏 |
| **显示 & GPU 加速** | ⚠️ 部分可用 | 3200×2136 原生分辨率 + Metal 加速可用，已修复 GPU 中断转发与 DCVS 提频，日常明显顺畅不少；但连续滚动仍有偶发卡顿，`ubwc=0` 压缩直出尚未命中 |
| **内存 & 浏览器** | ⚠️ 部分可用 | 当前可见 6 GiB 内存；开启 `vm-align-16k=1` 后 Chromium/Edge 可在 4K 页内核上原生打开网页；Safari 的 AppCryptex 自动挂载仍待收尾 |
| **四扬声器 & 蓝牙** | 🚧 待开发 | AW88261 音频与 WCN7850 蓝牙尚未点亮 |

### 主要改动与亮点

- **摆脱 Fastboot 的无线刷内核链路**：`uefi-uke` 里新增了只读 SM8635 UFS 驱动（`UkeUfsDxe`）和 SPMI 物理按键驱动（`KeypadDeviceLib`），XNU 侧 `NativeUfs` 暴露严格限界的 512 MiB `MUYUBOOT` 可写块设备。改完内核在 Mac 上一行 `push-kernel-wifi.sh` + 平板 `sudo reboot` 就能换新内核，挂了按音量减选上一版直接回退。
- **Wi-Fi 自动回连修复**：修掉了定向扫描完成时序、用户态 32→64 频点截断，以及 `WifiNet.cpp` 把 24 MHz tick 直接当纳秒导致 CoreWiFi 误判扫描结果过期一百多秒的 Bug。
- **原装键盘稳定性与触控板**：动态查 `cmd-db` 电压地址、补齐 QTEE `devauth` 防护与唤醒恢复、修正 MT2 `0x7F` 长度头并打磨了 `uke-mt2=0` 点击与拖拽。
- **GPU 流畅度修复**：补上了 `GpuPowerProbe` 缺失的 `native_adreno_gpu_interrupt()` 转发（之前每帧等 12 ms 兜底超时）与 10 万次中断永久关闭 Bug，修了 Fence Watch 竞态并加上显示负载 DCVS 提频和 `kern.unixnu_display` 诊断指标。
- **Chromium/Edge 4K 页崩溃**：定位到 V8 `freeze_flags_after_init` 的 16 KiB 对齐断言（`SIGTRAP`），开启内核内建 `vm-align-16k=1` 后免参数原生运行。

### 欢迎一起探路（Help Wanted）

目前几个最值得攻克的方向，线索都已经整理好了，欢迎直接提 PR 或开 Issue 交流：

1. **冲真 60~120 帧（`ubwc=0` 与 `timeout_pending`）**：目前中断唤醒基本无漏报，剩余长帧集中在 GPU 渲染端本身。可以从 `kern.unixnu_display` / `kern.unixnu_dpu9_ubwc_diag` 入手，排查 3200×2136 为何没有命中 UBWC 压缩直出。
2. **原生 MT2 触控板手势**：`KeyboardCover.cpp` 里的 `0x7F` 长度头 Bug 已修，但无压感执行器下的 Force Touch 点击和双指右划关通知还需要进一步调试。
3. **12 GB 内存解锁**：当前 `board.toml` 固定配了 6 GiB（`owned_memory_size = "0x180000000"`），实机拉出 EFI 内存表并核对 DMA/保留区后可以逐步往上扩（详见 [docs/muyu-pass2.md](docs/muyu-pass2.md)）。
4. **AW88261 四扬声器音频 & WCN7850 蓝牙**：需要对照原厂设备树补齐 ADSP 路由/功放复位与蓝牙上电/HCI 链路。
5. **Safari AppCryptex 自动挂载**：目前 `AppCryptex` 会挂在 `/Volumes/AppCryptex` 而不是 `/System/Volumes/Preboot/Cryptexes/App`，需要理顺启动期挂载与服务时序。

---

<a id="english"></a>
## English

Source-level **macOS 27.3 (`26C5035r`)** port for the **Xiaomi Pad 7 Pro (`muyu`, Snapdragon 8s Gen 3 / SM8635)** built on UniXNU. No Apple OS images or proprietary firmware are distributed here.

Standalone **Slot B cold boot + wireless dual-kernel updates** are now working without touching Slot A HyperOS 3. Sharing this repository so anyone with the same tablet can reproduce the setup and help push the remaining hardware features forward.

### Hardware Status (2026-12-28)

Tested on Xiaomi Pad 7 Pro 12 GB (Tianma `o81` 3200×2136 panel / Adreno 735 / WCN7850 / WN8030 magnetic keyboard):

| Area | Status | Notes |
| --- | --- | --- |
| **Dual-Boot & Cold Boot** | ✅ Working | Standalone 1.95 MiB UEFI image in `boot_b`; Vol± / Power menu navigation; Slot A HyperOS untouched |
| **Wireless Kernel Updates** | ✅ Working | Bounded 512 MiB FAT32 `MUYUBOOT` window inside the 80 GiB `linux` partition with Current / Previous rollback |
| **WCN7850 Wi-Fi** | ✅ Working | 5 GHz data, DHCP, SSH; auto-joins on both cold boot and sleep/wake |
| **WN8030 Keyboard & Battery** | ✅ Working | QTEE `devauth` fixes the 2-minute disconnect; resumes after wake; real-time battery status via `0x50` push |
| **Touch & Touchpad** | ⚠️ Partial | Native touchscreen works; touchpad pointer mode (`uke-mt2=0`) handles clicks, drags and 2/3-finger gestures, but 2-finger notification swipe, Force Touch and key-to-wake still need work |
| **Display & GPU** | ⚠️ Partial | Native 3200×2136 Metal desktop with GPU IRQ forwarding, fence-watch race fix and DCVS boost; occasional scroll stutter remains (`ubwc=0`) |
| **RAM & Browsers** | ⚠️ Partial | 6 GiB visible on the 12 GB SKU; `vm-align-16k=1` lets Chromium/Edge run natively on the 4 KiB kernel; Safari AppCryptex startup still needs work |
| **Speakers & Bluetooth** | 🚧 Help Wanted | AW88261 quad speakers and WCN7850 Bluetooth not yet brought up |

### What's New in This Port

- **Wireless Dual-Kernel Workflow**: Added a read-only SM8635 UEFI UFS driver (`UkeUfsDxe`) and SPMI keypad driver (`KeypadDeviceLib`) in `uefi-uke`, plus a strictly clamped 512 MiB `MUYUBOOT` writable block device in `NativeUfs.cpp`. Update kernels over Wi-Fi with `tools/muyu-dualboot/push-kernel-wifi.sh` + `sudo reboot`, with manual rollback to the previous known-good kernel via Vol−/Power.
- **Wi-Fi Auto-Join**: Fixed queued scan completion order, bumped userspace supplicant frequency limit from 32 to 64, and fixed `WifiNet.cpp` writing raw 24 MHz ticks instead of nanoseconds into scan timestamps (which made CoreWiFi discard fresh APs as >140s stale).
- **Keyboard & Touchpad**: Dynamic `cmd-db` regulator lookup, QTEE `devauth` image guard, wake recovery, MT2 `0x7F` length-prefix fix, and polished `uke-mt2=0` pointer click/drag/scroll handling.
- **GPU & Frame Pacing**: Wired missing `native_adreno_gpu_interrupt()` forwarding in `GpuPowerProbe.cpp` (eliminating 12 ms fallback stalls), replaced the 100k lifetime IRQ kill-switch with per-second storm protection, fixed fence-watch races, added display-demand DCVS boost, and exposed `kern.unixnu_display`.
- **Chromium / Edge on 4K Pages**: Diagnosed V8 `freeze_flags_after_init` 16 KiB alignment trap (`SIGTRAP`); enabling `vm-align-16k=1` lets Edge run natively without flags.

### Help Wanted

1. **Higher FPS (`ubwc=0` & `timeout_pending`)**: Remaining scroll stutters are on the GPU producer side (`timeout_ready` is near zero). Investigate why 3200×2136 surfaces stay linear instead of UBWC-compressed via `kern.unixnu_display` and `kern.unixnu_dpu9_ubwc_diag`.
2. **Native MT2 Trackpad**: `0x7F` feature framing is fixed in `KeyboardCover.cpp`, but Force Touch click without an actuator and 2-finger notification dismissal still need tuning.
3. **>6 GiB RAM**: `board.toml` currently pins `owned_memory_size = "0x180000000"` (6 GiB). Audit the live EFI memory map and DMA reachability before expanding (see [docs/muyu-pass2.md](docs/muyu-pass2.md)).
4. **AW88261 Audio & WCN7850 Bluetooth**: Bring up quad-speaker ADSP/amp routing and Bluetooth HCI/coexistence.
5. **Safari AppCryptex**: Wire automatic mounting of `AppCryptex` to `/System/Volumes/Preboot/Cryptexes/App` at boot.

---

<a id="build"></a>
## Companion Repos & Build · 配套仓库与构建

Place the three companion repositories side-by-side in one workspace:

| Directory | Repository | Branch | Role |
| --- | --- | --- | --- |
| `UniXNU-uke` | [yym108/UniXNU-muyu](https://github.com/yym108/UniXNU-muyu) | `muyu-local` | Board config, drivers, boot args & [wireless updater](tools/muyu-dualboot/) |
| `uefi-uke` | [yym108/uefi-uke](https://github.com/yym108/uefi-uke) | `muyu-slotb-boot` | BootShim, SPMI physical buttons (`KeypadDeviceLib`) & read-only UFS (`UkeUfsDxe`) |
| `UniXNU` | [yym108/UniXNU](https://github.com/yym108/UniXNU) | `muyu-local` | Kernel build/prelink (`Xcode 27` `ld_prime` fixes), 56 GiB Data seed & `MuyuBoot` config discovery |

### Touch panel selection · 触控面板选择

先从原系统确认面板型号。小米平板 7 Pro 的固件目录可能同时包含两个版本。
本地构建前设置 `MUYU_TOUCH_PANEL=csot`（华星）或 `MUYU_TOUCH_PANEL=tm`（天马）。
明确指定后，生成脚本要求有对应的 245760 字节文件。文件名和大小无法验证固件内容。
华星屏的 macOS 触控效果仍待实测。

Identify the panel on the stock OS first. Both files can be present.
Place your own matching `novatek_nt36532_o81_fw_<panel>.bin` under
`.cache/firmware/novatek/` in the device build tree. For local build
steps that call `scripts/gen-touch-firmware.py`, export one of the following.

```sh
# export MUYU_TOUCH_PANEL=csot  # CSOT
# export MUYU_TOUCH_PANEL=tm  # Tianma
```

An explicit selection requires the matching 245760-byte file and cannot
be combined with a positional path. It checks the filename and size only.
Leaving the variable unset preserves the existing path override, Tianma
default and empty-slot behavior. Keep firmware and generated C files out
of Git. Run `python3 scripts/test-touch-firmware.py` with synthetic inputs
on a host. CSOT touch on macOS still needs hardware testing.

The independent touch-core test uses synthetic sensor frames. It checks
the raw centroid and the filtered motion separately.

```sh
NVT=drivers/NativeNovatekTouch
cc -std=c11 "$NVT/Test/touch-core.c" "$NVT/NvtTouchCore.c" -lm -o touch-core-test
./touch-core-test
```

### Host Requirements (macOS)

Xcode, Python 3.12, LLVM/LLD, `dtc`, `mtools`, plus your own extracted `26C5035r` IPSW (`Mac17,11`), stock `muyu.dtb`, and device firmware (GPU, Tianma `o81` touch, WN8030 MCU & QTEE `devauth`, WCN7850 Wi-Fi). See [docs/MACOS-BUILD.md](docs/MACOS-BUILD.md) for host toolchain setup and [tools/muyu-dualboot/README.md](tools/muyu-dualboot/README.md) for the dual-boot & wireless update runbook.

```sh
# 1. Bootstrap & full kernel build (from UniXNU/)
cd UniXNU
./unixnu defconfig bootstrap_defconfig -D ../UniXNU-uke
./unixnu build kernel --skip-prelink -D ../UniXNU-uke
./unixnu defconfig muyu-macos_defconfig -D ../UniXNU-uke
./unixnu tree -D ../UniXNU-uke
# Stage bootstrap kernel.macho/kernel.json candidates & extracted firmware into tree/.cache/firmware/
./unixnu build kernel -D ../UniXNU-uke
./unixnu build firmware -D ../UniXNU-uke --uefi ../uefi-uke

# 2. Pack payload & run host tests
export UNIXNU_KERNELCACHE=/path/to/kernelcache.decompressed
./unixnu payload -D ../UniXNU-uke \
  --owner-trust-cache /path/to/owner-trust-wifi.bundle \
  --data-ramdisk /path/to/data-56g.dbr \
  --gpu-addon /path/to/gpuaddon-macos27-wifi.bin \
  --unique-chip-id 0x12345678
python3 ../UniXNU-uke/tools/muyu-dualboot/tests/run.py
```

> **Safety reminder:** Always back up both boot slots and your data before touching partitions. `MUYUBOOT` starts at **+20 GiB inside the `linux` partition** (not disk offset 20 GiB) — verify your exact partition layout first and never format the parent disk.

---

## Legal, Credits & License · 声明、致谢与许可

- **No proprietary binaries**: This repository contains source code and tooling only — no Apple OS/IPSW files and no Xiaomi/Qualcomm firmware blobs. Extract them from your own device and IPSW.
- **Credits**: Huge thanks to [SuRanHF/UniXNU-muyu](https://github.com/SuRanHF/UniXNU-muyu), [TongHuaQWQ/UniXNU](https://github.com/TongHuaQWQ/UniXNU), [Allenwdk/uefi-uke](https://github.com/Allenwdk/uefi-uke), and the UniXNU community.
- **License**: [BSD-2-Clause-Patent](LICENSE) (individual upstream components retain their own licenses).
