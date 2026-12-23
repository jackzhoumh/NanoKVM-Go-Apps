---
name: nanokvm-voice-audio-test
description: 核验 NanoKVM Voice Record 的 MCP、WebRTC、音频同步、声道映射、格式自检、封尾与恢复。
---

# 核验多声道录音

仅限 NanoKVM-Go-Apps。先从 Git 根核对 `docs/AGENTS.md` 与 `_sdk/appbase.py`，
读 `docs/voice-record/AGENTS.md` 和 `docs/voice-record/voice-record.md`。路径相对工程根。

## 合成信号与异常链路

1. 使用 `voice-record/tests/test_channels.py` 和 `voice-record/tests/test_rates.py`
   的独立频率信号与时间轴。只查本机原厂开关、授权和媒体能力，区分已连接与首个有效帧。
   无授权不启动麦克风或真实录音，不改原厂音频设备。
2. 验被控端左右差异、实际单声道复制标记、三只麦克风与 3～8 声道布局。按 48 kHz、
   每帧 960 样本对齐。断线补零，记录半开缺口。检查原位恢复、撤权、迟到帧和 100 帧边界。
3. 十种格式按真实能力逐个往返，不能装下全部声道则按顺序拆分，立体声不拆。
   核对主副共同采样率、分段编号、首尾与段内缺帧、无损逐样本、单编码器失败继续另一输出。
   共享空间不足两路停止。复核已收帧、尾包、索引、异常片段和断电恢复。
4. 用 `voice-record/tests/test_recording.py` 测倒计时、已触发预约、完全退出与重开。
   错过不补录，已封尾不续录。保留已有录音和未来预约，异常封存不得记成功。

## 输出

分格式列实际布局、时长、丢帧区间、编码结果和复现入口。模拟 WebRTC、回环、设备声卡、
存储介质及持续负载分开记录，禁止将合成回环写成真实录音验收。
