"""Per-user named Realtek EQ presets. Saving a preset never touches audio."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from unicodedata import category

from profiles import Profile, BANDS

MAX_PRESETS = 16
LATE_NIGHT = Profile(gains=(-5,-4,-3,-2,0,1,1,0,-1,-1), boost=0)

def default_path():
    return Path(os.environ["LOCALAPPDATA"]) / "Kayock Audio" / "presets.json"

def clean_name(name):
    if not isinstance(name,str):
        raise ValueError("A preset needs a text name.")
    value=name.strip()
    if not 1<=len(value)<=26 or any(category(ch).startswith("C") for ch in value):
        raise ValueError("Use a preset name of 1–26 visible characters.")
    return value

def checked(profile):
    gains,boost=profile.checked()
    if profile.headphones or profile.bypass:
        raise ValueError("Only standard Realtek speaker settings can be saved as a preset.")
    if boost*2 != round(boost*2):
        raise ValueError("Boost must be in half-decibel steps.")
    return Profile(tuple(round(x,1) or 0.0 for x in gains),boost)

class PresetStore:
    def __init__(self,path=None):
        self.path=Path(path) if path is not None else default_path()
        self.sig=None
        self.cached=None

    def _read(self):
        try:
            with self.path.open("rb") as f:
                data=f.read(16385)
        except FileNotFoundError:
            return {}
        if len(data)>16384:
            raise ValueError("The preset file is too large; it was left untouched.")
        src=json.loads(data)
        if not isinstance(src,dict) or src.get("version")!=1 or not isinstance(src.get("items"),list) or len(src["items"])>MAX_PRESETS:
            raise ValueError("The preset file has an unknown format; it was left untouched.")
        items={}
        keys=set()
        for item in src["items"]:
            if not isinstance(item,dict) or not isinstance(item.get("gains"),list) or len(item["gains"])!=len(BANDS):
                raise ValueError("Invalid settings in preset file.")
            name=clean_name(item.get("name"))
            if name.casefold() in keys:
                raise ValueError("Duplicate names in preset file.")
            keys.add(name.casefold())
            items[name]=checked(Profile(tuple(item["gains"]),item.get("boost")))
        return items

    def read(self):
        try:
            st=self.path.stat()
            sig=(st.st_ino,st.st_mtime_ns,st.st_size)
        except FileNotFoundError:
            sig=None
        if self.cached is None or self.sig!=sig:
            self.cached=self._read()
            self.sig=sig
        return self.cached.copy()

    @contextmanager
    def _lock(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        if os.name!="nt":
            yield
            return
        import msvcrt
        with self.path.with_suffix(".lock").open("a+b") as f:
            f.seek(0)
            try:
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            except OSError as exc:
                raise OSError("Another Kayock Audio window is saving presets. Try again.") from exc
            try:
                yield
            finally:
                f.seek(0)
                msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)

    def _write(self,items):
        result={"version":1,"items":[{"name":name,"gains":list(p.gains),"boost":p.boost} for name,p in items.items()]}
        tmp=None
        try:
            with NamedTemporaryFile(mode="w",encoding="utf-8",newline="\n",
                                    prefix=".presets-",suffix=".tmp",dir=self.path.parent,delete=False) as f:
                tmp=Path(f.name)
                json.dump(result,f,ensure_ascii=False,allow_nan=False,indent=2)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp,self.path)
            self.cached=None
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)

    def save(self,name,profile,*,replace=False):
        name=clean_name(name)
        profile=checked(profile)
        with self._lock():
            items=self._read()
            existing=next((n for n in items if n.casefold()==name.casefold()),None)
            if existing is not None:
                if not replace:
                    raise FileExistsError(existing)
                name=existing
            elif len(items)>=MAX_PRESETS:
                raise ValueError(f"Save up to {MAX_PRESETS} presets. Delete one to make space.")
            items[name]=profile
            self._write(items)
        return name

    def delete(self,name):
        with self._lock():
            items=self._read()
            if name not in items:
                raise ValueError("That preset no longer exists.")
            del items[name]
            self._write(items)

    def seed(self,everyday):
        """Set up first run once; reruns never recreate a user-deleted preset."""
        with self._lock():
            if self.path.is_file():
                return self._read()
            items={"Everyday":checked(everyday),"Late Night":LATE_NIGHT}
            self._write(items)
            return items.copy()
