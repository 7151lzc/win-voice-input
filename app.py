"""Voice input method — auto-types recognized speech into the active app.

Flow: Alt+` starts recording → speech is recognized → every final utterance
is typed immediately via Unicode SendInput (no clipboard).  No prediction UI.
"""

import os
import sys
import threading
import time
import atexit
import queue
import ctypes
from ctypes import wintypes

import pystray
from PIL import Image, ImageDraw

# ── Win32 SendInput (Unicode keystroke injection) ──────────────────

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("ki", _KEYBDINPUT),
        ("padding", ctypes.c_ubyte * 8),
    ]


_User32SendInput = ctypes.windll.user32.SendInput
_User32SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
_User32SendInput.restype = wintypes.UINT


def _send_unicode_text(text: str):
    """Type *text* into the currently focused window via Unicode SendInput.

    Thread-safe — uses system-level input synthesis, no clipboard, no
    message pump required.  Works from any thread.
    """
    if not text:
        return
    BATCH = 40  # 20 chars per batch (2 INPUTs per char)
    for offset in range(0, len(text), BATCH // 2):
        chunk = text[offset : offset + BATCH // 2]
        n = len(chunk)
        inputs = (_INPUT * (n * 2))()
        for i, ch in enumerate(chunk):
            code = ord(ch)
            inputs[i * 2].type = INPUT_KEYBOARD
            inputs[i * 2].ki.wVk = 0
            inputs[i * 2].ki.wScan = code
            inputs[i * 2].ki.dwFlags = KEYEVENTF_UNICODE
            inputs[i * 2 + 1].type = INPUT_KEYBOARD
            inputs[i * 2 + 1].ki.wVk = 0
            inputs[i * 2 + 1].ki.wScan = code
            inputs[i * 2 + 1].ki.dwFlags = KEYEVENTF_UNICODE | KEYEVENTF_KEYUP
        p = ctypes.cast(inputs, ctypes.POINTER(_INPUT))
        _User32SendInput(n * 2, p, ctypes.sizeof(_INPUT))
        time.sleep(0.01)  # tiny gap between batches


from predictor import WordPredictor
from recognizer import create_recognizer
from ui import VoiceInputUI

# ── Win32 helpers ──────────────────────────────────────────────────

MOD_ALT = 0x0001
MOD_NOREPEAT = 0x4000
VK_OEM_3 = 0xC0
HOTKEY_ID = 0x42

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32


def _tray_icon():
    s = 64
    img = Image.new('RGBA', (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx, cy = s // 2, s // 2 - 4
    d.rounded_rectangle([cx - 9, cy - 14, cx + 9, cy + 14], radius=6,
                        fill=(0, 120, 212, 255))
    d.arc([cx - 14, cy + 8, cx + 14, cy + 22], 0, 180,
          fill=(0, 120, 212, 255), width=4)
    d.line([cx, cy + 20, cx, cy + 30], fill=(0, 120, 212, 255), width=4)
    d.rounded_rectangle([cx - 12, cy + 28, cx + 12, cy + 34], radius=3,
                        fill=(0, 120, 212, 255))
    return img


# ═══════════════════════════════════════════════════════════════════
#  VoiceIME
# ═══════════════════════════════════════════════════════════════════

class VoiceIME:
    """Speech-to-text IME — Alt+` toggles recording, results type instantly."""

    def __init__(self):
        self._data_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                      'data')
        os.makedirs(self._data_dir, exist_ok=True)

        self._rec = create_recognizer()
        self._pred = WordPredictor()
        self._custom_dict = os.path.join(self._data_dir, 'custom_dict.txt')

        # UI — no prediction callbacks needed
        self._ui = VoiceInputUI(
            on_toggle_record=self._request_toggle,
            on_clear=self._clear_text,
            on_exit=self._hide_window,
        )

        # State
        self._busy = False
        self._buffer = ''          # accumulated finalized text (for display)
        self._tray = None
        self._tray_thread = None
        self._last_toggle = 0
        self._hotkey_handles = []

        # Cross-thread queues (main thread drains them in the pump)
        self._status_queue = queue.Queue()
        self._partial_queue = queue.Queue()
        self._toggle_requested = False

        # Recognizer callbacks
        self._rec.on_partial_result = self._on_partial
        self._rec.on_final_result = self._on_final
        self._rec.on_error = self._on_error

        atexit.register(self._cleanup)

    # ── init ────────────────────────────────────────────────────

    def create_ui(self):
        self._ui.create_window()

    def start_pump(self):
        self._start_main_thread_pump()

    def init_backend(self):
        """Load predictor dictionary + Vosk model (runs on bg thread)."""
        self._status('正在加载词库...')
        try:
            self._pred.initialize(self._custom_dict)
            self._status(f'词库就绪 ({len(self._pred._word_freq):,} 词)')
        except Exception as e:
            self._status(f'词库: {e}', err=True)

        self._status('正在检查语音模型...')
        def dl_progress(pct, msg):
            self._status(msg)
        ok, msg = self._rec.ensure_model(progress_callback=dl_progress)
        if not ok:
            self._status(f'模型: {msg}', err=True)
            return False, msg

        self._status('正在加载模型...')
        if not self._rec.load_model():
            self._status('模型加载失败', err=True)
            return False, '模型加载失败'

        self._register_hotkey()
        self._start_tray()
        self._status('就绪 · Alt+` 录音')
        return True, 'ok'

    # ── status (thread-safe) ────────────────────────────────────

    def _status(self, msg, err=False):
        try:
            self._status_queue.put((msg, err))
        except Exception:
            pass

    # ── Main-thread pump (50 ms tick) ───────────────────────────

    def _start_main_thread_pump(self):
        def pump():
            if not self._ui.root:
                return
            try:
                # Hotkey polling
                self._check_alt_grave()

                # Toggle request
                if self._toggle_requested:
                    self._toggle_requested = False
                    self._do_toggle()

                # Status updates
                while True:
                    try:
                        msg, err = self._status_queue.get_nowait()
                        self._ui.set_status(msg, err)
                    except queue.Empty:
                        break

                # Partial (interim) results → show in UI as feedback
                while True:
                    try:
                        text = self._partial_queue.get_nowait()
                        self._ui.update_partial(text)
                    except queue.Empty:
                        break

            except Exception:
                import traceback
                traceback.print_exc()
            finally:
                if self._ui.root:
                    self._ui.root.after(50, pump)

        if self._ui.root:
            self._ui.root.after(100, pump)

    # ── Hotkey (Alt+`) ──────────────────────────────────────────

    def _register_hotkey(self):
        hwnd = self._get_hwnd()
        if hwnd:
            try:
                r = user32.RegisterHotKey(
                    wintypes.HWND(hwnd), HOTKEY_ID,
                    MOD_ALT | MOD_NOREPEAT, VK_OEM_3)
                if r != 0:
                    self._hotkey_handles.append(HOTKEY_ID)
                    print('[hotkey] RegisterHotKey OK')
            except Exception as e:
                print(f'[hotkey] RegisterHotKey: {e}')

        self._poll_alt_grave = True
        self._alt_grave_was_triggered = False
        print('[hotkey] GetAsyncKeyState polling active')
        self._status('热键: Alt+`')

    def _get_hwnd(self):
        if not self._ui.root:
            return None
        try:
            return int(self._ui.root.frame(), 16)
        except Exception:
            return None

    _VK_MENU = 0x12
    _VK_OEM_3 = 0xC0

    def _check_alt_grave(self):
        if not getattr(self, '_poll_alt_grave', False):
            return
        try:
            alt = (user32.GetAsyncKeyState(self._VK_MENU) & 0x8000) != 0
            grave = (user32.GetAsyncKeyState(self._VK_OEM_3) & 0x8000) != 0
            if alt and grave:
                if not self._alt_grave_was_triggered:
                    self._alt_grave_was_triggered = True
                    self._toggle_requested = True
            else:
                self._alt_grave_was_triggered = False
        except Exception:
            pass

    def _request_toggle(self):
        self._toggle_requested = True

    def _hide_window(self):
        self._ui.hide()

    # ── Tray ────────────────────────────────────────────────────

    def _start_tray(self):
        if self._tray_thread and self._tray_thread.is_alive():
            return
        self._tray_thread = threading.Thread(target=self._tray_loop, daemon=True)
        self._tray_thread.start()

    def _tray_loop(self):
        icon = _tray_icon()
        m = pystray.Menu(
            pystray.MenuItem('显示/隐藏', lambda i, item: self._ui.toggle_visible(),
                             default=True),
            pystray.MenuItem('录音开/关', lambda i, item: self._request_toggle()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem('退出', lambda i, item: (
                icon.stop(), self._cleanup(), os._exit(0))),
        )
        self._tray = pystray.Icon('vim', icon, '语音输入法 (Alt+`)', m)
        try:
            self._tray.run()
        except Exception:
            pass

    # ── Recording ───────────────────────────────────────────────

    def _do_toggle(self):
        now = time.time()
        if now - self._last_toggle < 0.15:
            return
        self._last_toggle = now

        try:
            if self._busy:
                self._stop()
            else:
                self._start()
        except Exception as e:
            import traceback
            traceback.print_exc()
            self._status(f'切换失败: {e}', err=True)
            self._busy = False
            try:
                self._rec.stop_recording()
            except Exception:
                pass
            if self._ui.root:
                self._ui.set_recording(False)

    def _start(self):
        if self._busy:
            return
        self._buffer = ''
        self._ui.show_without_focus()
        self._ui.update_text('（聆听中...）')
        self._ui.update_partial('')

        if self._rec.start_recording():
            self._busy = True
            self._ui.set_recording(True)
            print('[toggle] STARTED')
        else:
            self._status('录音启动失败', err=True)
            self._ui.set_recording(False)
            print('[toggle] START FAILED')

    def _stop(self):
        if not self._busy:
            return
        self._busy = False
        print('[toggle] stopping...')

        try:
            self._rec.stop_recording()
        except Exception:
            pass

        self._ui.set_recording(False)
        self._ui.hide()

    # ── Typing (background thread, never blocks main) ───────────

    def _do_type(self, text):
        if not text:
            return
        threading.Thread(target=self._do_type_bg, args=(text,), daemon=True).start()

    def _do_type_bg(self, text):
        try:
            _send_unicode_text(text)
            self._status(f'已输入 {len(text)} 字')
        except Exception as e:
            self._status(f'插入失败: {e}', err=True)

    def _clear_text(self):
        self._buffer = ''

    # ── Recognizer callbacks (called from audio thread) ─────────

    def _on_partial(self, text):
        """Interim result — show in UI for feedback only, don't type."""
        if not text:
            return
        try:
            self._partial_queue.put(text)
        except Exception:
            pass

    def _on_final(self, text):
        """Final utterance — TYPE IT IMMEDIATELY in background thread."""
        if not text:
            return
        # Accumulate for display
        self._buffer += text
        self._pred.update_history(text)

        # Show in UI
        try:
            if self._ui.root:
                self._ui.root.after(0, lambda t=self._buffer: self._ui.update_text(t))
        except Exception:
            pass

        # Type it NOW (background thread → non-blocking)
        self._do_type(text)

    def _on_error(self, msg):
        self._status(f'识别: {msg}', err=True)

    # ── Lifecycle ───────────────────────────────────────────────

    def run(self):
        self._ui.run()

    def _cleanup(self):
        self._poll_alt_grave = False
        for hid in self._hotkey_handles:
            try:
                user32.UnregisterHotKey(None, hid)
            except Exception:
                pass
        self._hotkey_handles.clear()
        try:
            self._rec.cleanup()
        except Exception:
            pass
        try:
            if self._tray:
                self._tray.stop()
        except Exception:
            pass
