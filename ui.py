"""Floating voice-input window — minimal, no predictions, just status + text."""

import tkinter as tk
import ctypes

# Win32 constants for showing window without activating
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
HWND_TOPMOST = -1


def _show_without_activating(hwnd):
    """Use Win32 SetWindowPos to show window without stealing focus."""
    try:
        user32 = ctypes.windll.user32
        rect = ctypes.wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        w = rect.right - rect.left
        h = rect.bottom - rect.top
        user32.SetWindowPos(
            hwnd, HWND_TOPMOST,
            rect.left, rect.top, w, h,
            SWP_NOACTIVATE | SWP_SHOWWINDOW)
        return True
    except Exception:
        return False


class VoiceInputUI:
    """Floating window: status dot, recognized text, partial text, record button."""

    BG = '#2D2D30'
    SURFACE = '#38383D'
    TEXT = '#FFFFFF'
    TEXT_SEC = '#9D9DA3'
    ACCENT = '#007ACC'
    ACCENT_LIGHT = '#1A8CDB'
    RED = '#E74856'
    RED_LIGHT = '#F25A6A'

    WIDTH = 420
    HEIGHT = 130
    PAD = 12

    def __init__(self, on_toggle_record=None, on_clear=None, on_exit=None):
        self._on_toggle_record = on_toggle_record
        self._on_clear = on_clear
        self._on_exit = on_exit

        self._root = None
        self._visible = False
        self._recording = False
        self._drag_data = None
        self._x, self._y = None, None

    # ── Window ────────────────────────────────────────────────

    def create_window(self):
        r = self._root = tk.Tk()
        r.title('语音输入')
        r.configure(bg=self.BG)
        r.overrideredirect(True)
        r.attributes('-topmost', True)
        r.attributes('-alpha', 0.96)

        self._build_ui()
        self._bottom_center()

        r.bind('<Button-1>', self._drag_start)
        r.bind('<B1-Motion>', self._drag_move)
        r.bind('<Escape>', self._on_escape)
        r.protocol('WM_DELETE_WINDOW', self.hide)

        self._visible = False
        r.withdraw()

    def _close_app(self):
        if self._on_exit:
            self._on_exit()
        else:
            self.hide()

    def _build_ui(self):
        r = self._root
        body = tk.Frame(r, bg=self.BG)
        body.pack(fill=tk.BOTH, expand=True)

        # ── Title bar ──
        title_bar = tk.Frame(body, bg=self.SURFACE, height=30)
        title_bar.pack(fill=tk.X)
        title_bar.pack_propagate(False)

        self._dot_cv = tk.Canvas(title_bar, width=8, height=8, bg=self.SURFACE,
                                 highlightthickness=0, bd=0)
        self._dot_cv.place(x=12, y=11)
        self._dot = self._dot_cv.create_oval(0, 0, 8, 8, fill=self.TEXT_SEC,
                                             outline='')

        tk.Label(title_bar, text='语音输入法',
                 bg=self.SURFACE, fg=self.TEXT_SEC,
                 font=('Microsoft YaHei UI', 10)).place(x=28, y=5)

        self._close_btn = tk.Button(title_bar, text='✕',
                                    bg=self.SURFACE, fg=self.TEXT_SEC,
                                    font=('Segoe UI', 10),
                                    bd=0, padx=10, pady=0,
                                    activebackground=self.RED,
                                    activeforeground='#FFF',
                                    cursor='hand2',
                                    command=self._close_app)
        self._close_btn.place(relx=1.0, x=-2, y=0, width=30, height=30,
                              anchor='ne')

        # ── Content ──
        content = tk.Frame(body, bg=self.BG, padx=self.PAD, pady=6)
        content.pack(fill=tk.BOTH, expand=True)

        # Recognized (final) text
        self._main_var = tk.StringVar()
        self._main_lbl = tk.Label(content, textvariable=self._main_var,
                                  bg=self.BG, fg=self.TEXT,
                                  font=('Microsoft YaHei UI', 14),
                                  wraplength=self.WIDTH - self.PAD * 2,
                                  justify=tk.LEFT, anchor='w')
        self._main_lbl.pack(fill=tk.X, pady=(0, 1))

        # Partial (interim) text — shows what you're saying right now
        self._partial_var = tk.StringVar()
        self._partial_lbl = tk.Label(content, textvariable=self._partial_var,
                                     bg=self.BG, fg=self.TEXT_SEC,
                                     font=('Microsoft YaHei UI', 10),
                                     wraplength=self.WIDTH - self.PAD * 2,
                                     justify=tk.LEFT, anchor='w')
        self._partial_lbl.pack(fill=tk.X)

        # ── Bottom bar ──
        bar = tk.Frame(body, bg=self.SURFACE, height=26)
        bar.pack(fill=tk.X, side=tk.BOTTOM)
        bar.pack_propagate(False)

        self._status_var = tk.StringVar(value='就绪 · Alt+` 录音')
        tk.Label(bar, textvariable=self._status_var,
                 bg=self.SURFACE, fg=self.TEXT_SEC,
                 font=('Microsoft YaHei UI', 8)).pack(side=tk.LEFT, padx=8)

        # Record button
        self._record_btn = tk.Button(bar,
                                     text='🎤 录音', command=self._toggle_record,
                                     bg=self.ACCENT, fg='#FFF',
                                     font=('Microsoft YaHei UI', 8, 'bold'),
                                     bd=0, padx=10, pady=1,
                                     activebackground=self.ACCENT_LIGHT,
                                     activeforeground='#FFF', cursor='hand2')
        self._record_btn.pack(side=tk.RIGHT, padx=(2, 8), pady=1)

        self._main_var.set('按 Alt+` 开始语音输入')

    # ── Position ──────────────────────────────────────────────

    def _bottom_center(self):
        if not self._root:
            return
        self._root.update_idletasks()
        sw = self._root.winfo_screenwidth()
        sh = self._root.winfo_screenheight()
        x = (sw - self.WIDTH) // 2
        y = sh - self.HEIGHT - 60
        if self._x is not None:
            x, y = self._x, self._y
        self._root.geometry(f'{self.WIDTH}x{self.HEIGHT}+{x}+{y}')

    # ── Show / Hide ───────────────────────────────────────────

    def show(self):
        if not self._root:
            self.create_window()
        self._root.deiconify()
        self._root.lift()
        self._root.focus_force()
        self._visible = True

    def show_without_focus(self):
        if not self._root:
            self.create_window()
        self._root.deiconify()
        self._root.lift()
        self._root.after(0, lambda: self._root.attributes('-topmost', True))
        try:
            hwnd = int(self._root.frame(), 16)
            _show_without_activating(hwnd)
        except Exception:
            pass
        self._visible = True

    def hide(self):
        if self._root:
            self._root.withdraw()
            self._root.after(10, lambda: (
                self._root.attributes('-topmost', False)
                if self._root else None))
            self._visible = False

    def toggle_visible(self):
        self.hide() if self._visible else self.show()

    def close(self):
        if self._root:
            try:
                self._root.destroy()
            except Exception:
                pass
            self._root = None
            self._visible = False

    # ── Drag ──────────────────────────────────────────────────

    def _drag_start(self, e):
        self._drag_data = (e.x_root - self._root.winfo_x(),
                           e.y_root - self._root.winfo_y())

    def _drag_move(self, e):
        if self._drag_data:
            self._root.geometry(
                f'+{e.x_root - self._drag_data[0]}'
                f'+{e.y_root - self._drag_data[1]}')

    # ── UI Updates ────────────────────────────────────────────

    def update_text(self, text):
        if self._root:
            self._main_var.set(text if text else '（聆听中...）')

    def update_partial(self, text):
        if self._root:
            self._partial_var.set(f'⏵ {text}' if text else '')

    def set_recording(self, on):
        self._recording = on
        if not self._root:
            return
        color = self.RED if on else self.TEXT_SEC
        self._dot_cv.itemconfig(self._dot, fill=color)

        if on:
            self._record_btn.config(text='⏹ 停止', bg=self.RED,
                                    activebackground=self.RED_LIGHT)
            self._status_var.set('🎤 录音中... 请说话')
        else:
            self._record_btn.config(text='🎤 录音', bg=self.ACCENT,
                                    activebackground=self.ACCENT_LIGHT)
            self._status_var.set('就绪 · Alt+` 录音')

    def set_status(self, msg, is_error=False):
        if self._root:
            self._status_var.set(msg)

    # ── Callbacks ─────────────────────────────────────────────

    def _on_escape(self, e=None):
        if self._recording and self._on_toggle_record:
            self._on_toggle_record()
        else:
            self.hide()

    def _toggle_record(self):
        if self._on_toggle_record:
            self._on_toggle_record()

    # ── Main Loop ─────────────────────────────────────────────

    def run(self):
        if not self._root:
            self.create_window()
        self._root.mainloop()

    @property
    def is_visible(self):
        return self._visible

    @property
    def root(self):
        return self._root
