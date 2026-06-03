#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Windows 11 智能语音输入法 v1.0
离线语音识别 + 中文联想 + 自动输入到当前应用
就像输入法一样：按快捷键 → 说话 → 文字自动上屏
"""

import sys
import time
import threading
import traceback
import ctypes

if sys.stdout is not None:
    sys.stdout.reconfigure(encoding='utf-8')

# ── Single-instance guard (Windows named mutex) ─────────────
MUTEX_NAME = 'VoiceIME_SingleInstance_Mutex_2A3F'
kernel32 = ctypes.windll.kernel32
mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)
already_running = (ctypes.GetLastError() == 183)  # ERROR_ALREADY_EXISTS

if already_running:
    # Bring existing window to front and exit
    user32 = ctypes.windll.user32
    hwnd = user32.FindWindowW(None, '语音输入')
    if hwnd:
        user32.ShowWindow(hwnd, 1)     # SW_SHOWNORMAL
        user32.SetForegroundWindow(hwnd)
        user32.ShowWindow(hwnd, 1)     # bring to top
    sys.exit(0)

print('=' * 55)
print('  Windows 11 智能语音输入法 v1.0')
print('  离线语音识别 | 中文联想 | 自动输入')
print('=' * 55)
print()
print('首次启动会自动下载语音模型(约42MB)，请保持网络畅通。')
print()

from app import VoiceIME

app = VoiceIME()

# Step 1: Create UI on main thread (starts hidden, shows on Alt+\`)
print('正在创建界面...')
app.create_ui()

# Start main-thread event pump (must run on main thread for tkinter safety)
app.start_pump()

# Step 2: Init backend in bg thread
ok = [False]
msg = ['']
done = threading.Event()

def init_task():
    try:
        s, m = app.init_backend()
        ok[0], msg[0] = s, m
    except Exception as e:
        ok[0], msg[0] = False, str(e)
        traceback.print_exc()
    finally:
        done.set()

t = threading.Thread(target=init_task, daemon=True)
t.start()

spin = '⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'
i = 0
while t.is_alive() and not done.is_set():
    print(f'\r  {spin[i%len(spin)]} 正在初始化...', end='', flush=True)
    i += 1
    time.sleep(0.1)

t.join(timeout=3)
print()

if not ok[0]:
    print(f'\n✗ 初始化失败: {msg[0]}')
    print('\n请检查:')
    print('  1. 网络连接（首次需下载模型）')
    print('  2. 麦克风是否正常')
    print('  3. 以管理员身份运行一次（用于全局热键 Alt+\`）')
    # In GUI mode stdin may be None; show error dialog if possible
    import tkinter.messagebox as _mb
    try:
        _mb.showerror('语音输入法 - 初始化失败',
                       f'初始化失败: {msg[0]}\n\n'
                       '请检查:\n'
                       '  1. 网络连接（首次需下载模型）\n'
                       '  2. 麦克风是否正常\n'
                       '  3. 以管理员身份运行一次')
    except Exception:
        pass
    sys.exit(1)

print()
print('✓ 初始化完成！语音输入法已就绪')
print()
print('使用说明:')
print('  ┌──────────────────────────────────────────┐')
print('  │  Alt+\`             → 开始/停止录音           │')
print('  │  说话后文字自动输入到当前应用              │')
print('  │  联想词: 按数字键 1-6 或点击选择          │')
print('  │  关闭窗口 → 最小化到系统托盘              │')
print('  │  托盘图标右键 → 菜单                      │')
print('  └──────────────────────────────────────────┘')
print()
print('提示: 说话后文字会自动上屏（粘贴到当前窗口）')
print('=' * 55)

try:
    app.run()
except KeyboardInterrupt:
    print('\n退出...')
except Exception as e:
    print(f'\n错误: {e}')
    traceback.print_exc()
    import tkinter.messagebox as _mb
    try:
        _mb.showerror('语音输入法 - 错误', f'发生错误: {e}')
    except Exception:
        pass
finally:
    try:
        app._cleanup()
    except Exception:
        pass
