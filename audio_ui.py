"""Black dashboard styling and a transient Windows playback peak display."""
from collections import deque
from contextlib import ExitStack
import math
import time
import tkinter as tk
from tkinter import ttk

BG = "#101114"
PANEL = "#17191e"
FIELD = "#1d2027"
EDGE = "#3e444f"
TEXT = "#f0f2f5"
SOFT = "#b3bdca"
ACCENT = "#65eac4"
WARM = "#ffc26b"
NEAR_LIMIT = "#ff827c"

def dark_theme(root):
    root.configure(background=BG)
    root.option_add("*TCombobox*Listbox.background", FIELD)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", "#245e52")
    root.option_add("*TCombobox*Listbox.selectForeground", TEXT)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=BG, foreground=TEXT, font=("Segoe UI", 10),
                    bordercolor=EDGE, lightcolor=EDGE, darkcolor=EDGE, focuscolor=ACCENT)
    style.configure("TFrame", background=PANEL)
    style.configure("Page.TFrame", background=BG)
    style.configure("TLabel", background=PANEL)
    style.configure("Page.TLabel", background=BG, foreground=SOFT)
    style.configure("Title.TLabel", background=BG, foreground=TEXT)
    style.configure("Accent.TLabel", foreground=ACCENT)
    style.configure("Dim.TLabel", foreground=SOFT)
    style.configure("TLabelframe", background=PANEL, bordercolor=EDGE)
    style.configure("TLabelframe.Label", background=BG, foreground=TEXT)
    style.configure("TCheckbutton", background=PANEL, indicatorcolor=FIELD)
    style.map("TCheckbutton", background=[("active", PANEL)],
              indicatorcolor=[("selected", "#367f6c"), ("!selected", FIELD)])
    for name in ("TSpinbox", "TCombobox"):
        style.configure(name, background=FIELD, fieldbackground=FIELD, arrowcolor=TEXT,
                        insertcolor=TEXT, selectbackground="#245e52", selectforeground=TEXT)
        style.map(name, fieldbackground=[("readonly", FIELD), ("!disabled", FIELD)],
                  foreground=[("disabled", SOFT), ("readonly", TEXT)], background=[("active", "#303541")])
    style.configure("TButton", background=FIELD, foreground=TEXT, padding=(8, 3))
    style.map("TButton", background=[("pressed", "#3a414d"), ("active", "#2b333d")],
              foreground=[("disabled", "#8490a1")])
    style.configure("Apply.TButton", background="#225d50", foreground=TEXT)
    style.map("Apply.TButton", background=[("disabled", FIELD), ("pressed", "#327762"), ("active", "#2d6d5d")])
    return style

def dark_title(root):
    """Ask DWM for a dark title bar without changing system theme."""
    try:
        import ctypes as c
        from ctypes import wintypes as w
        get_parent = c.WinDLL("user32").GetParent
        get_parent.argtypes, get_parent.restype = [w.HWND], w.HWND
        set_attr = c.WinDLL("dwmapi").DwmSetWindowAttribute
        set_attr.argtypes = [w.HWND, w.DWORD, c.c_void_p, w.DWORD]
        set_attr.restype = c.c_long
        handle = root.winfo_id()
        handle = get_parent(handle) or handle
        value = w.BOOL(True)
        set_attr(handle, 20, c.byref(value), c.sizeof(value))
    except (OSError, AttributeError, tk.TclError):
        pass

def slider(parent, variable, *, vertical):
    start, stop = (9, -9) if vertical else (0, 6)
    control = tk.Scale(parent, variable=variable, from_=start, to=stop, resolution=.1 if vertical else .5,
                       orient="vertical" if vertical else "horizontal",
                       length=85 if vertical else 180, width=12, sliderlength=22, showvalue=False,
                       borderwidth=0, sliderrelief="flat", highlightthickness=2,
                       highlightbackground=PANEL, highlightcolor=ACCENT,
                       background="#367f6c", activebackground=ACCENT, troughcolor="#333a47",
                       foreground=TEXT, takefocus=True)
    readout = tk.StringVar(parent)
    def show(*_):
        try:
            db = variable.get()
            readout.set(f"{db:+.1f} dB" if db else "0.0 dB")
        except tk.TclError:
            readout.set("—")
    variable.trace_add("write", show)
    show()
    return control, readout

def peak_fraction(value):
    """A −60 to 0 dBFS drawing scale. Silence has no lit segment."""
    if not math.isfinite(value) or value <= 0:
        return 0.0
    return max(0.0, min(1.0, 1.0 + math.log10(value)/3.0))

class PeakDisplay:
    def __init__(self, parent, read_factory):
        self.read_factory = read_factory
        self.session = ExitStack()
        self.read = None
        self.key = None
        self.retry_at = 0
        self.history = deque(maxlen=48)
        self.shown = 0.0
        self.note = tk.StringVar(parent, value="Select a playback device")
        self.frame = ttk.LabelFrame(parent, text="Playback activity", padding=(9, 5))
        ttk.Label(self.frame, text="Selected output · pre-volume peaks", style="Dim.TLabel").pack(side="top", anchor="w")
        line = ttk.Frame(self.frame)
        line.pack(fill="x", pady=(3, 0))
        self.canvas = tk.Canvas(line, height=35, width=420, background="#0b0d11", highlightthickness=0,
                                takefocus=False)
        self.canvas.pack(side="left", expand=True, fill="x")
        ttk.Label(line, textvariable=self.note, anchor="e", width=19).pack(side="right", padx=(8, 0))
        self.canvas.bind("<Configure>", lambda _event: self.draw())

    def close(self):
        self.read = None
        self.session.close()

    def sample(self, endpoint):
        if endpoint != self.key:
            self.close()
            self.key = endpoint
            self.retry_at = 0
            self.history.clear()
            self.shown = 0.0
        if not endpoint:
            self.note.set("No playback selected")
            self.draw()
            return None
        try:
            if self.read is None:
                if time.monotonic() < self.retry_at:
                    return None
                self.read = self.session.enter_context(self.read_factory(endpoint))
            value = self.read()
        except (OSError, ValueError):
            self.close()
            self.retry_at = time.monotonic() + 2.0
            self.history.clear()
            self.shown = 0.0
            self.note.set("Peak meter unavailable")
            self.draw()
            return None
        self.show_peak(value)
        return value

    def show_peak(self, value):
        fraction = peak_fraction(value)
        self.shown = max(fraction, self.shown - .095)
        self.history.append(fraction)
        self.note.set(f"{20*math.log10(value):.0f} dBFS peak" if fraction else "Quiet")
        self.draw()

    def draw(self):
        canvas = self.canvas
        canvas.delete("meter")
        width = max(10, canvas.winfo_width())
        height = max(12, canvas.winfo_height())
        upper = max(8, height - 11)
        pitch = width/48
        if pitch >= 3:
            for i, value in enumerate(self.history, 48 - len(self.history)):
                if value:
                    x = i*pitch
                    canvas.create_rectangle(x+1, upper*(1-value), x+pitch-1, upper,
                                            fill="#367f6c", width=0, tags="meter")
        bottom = height - 6
        for i in range(32):
            x = i*width/32
            color = "#303641"
            if self.shown > i/32:
                color = NEAR_LIMIT if i >= 30 else WARM if i >= 27 else ACCENT
            canvas.create_rectangle(x, bottom-2, max(x, x+width/32-2), bottom+3,
                                    fill=color, width=0, tags="meter")
