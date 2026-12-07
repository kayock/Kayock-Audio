"""Windows Core Audio endpoint access; never captures or routes audio."""
import ctypes as c
from ctypes import wintypes as w
from uuid import UUID
from contextlib import contextmanager
import sys
import math
import re

class GUID(c.Structure):
    _fields_ = [("raw", c.c_ubyte * 16)]
    @classmethod
    def parse(cls, value):
        return cls.from_buffer_copy(UUID(value).bytes_le)

class PROPERTYKEY(c.Structure):
    _fields_ = [("fmtid", GUID), ("pid", w.DWORD)]

class VALUE(c.Union):
    _fields_ = [("string", c.c_void_p), ("alignment", c.c_longlong),
                ("wide", c.c_void_p * 2)]

class PROPVARIANT(c.Structure):
    _fields_ = [("vt", w.WORD), ("r1", w.WORD), ("r2", w.WORD), ("r3", w.WORD), ("value", VALUE)]

P = c.c_void_p
H = c.c_long
U = c.c_uint
F = c.c_float
B = w.BOOL
REF = c.byref
CLSID = GUID.parse("BCDE0395-E52F-467C-8E3D-C4579291692E")
ENUM = GUID.parse("A95664D2-9614-4F35-A746-DE8DB63617E6")
ENDPOINT = GUID.parse("5CDF2C82-841E-4546-9722-0CF74078229A")
METER = GUID.parse("C02216F6-8C67-4B5B-9D00-D008E73E0064")
FRIENDLY = PROPERTYKEY(GUID.parse("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 14)

def check(hr):
    if hr < 0:
        raise OSError(f"Core Audio HRESULT 0x{hr & 0xffffffff:08X}")

def call(p, slot, ret, types, *args):
    table = c.cast(p, c.POINTER(c.POINTER(P)))[0]
    return c.WINFUNCTYPE(ret, P, *types)(table[slot])(p, *args)

def invoke(p, slot, types, *args):
    check(call(p, slot, H, types, *args))

def out(p, slot, *pairs):
    result = P()
    invoke(p, slot, [*(a for a,b in pairs), c.POINTER(P)], *(b for a,b in pairs), REF(result))
    if not result:
        raise OSError("Core Audio returned an empty interface")
    return result

@contextmanager
def scoped(p):
    try:
        yield p
    finally:
        if p:
            call(p, 2, w.ULONG, [])

@contextmanager
def enumerator():
    if sys.platform != "win32":
        raise OSError("Windows Core Audio requires Windows")
    ole = c.WinDLL("ole32")
    ole.CoInitializeEx.argtypes = [P, w.DWORD]
    ole.CoInitializeEx.restype = H
    ole.CoCreateInstance.argtypes = [c.POINTER(GUID), P, w.DWORD, c.POINTER(GUID), c.POINTER(P)]
    ole.CoCreateInstance.restype = H
    ole.CoTaskMemFree.argtypes = [P]
    ole.CoTaskMemFree.restype = None
    ole.PropVariantClear.argtypes = [c.POINTER(PROPVARIANT)]
    ole.PropVariantClear.restype = H
    hr = ole.CoInitializeEx(None, 2)
    # A caller already initialized with a different apartment may reuse it.
    if hr != -2147417850:
        check(hr)
    try:
        p = P()
        check(ole.CoCreateInstance(REF(CLSID), None, 1, REF(ENUM), REF(p)))
        with scoped(p):
            yield ole, p
    finally:
        if hr >= 0:
            ole.CoUninitialize()

def device_id(ole, p):
    s = P()
    invoke(p, 5, [c.POINTER(P)], REF(s))
    try:
        return c.wstring_at(s) if s else ""
    finally:
        ole.CoTaskMemFree(s)

def name(ole, p, fallback):
    try:
        with scoped(out(p, 4, (w.DWORD, 0))) as store:
            prop = PROPVARIANT()
            try:
                invoke(store, 5, [c.POINTER(PROPERTYKEY), c.POINTER(PROPVARIANT)], REF(FRIENDLY), REF(prop))
                if prop.vt == 31 and prop.value.string:
                    return c.wstring_at(prop.value.string)
            finally:
                ole.PropVariantClear(REF(prop))
    except OSError:
        pass
    return fallback

@contextmanager
def controller(p):
    obj = P()
    invoke(p, 3, [c.POINTER(GUID), w.DWORD, P, c.POINTER(P)], REF(ENDPOINT), 23, None, REF(obj))
    with scoped(obj):
        yield obj

def values(ctrl):
    v, muted = F(), B()
    invoke(ctrl, 9, [c.POINTER(F)], REF(v))
    invoke(ctrl, 15, [c.POINTER(B)], REF(muted))
    return {"volume": round(v.value * 100), "muted": bool(muted.value)}

def endpoints():
    result = []
    with enumerator() as (ole, en):
        for flow, kind in [(0, "output"), (1, "input")]:
            try:
                with scoped(out(en, 4, (c.c_int, flow), (c.c_int, 1))) as p:
                    default = device_id(ole, p)
            except OSError:
                default = ""
            with scoped(out(en, 3, (c.c_int, flow), (w.DWORD, 1))) as items:
                n = U()
                invoke(items, 3, [c.POINTER(U)], REF(n))
                for i in range(n.value):
                    with scoped(out(items, 4, (U, i))) as p:
                        key = device_id(ole, p)
                        info = {"id": key, "name": name(ole, p, key), "kind": kind, "default": key == default}
                        try:
                            with controller(p) as ctrl:
                                info.update(values(ctrl))
                        except OSError as e:
                            info.update(error=str(e))
                        result.append(info)
    return result

def apply(endpoint, volume=None, muted=None):
    if not endpoint or len(endpoint) > 2048:
        raise ValueError("Invalid endpoint ID")
    if volume is not None and (type(volume) is not int or not 0 <= volume <= 100):
        raise ValueError("Volume must be a whole number from 0 to 100")
    if muted is not None and type(muted) is not bool:
        raise ValueError("Mute must be true or false")
    with enumerator() as (_, en):
        with scoped(out(en, 5, (w.LPCWSTR, endpoint))) as p:
            with controller(p) as ctrl:
                if volume is not None:
                    invoke(ctrl, 7, [F, P], volume / 100, None)
                if muted is not None:
                    invoke(ctrl, 14, [B, P], muted, None)
                return values(ctrl)

def require_output(endpoint):
    if not isinstance(endpoint, str) or not re.fullmatch(r"\{0\.0\.0\.00000000\}\.\{[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\}", endpoint, re.I):
        raise ValueError("Choose a Windows playback endpoint, not a microphone.")

@contextmanager
def output_meter(endpoint):
    """Yield a read-only playback peak reader. Never open input or sample buffers."""
    require_output(endpoint)
    with enumerator() as (_, en):
        with scoped(out(en, 5, (w.LPCWSTR, endpoint))) as p:
            with scoped(out(p, 3, (c.POINTER(GUID), REF(METER)), (w.DWORD, 23), (P, None))) as obj:
                def read_peak():
                    level = F()
                    invoke(obj, 3, [c.POINTER(F)], REF(level))
                    if not math.isfinite(level.value) or not 0 <= level.value <= 1:
                        raise OSError("Windows returned an invalid playback peak.")
                    return level.value
                yield read_peak

def adjust_output(endpoint, action):
    """Use the current level/mute when invoked, not a stale GUI selection."""
    require_output(endpoint)
    if action not in ("down", "up", "mute"):
        raise ValueError("Unknown playback control.")
    with enumerator() as (_, en):
        with scoped(out(en, 5, (w.LPCWSTR, endpoint))) as p, controller(p) as ctrl:
            current = values(ctrl)
            if action == "mute":
                invoke(ctrl, 14, [B, P], not current["muted"], None)
            else:
                new = max(0, min(100, current["volume"] + (5 if action == "up" else -5)))
                if new != current["volume"]:
                    invoke(ctrl, 7, [F, P], new / 100, None)
            return values(ctrl)
