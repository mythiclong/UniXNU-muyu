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
