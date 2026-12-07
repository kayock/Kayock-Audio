"""Native Windows notification icon; attaches only while the dashboard runs."""
import ctypes as c
from ctypes import wintypes as w
from uuid import uuid4
from pathlib import Path
from queue import SimpleQueue, Empty
from threading import Thread, Event
from time import monotonic

LRESULT = c.c_ssize_t
WNDPROC = getattr(c, "WINFUNCTYPE", c.CFUNCTYPE)(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
WM_NULL, WM_CONTEXTMENU = 0, 0x007B
WM_LBUTTONUP, WM_RBUTTONUP = 0x0202, 0x0205
CALLBACK = 0x8000 + 41
NIM_ADD, NIM_DELETE = 0, 2
COMMANDS = (
    ("open", "Open Kayock Audio"),
    (None, None),
    ("down", "Realtek volume −5%"),
    ("up", "Realtek volume +5%"),
    ("mute", "Mute / unmute Realtek"),
    ("reset", "Back to normal (EQ and boost)"),
    (None, None),
    ("exit", "Exit Kayock Audio"),
)

class WNDCLASS(c.Structure):
    _fields_ = [("style", w.UINT), ("proc", WNDPROC),
                ("class_extra", c.c_int), ("window_extra", c.c_int),
                ("instance", w.HINSTANCE), ("icon", w.HANDLE), ("cursor", w.HANDLE),
                ("background", w.HANDLE), ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]

class NOTIFYICONDATA(c.Structure):
    _fields_ = [("size", w.DWORD), ("window", w.HWND), ("id", w.UINT), ("flags", w.UINT),
                ("callback", w.UINT), ("icon", w.HANDLE), ("tip", w.WCHAR*128),
                ("state", w.DWORD), ("state_mask", w.DWORD), ("info", w.WCHAR*256),
                ("version", w.UINT), ("title", w.WCHAR*64), ("info_flags", w.DWORD),
                ("guid", c.c_ubyte*16), ("balloon_icon", w.HANDLE)]

def api(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = result, args
    return fn

def icon_for(u):
    file = Path(__file__).with_name("Kayock-Audio.ico")
    if file.is_file():
        metric = api(u, "GetSystemMetrics", c.c_int, c.c_int)
        load = api(u, "LoadImageW", w.HANDLE, w.HINSTANCE, w.LPCWSTR, w.UINT, c.c_int, c.c_int, w.UINT)
        icon = load(None, str(file), 1, metric(49), metric(50), 0x0010)  # icon, load from file
        if icon:
            return icon, True
    return api(u, "LoadIconW", w.HANDLE, w.HINSTANCE, c.c_void_p)(None, c.c_void_p(32516)), False

class _TrayWindow:
    def __init__(self, dispatch, tooltip, allow, presets):
        self.dispatch = dispatch
        self.popup_requested = False
        self.allow = allow
        self.presets = presets
        self.name = "KayockAudio.Tray." + uuid4().hex
        self.hwnd, self.registered, self.added = None, False, False
        u = c.WinDLL("user32", use_last_error=True)
        k = c.WinDLL("kernel32", use_last_error=True)
        shell = c.WinDLL("shell32", use_last_error=True)
        self.notify = api(shell, "Shell_NotifyIconW", w.BOOL, w.DWORD, c.POINTER(NOTIFYICONDATA))
        self.defproc = api(u, "DefWindowProcW", LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        self.reg = api(u, "RegisterClassW", w.WORD, c.POINTER(WNDCLASS))
        self.unreg = api(u, "UnregisterClassW", w.BOOL, w.LPCWSTR, w.HINSTANCE)
        self.create = api(u, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
                          c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, c.c_void_p)
        self.destroy = api(u, "DestroyWindow", w.BOOL, w.HWND)
        self.foreground = api(u, "SetForegroundWindow", w.BOOL, w.HWND)
        self.post = api(u, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        self.peek = api(u, "PeekMessageW", w.BOOL, c.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT)
        self.dispatch_message = api(u, "DispatchMessageW", LRESULT, c.POINTER(w.MSG))
        self.cursor = api(u, "GetCursorPos", w.BOOL, c.POINTER(w.POINT))
        self.menu = api(u, "CreatePopupMenu", w.HMENU)
        self.add_menu = api(u, "AppendMenuW", w.BOOL, w.HMENU, w.UINT, c.c_size_t, w.LPCWSTR)
        self.track = api(u, "TrackPopupMenu", w.BOOL, w.HMENU, w.UINT, c.c_int, c.c_int, c.c_int, w.HWND, c.c_void_p)
        self.drop_menu = api(u, "DestroyMenu", w.BOOL, w.HMENU)
        self.recreate = api(u, "RegisterWindowMessageW", w.UINT, w.LPCWSTR)("TaskbarCreated")
        self.instance = api(k, "GetModuleHandleW", w.HINSTANCE, w.LPCWSTR)(None)
        self.proc = WNDPROC(self.on_message)
        self.entries = dict(enumerate(COMMANDS, 1))
        self.data = NOTIFYICONDATA()
        self.data.size = c.sizeof(NOTIFYICONDATA)
        self.data.id, self.data.callback, self.data.flags = 1, CALLBACK, 1|2|4
        self.data.tip = tooltip
        self.own_icon = api(u, "DestroyIcon", w.BOOL, w.HANDLE)
        self.data.icon, self.custom_icon = icon_for(u)
        if not self.data.icon:
            raise OSError("Windows did not provide a tray icon.")
        wc = WNDCLASS()
        wc.instance, wc.proc, wc.name = self.instance, self.proc, self.name
        try:
            if not self.reg(c.byref(wc)):
                raise c.WinError(c.get_last_error())
            self.registered = True
            # A hidden top-level window can receive Explorer's TaskbarCreated broadcast.
            self.hwnd = self.create(0, self.name, "Kayock Audio tray host", 0, 0, 0, 0, 0,
                                    None, None, self.instance, None)
            if not self.hwnd:
                raise c.WinError(c.get_last_error())
            self.data.window = self.hwnd
            if not self.add_icon():
                raise OSError("Windows did not accept the notification icon.")
        except BaseException:
            self.close()
            raise

    def add_icon(self):
        self.added = bool(self.notify(NIM_ADD, c.byref(self.data)))
        return self.added

    def on_message(self, hwnd, message, wp, lp):
        if self.recreate and message == self.recreate and self.hwnd:
            self.add_icon()
            return 0
        if message == CALLBACK:
            if lp == WM_LBUTTONUP:
                self.dispatch("open")
            elif lp in (WM_RBUTTONUP, WM_CONTEXTMENU):
                self.popup_requested = True
            return 0
        return self.defproc(hwnd, message, wp, lp)

    def popup(self):
        if not self.hwnd:
            return
        pt = w.POINT()
        if not self.cursor(c.byref(pt)):
            return
        menu = self.menu()
        if not menu:
            return
        action = None
        chosen = self.entries.copy()
        try:
            for i, (command, label) in self.entries.items():
                if command == "exit":
                    names = self.presets()
                    if names:
                        submenu = self.menu()
                        if not submenu:
                            return
                        attached = False
                        try:
                            for item_id,name in enumerate(names,1001):
                                op = "preset:"+name
                                if not self.add_menu(submenu,0 if self.allow(op) else 0x1,item_id,name.replace("&","&&")):
                                    return
                                chosen[item_id] = (op,name)
                            if not self.add_menu(menu,0x0010,submenu,"Presets"):
                                return
                            attached = True  # Windows destroys an attached submenu with its parent.
                        finally:
                            if not attached:
                                self.drop_menu(submenu)
                        if not self.add_menu(menu,0x0800,0,None):
                            return
                flags = 0x800 if command is None else (0 if self.allow(command) else 0x1)
                if not self.add_menu(menu, flags, i, label):
                    return
            self.foreground(self.hwnd)
            result = self.track(menu, 0x100|0x80|0x02, pt.x, pt.y, 0, self.hwnd, None)
            self.post(self.hwnd, WM_NULL, 0, 0)
            action = chosen.get(result, (None, None))[0]
        finally:
            self.drop_menu(menu)
        if action and self.allow(action):
            self.dispatch(action)

    def close(self):
        if self.hwnd:
            if self.added:
                self.notify(NIM_DELETE, c.byref(self.data))
                self.added = False
            self.destroy(self.hwnd)
            self.hwnd = None
        if self.registered:
            self.unreg(self.name, self.instance)
            self.registered = False
        if self.custom_icon and self.data.icon:
            self.own_icon(self.data.icon)
            self.data.icon = None

class Tray:
    """Win32 notification events stay off the Tk thread; only actions cross the queue."""
    def __init__(self, dispatch, tooltip="Kayock Audio · Realtek controls", *, probe=False):
        self.dispatch = dispatch
        self.allowed = frozenset(("open", "exit"))
        self.menu_presets = ()
        self.probe_selection = 0
        self.events = SimpleQueue()
        self.stop = Event()
        self.ready = Event()
        self.native = None
        self.failure = None
        self.menu_probed = Event()
        self.worker = Thread(target=self.run, args=(tooltip, probe), name="Kayock tray", daemon=True)
        self.worker.start()
        if not self.ready.wait(2.5):
            self.close()
            raise OSError("Windows tray initialization did not respond.")
        if self.failure:
            raise OSError(f"Windows tray initialization failed: {self.failure}")

    @property
    def added(self):
        return bool(self.native and self.native.added)

    def allow(self, command):
        return command in self.allowed

    def set_allowed(self, commands):
        self.allowed = frozenset(commands)

    def set_presets(self, names):
        self.menu_presets = tuple(names)

    def run(self, tooltip, probe):
        native = None
        try:
            native = _TrayWindow(self.events.put, tooltip, self.allow, lambda: self.menu_presets)
            self.native = native
            if probe:
                # Build the actual Windows popup when a callback arrives, but never
                # put a test menu on the user's desktop or select an audio command.
                def test_track(*_):
                    self.menu_probed.set()
                    return self.probe_selection
                native.track = test_track
                native.foreground = lambda _handle: None
            self.ready.set()
            msg = w.MSG()
            check_icon_at = monotonic() + 2
            while not self.stop.is_set():
                while native.peek(c.byref(msg), None, 0, 0, 1):
                    native.dispatch_message(c.byref(msg))
                    if self.stop.is_set():
                        break
                if native.popup_requested and not self.stop.is_set():
                    native.popup_requested = False
                    native.popup()
                if monotonic() >= check_icon_at:
                    if not native.added or not native.notify(1, c.byref(native.data)):  # NIM_MODIFY
                        native.add_icon()
                    check_icon_at = monotonic() + 2
                self.stop.wait(.025)
        except Exception as error:
            self.failure = error
        finally:
            if native:
                native.close()
            self.native = None
            self.ready.set()

    def pump(self):
        """Call from Tk's thread, never from a Windows callback."""
        while True:
            try:
                action = self.events.get_nowait()
            except Empty:
                return
            if self.allow(action):
                self.dispatch(action)
            if action == "exit":
                return

    def close(self):
        self.stop.set()
        native = self.native
        if native and native.hwnd:
            native.post(native.hwnd, 0x001F, 0, 0)  # WM_CANCELMODE dismisses an open popup
        self.worker.join(timeout=1.0)
