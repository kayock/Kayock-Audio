"""Only the audited Kayock limiter can request gain inside Equalizer APO."""
from pathlib import Path
import hashlib
import os
import re
import stat

LIMITER_SHA256 = "c94903bd664d98ff8d54bb1099be082895f7a6534b08c82368b26d1af039c6f8"
DIR = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Kayock Audio"
DLL = DIR / "KayockLimiter.dll"
RECEIPT = DIR / "limiter-qualified.sha256"

def limiter_ready():
    try:
        if not re.fullmatch(r"[a-f0-9]{64}",LIMITER_SHA256):
            return False
        for p in (DIR,DLL,RECEIPT):
            mode=p.lstat()
            if p.is_symlink() or (getattr(mode,"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT):
                return False
        return RECEIPT.read_text(encoding="ascii").strip()==LIMITER_SHA256 and hashlib.sha256(DLL.read_bytes()).hexdigest()==LIMITER_SHA256
    except OSError:
        return False

def plugin_line(boost):
    # If the plugin is not loaded there is no upstream positive gain.
    return f'    VSTPlugin: Library "{DLL}" Gain {boost/6:.9f}\n'
