"""Guarded inline realtek controls. No registry, ACL or other outputs changed."""
import ctypes
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import re
import stat
from profiles import Profile, profile_text, BANDS
from limiter_gate import plugin_line, limiter_ready

REALTEK = "{0.0.0.00000000}.{78275716-0a83-459b-a591-f184b4ddc30a}"
PREFIX = '''# Kayock Audio: neutral Realtek test; original for all other endpoints.
If: sizeof(regexSearch("78275716-0a83-459b-a591-f184b4ddc30a", tolower(deviceGuid))) > 0
'''
SUFFIX = '''Else:
    Include: KayockAudio-Realtek-original-20261207.txt
EndIf:
'''
NEUTRAL = "    Preamp: 0 dB\n"
WRAPPER = PREFIX + NEUTRAL + SUFFIX
PREAMP = re.compile(r"    Preamp: (-?(?:[0-9]+(?:\.[0-9]+)?)) dB\n")
EQ = re.compile(r"    GraphicEQ: ("+"; ".join(str(f)+r" (-?[0-9]+\.[0-9])" for f in BANDS)+r")\n")

def regular(path):
    st=path.lstat()
    if path.is_symlink() or (getattr(st,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("Refusing to follow a shortcut or junction in the live EQ path.")

def payload(gains, bypass):
    # The saved format stores tenths; compute headroom from those same values.
    gains=tuple(round(g,1) or 0.0 for g in gains)
    if bypass or not any(gains):
        return NEUTRAL
    settings=profile_text(REALTEK,Profile(gains=gains))
    lines=[s for s in settings.splitlines() if s.startswith(("Preamp: ","GraphicEQ: "))]
    return "".join("    "+s+"\n" for s in lines)

def _read_managed(main):
    main=Path(main)
    for p in (main.parent.parent,main.parent,main):
        regular(p)
    now=main.read_text(encoding="utf-8-sig")
    if not (now.startswith(PREFIX) and now.endswith(SUFFIX)):
        raise ValueError("Equalizer APO has a different configuration; no settings were written.")
    mid=now[len(PREFIX):-len(SUFFIX)]
    entries=mid.splitlines(keepends=True)
    boost=0.0
    if entries and entries[-1].lstrip().startswith("VSTPlugin:"):
        line=entries.pop()
        known={plugin_line(db/2): db/2 for db in range(1,13)}
        if line not in known:
            raise ValueError("Realtek profile contains an unverified limiter setting.")
        boost=known[line]
        mid="".join(entries)
    gains=(0.0,)*len(BANDS)
    if mid!=NEUTRAL:
        m=PREAMP.match(mid)
        eq=EQ.fullmatch(mid[m.end():] if m else mid)
        if not eq:
            raise ValueError("Realtek profile contains an unmanaged setting.")
        gains=tuple(map(float,eq.groups()[1:]))
        if mid!=payload(gains,False):
            raise ValueError("Realtek profile contains an unverified gain setting.")
    return main, Profile(gains=gains, boost=boost)

def locate(main):
    return _read_managed(main)[0]

def read_live(main):
    """Read the verified on-disk Realtek branch, not measured speaker output."""
    return _read_managed(main)[1]

def describe_live(profile):
    from profiles import PRESETS
    curve=next((name for name,gains in PRESETS.items() if profile.gains==gains), "Custom EQ")
    if curve=="Flat" and not profile.boost:
        return "Realtek saved: Normal (EQ flat, boost off)"
    return f"Realtek saved: {curve} · Boost {'+'+format(profile.boost,'g')+' dB' if profile.boost else 'off'}"

def replace(source,target):
    if os.name!="nt":
        os.replace(source,target)
        return
    w=ctypes.WinDLL("Kernel32",use_last_error=True).ReplaceFileW
    w.argtypes=[ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_uint,ctypes.c_void_p,ctypes.c_void_p]
    w.restype=ctypes.c_int
    if not w(str(target),str(source),None,0,None,None):
        raise ctypes.WinError(ctypes.get_last_error())

def apply_live(main, endpoint, profile):
    if endpoint.lower()!=REALTEK or profile.headphones:
        raise ValueError("Live EQ is enabled only for the Realtek speakers, not headphones.")
    gains,boost=profile.checked()
    if profile.bypass:
        boost=0.0
    if boost and (abs(boost*2-round(boost*2))>1e-9 or not limiter_ready()):
        raise ValueError("Boost needs the verified Realtek limiter and a 0.5 dB step.")
    dst=locate(main)
    snapshot=dst.read_bytes()
    baseline=dst.with_name("KayockAudio-Realtek-pre-dashboard-20261207.bak")
    regular(baseline)
    raw=baseline.read_bytes()
    if baseline.read_text(encoding="utf-8-sig")!=WRAPPER or raw.count(b"    Preamp: 0 dB")!=1:
        raise ValueError("Neutral backup is not verified; settings were not written.")
    chain=payload(gains,profile.bypass)
    if boost:
        chain+=plugin_line(boost)
    data=raw.replace(b"    Preamp: 0 dB", chain.rstrip("\n").encode("ascii"),1)
    pending=None
    try:
        with NamedTemporaryFile(mode="wb",prefix=".kayock-audio-",suffix=".tmp",dir=dst.parent,delete=False) as f:
            pending=Path(f.name)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        locate(dst)
        if dst.read_bytes()!=snapshot:
            raise ValueError("Equalizer APO changed during the edit. Try again after closing its editor.")
        replace(pending,dst)
        if dst.read_bytes()!=data:
            raise OSError("Profile could not be verified after writing.")
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)
    return {"bypass":profile.bypass,"bytes":len(data),"boost_db":boost}
