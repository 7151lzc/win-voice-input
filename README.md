# Windows 11 智能语音输入法 🎤

> 离线语音识别 + 中文智能联想 + 自动输入 — 像输入法一样使用语音打字

[![Python](https://img.shields.io/badge/Python-3.9+-blue.svg)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-lightgrey.svg)]()
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

---

## 📖 简介

**Win Voice Input** 是一款 Windows 平台上的智能语音输入工具。按下 `Alt+`` ` 开始说话，识别结果自动键入到当前激活的应用程序中——无需复制粘贴，无需切换窗口，就像系统自带输入法一样自然。

核心能力：
- 🔌 **完全离线** — 基于 [Vosk](https://alphacephei.com/vosk/) 离线语音识别引擎，隐私数据不离开本机
- 🇨🇳 **中文优化** — 内置 jieba 分词 + Trie 树词库，支持 15000+ 中文词汇的智能联想
- ⚡ **即时上屏** — 通过 Win32 `SendInput` Unicode 注入，识别结果直接打字到当前窗口
- 🎯 **无焦点窃取** — 浮窗显示时不会抢走当前应用的焦点，不影响工作流

---

## ✨ 功能特性

| 功能 | 说明 |
|------|------|
| 🎙️ 一键录音 | `Alt+`` ` 全局热键，随时随地开始/停止录音 |
| 📝 实时反馈 | 浮动窗口显示识别中文本（partial）和已确认文本（final） |
| 🧠 中文联想 | 基于 jieba 分词 + 前缀树 + Bigram 的上下文预测引擎 |
| 🔤 自动上屏 | Unicode SendInput 注入，支持任意应用程序（记事本、Word、浏览器等） |
| 📥 系统托盘 | 最小化到托盘，右键菜单快速操作 |
| 🔒 单实例 | Windows Mutex 保证只运行一个实例 |
| 🌐 自动下载 | 首次启动自动下载 Vosk 中文模型（~42MB） |

---

## 🚀 快速开始

### 环境要求

- **操作系统**: Windows 10 / Windows 11 (64-bit)
- **Python**: 3.9 或更高版本
- **麦克风**: 正常工作的音频输入设备

### 安装步骤

```bash
# 1. 克隆仓库
git clone https://github.com/7151lzc/win-voice-input.git
cd win-voice-input

# 2. 安装依赖
pip install -r requirements.txt

# 3. 运行（首次启动会自动下载语音模型）
python main.py
```

> 💡 **提示**: 首次启动会自动从 Vosk 官方下载中文语音模型（约 42MB），请保持网络畅通。下载完成后模型保存在本地，后续使用无需联网。

### 打包为 EXE（可选）

```bash
pip install pyinstaller
pyinstaller --onefile --windowed --name "语音输入法" main.py
```

---

## ⌨️ 使用方法

| 操作 | 说明 |
|------|------|
| `Alt+`` ` | 开始 / 停止录音 |
| 说话 | 识别结果自动输入到当前窗口 |
| `Esc` | 关闭浮动窗口 / 停止录音 |
| 拖动窗口 | 鼠标拖拽浮窗标题栏任意移动 |
| 关闭按钮 `✕` | 最小化到系统托盘 |
| 托盘图标右键 | 显示菜单（显示/隐藏、录音开关、退出） |

### 工作流程

```
┌─────────────┐    ┌──────────────┐    ┌─────────────┐    ┌──────────────┐
│  Alt+` 录音  │ ──▶│ Vosk 离线识别 │ ──▶│  即时上屏    │ ──▶│  当前应用     │
│  (热键触发)  │    │  (中文模型)   │    │ (SendInput) │    │ (任意窗口)    │
└─────────────┘    └──────────────┘    └─────────────┘    └──────────────┘
```

---

## 🏗️ 项目结构

```
win-voice-input/
├── main.py           # 入口文件 — 单实例守卫、初始化流程、启动界面
├── app.py            # 核心应用 — VoiceIME 主控类（热键、录音、上屏编排）
├── recognizer.py     # 语音识别 — Vosk 引擎封装、音频流处理、模型下载
├── predictor.py      # 中文联想 — jieba 分词 + Trie 树 + Bigram 预测引擎
├── ui.py             # 浮动窗口 — tkinter 无边框窗口、状态显示、拖拽
├── requirements.txt  # Python 依赖清单
├── data/             # 用户数据目录（自定义词典等）
│   └── custom_dict.txt
└── models/           # Vosk 语音模型（自动下载）
    └── vosk-model-small-cn-0.22/
```

### 核心模块说明

| 模块 | 职责 |
|------|------|
| `main.py` | 程序入口，Windows Mutex 单实例保护，初始化引导 |
| `app.py` | **VoiceIME** — 主状态机，协调录音→识别→上屏全流程，全局热键注册（`RegisterHotKey` + `GetAsyncKeyState` 双保险） |
| `recognizer.py` | **SpeechRecognizer** — Vosk 离线引擎封装，`sounddevice` 音频采集，模型自动下载/解压，线程安全的录音控制 |
| `predictor.py` | **WordPredictor** — 基于 jieba 分词词典构建 Trie 前缀树（Top 15000 词），Bigram 字符级上下文联想，内置 80+ 常用短语补全 map |
| `ui.py` | **VoiceInputUI** — tkinter 无边框悬浮窗，`SetWindowPos` 无焦点显示，录音状态红点指示器，窗口拖拽 |

---

## 🔧 技术细节

### 语音识别

- 使用 **Vosk** 离线识别引擎（`vosk-model-small-cn-0.22`，~42MB）
- 音频参数：16kHz 采样率、单声道、16-bit
- 支持 partial（中间结果）和 final（最终结果）两种回调
- 静音超时 2 秒自动断句

### 文字上屏

- 通过 Win32 `SendInput` API 直接注入 Unicode 按键事件
- 无需剪贴板中转，不干扰用户的剪贴板内容
- 分批发送（每批 20 字符），避免阻塞

### 中文联想

- **Trie 前缀树** — 从 jieba 词库加载高频词（频率 ≥50，长度 ≤8，Top 15000）
- **Bigram 模型** — 字符级二元组统计，用于上下文预测
- **短语补全** — 内置 80+ 组常用中文短语映射（如 "谢谢" → "谢谢大家"）
- 支持自定义词典（`data/custom_dict.txt`，jieba 格式）

### 全局热键

- **方案一**: `RegisterHotKey` Win32 API（需管理员权限）
- **方案二**: `GetAsyncKeyState` 轮询（50ms 间隔，无需管理员权限）
- 双方案并行，确保在各种情况下热键都能正常工作

---

## 📋 依赖清单

```
vosk>=0.3.45          # 离线语音识别引擎
sounddevice>=0.4.6    # 音频采集
soundfile>=0.12.1     # 音频文件读写
pystray>=0.19.5       # 系统托盘图标
Pillow>=9.0.0         # 托盘图标绘制
jieba>=0.42.1         # 中文分词
pypinyin>=0.47.1      # 拼音转换
requests>=2.28.0      # HTTP 请求（模型下载）
```

---

## ❓ 常见问题

### Q: 启动时提示模型下载失败？
A: 检查网络连接，确保能访问 `alphacephei.com`。也可以手动下载模型并解压到 `models/vosk-model-small-cn-0.22/` 目录。

### Q: 热键 Alt+` 不生效？
A: 尝试以**管理员身份**运行程序。`RegisterHotKey` API 在非管理员权限下可能被其他程序抢占。

### Q: 识别准确率不高？
A: Vosk 小模型（42MB）在准确率和体积之间做了平衡。如需更高准确率，可以下载大模型（~1.4GB）替换，修改 `recognizer.py` 中的 `VOSK_CN_MODEL_URL` 即可。

### Q: 录音没有声音？
A: 检查麦克风权限设置（Windows 设置 → 隐私 → 麦克风），确保 Python 有权限访问音频设备。

---

## 📄 开源协议

MIT License — 详见 [LICENSE](LICENSE) 文件。

---

## 🙏 致谢

- [Vosk](https://alphacephei.com/vosk/) — 离线语音识别引擎
- [jieba](https://github.com/fxsjy/jieba) — 中文分词库
- [sounddevice](https://python-sounddevice.readthedocs.io/) — Python 音频接口
