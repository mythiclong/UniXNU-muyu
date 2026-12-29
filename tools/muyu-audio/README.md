# Muyu speaker route check

Use Python 3.10+ to compare two local files from the **same** stock `muyu` ODM release. Only the Python standard library is required.

```sh
python3 tools/muyu-audio/check_speakers.py \
  "$ODM/etc/audio/sku_cliffs/resourcemanager_cliffs_mtp.xml" \
  "$ODM/etc/audio/sku_cliffs/mixer_paths_overlay_static.xml"
```

Set `ODM` to the root of an already extracted ODM tree. Keep that tree and the XML outside the repository. Run the synthetic tests without any vendor files using `python3 tools/muyu-audio/test_speakers.py`.

The checker selects `PAL_DEVICE_OUT_SPEAKER` by device ID. Other outputs can share its TDM back end. It checks the direct defaults for four channels, 48 kHz, 32 bits, the primary VA RX route and a declared speaker protection flag. It counts nested use cases separately because they can request different settings.

It also compares direct switch and profile pairs in the static overlay. The idle controls must be disabled, the main speaker path must cover four channels, and each of the four corner paths must select one distinct channel with a matching profile. The JSON field `channel_by_path_suffix` comes from the XML. Do not infer the bottom channel order from the control numbers.

Exit 0 means these declarations match the expected structure. Exit 1 means an input is unavailable or needs review. The checker never opens a mixer or controls a device. Inherited routes, dynamic overrides, a different control schema, calibration, actual amplifier identity, physical orientation and runtime playback require separate verification. A declared protection flag does not demonstrate that protection is active.

## 中文

指定同一版原厂 ODM 中的资源管理配置和静态混音覆盖文件。工具只读这两份 XML，合成测试不依赖任何厂商文件。

默认扬声器、听筒和其他输出可能共用同一个后端。检查器按设备标识选中默认扬声器，单独统计可能覆盖默认值的使用场景。它核对四声道、48 kHz、32 位、主播放路由与保护声明，再从每个角落的路径名称读取通道编号。不要根据编号顺序推测下方两个喇叭的位置。

输出仅代表静态配置。扬声器保护是否真正生效、功放型号、校准、物理方向和播放能力仍需独立核实。请勿将原厂 XML、设备转储或用户文件提交到仓库。

## Muyu playback on macOS 27.3

Run `tools/muyu-audio/run.sh` and `python3 scripts/check-wcn-power.py` from the device checkout.
The native host tests use ASan and UBSan. On macOS they include the CoreAudio
callbacks with local buffers. Run hal/build.sh to build and ad-hoc sign
~/projects/muyu-macos/phase3-inputs/ShengAudio.driver. This leaves the system HAL directory alone.

The original uke startOutput uses graph PREPARE and START after setting
PARAM_HW_EP_CLK_ATTR. Its explicit TX_CORE_MCLK vote belongs to microphone capture.
The local Linux q6prm.h maps VA_QAIF_IF0_IBIT to 0x550. The muyu DTS and
patch 0013 use QUI_MI2S_IBIT (0x10b) for QUINARY_MI2S_RX. That route does
not establish a VA TDM clock ID. Muyu follows the uke graph sequence and
checks clock presence on all four chips. BCLK ownership still needs a board test.
The Linux DTS labels 0x34 through 0x37 TL, BL, TR, BR. Music I2SCTRL2
RX fields combined with I2SCTRL1 channel selection give slots 2, 0, 1, 3
respectively. Check physical left and right with low-level stereo material.

Read sysctl -n kern.unixnu_audio with adsp=2. Before any client starts, expect
stage 17, service=1, running=0, mute=f and 8/8 silent transfers. While playing,
look for stage 18, advancing DMA counts, fault=0, mute=0 and attenuation_db=24
after fade-in. Stop should restore mute=f and running=0. No boot tone is generated.
A latched electrical fault or cleanup error blocks new starts until reboot.

- tdm_clk_status records the last clock check. 0 means unconfirmed, 1 graph started,
  2 all four CLKS asserted with NOCLKS clear, and -1 failed. tdm_hz is the configured
  rate. No frequency counter is available. PLLS alone is diagnostic.
- cmd_failure preserves the first command failure of an attempt through cleanup.
  1 means send/encode, 2 timeout, 3 DSP rejection, 4 missing map handle.
  cmd_op and cmd_status are hexadecimal. cmd_token is decimal.
- Worker errors -16/-17 cover prepare/start, -18 amplifier diagnostics, -19 silent DMA,
  -20 cleanup, -21 clock check, -22 muted power-up, -23 link loss, -24 starvation,
  -25 send, -26 write status, -27 completion timeout, -28 amp monitor/fade,
  -29 publication and -30 sleep registration.
