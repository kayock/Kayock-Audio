"""One-time Windows administrator install and silent host qualification."""
import array
import ctypes
import hashlib
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory
from uuid import uuid4
import wave
from live_eq import locate, regular, replace
from limiter_gate import DLL, DIR, LIMITER_SHA256, RECEIPT, plugin_line
from main import APO_CONFIG

def filehash(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def stage_replace(dst, content):
    pending=None
    try:
        with NamedTemporaryFile("wb",prefix="kayock-limiter-",suffix=".tmp",
                                dir=dst.parent,delete=False) as f:
            pending=Path(f.name)
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        replace(pending,dst)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)

def synthetic(path, amp):
    samples=array.array("h")
    for i in range(4800):
        v=round(amp*32767*math.sin(i*math.pi/2))
        samples.extend((v,v))
    with wave.open(str(path),"wb") as f:
        f.setparams((2,2,48000,0,"NONE","not compressed"))
        f.writeframes(samples.tobytes())

def benchmark(exe, tmp, guid, name, amp):
    inp=tmp/(name+".wav")
    out=tmp/(name+"-processed.wav")
    synthetic(inp,amp)
    result=subprocess.run([str(exe),"--nopause","--guid",guid,"-i",str(inp),"-o",str(out)],
                          stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                          text=True,errors="replace",timeout=15,check=False)
    m=re.search(r"Max output level:\s+([0-9.]+)",result.stdout)
    if result.returncode!=0 or not m or not out.is_file():
        raise RuntimeError("Equalizer APO standalone render did not complete:\n"+result.stdout)
    return float(m[1])

def inspect_acl(path):
    # Program Files must not give interactive users a write route to an audio-service DLL.
    cmd=[str(Path(os.environ["SystemRoot"])/"System32"/"WindowsPowerShell"/"v1.0"/"powershell.exe"),
         "-NoProfile","-NonInteractive","-Command",r'''
$ErrorActionPreference='Stop'
$p=$env:KAYOCK_AUDIO_ACL_PATH
$kind=[System.Security.Principal.SecurityIdentifier]
$haz=[int64]([System.Security.AccessControl.FileSystemRights]::WriteData -bor [System.Security.AccessControl.FileSystemRights]::AppendData -bor [System.Security.AccessControl.FileSystemRights]::Delete -bor [System.Security.AccessControl.FileSystemRights]::DeleteSubdirectoriesAndFiles -bor [System.Security.AccessControl.FileSystemRights]::ChangePermissions -bor [System.Security.AccessControl.FileSystemRights]::TakeOwnership)
$acl=Get-Acl -LiteralPath $p -ErrorAction Stop
$owner=$acl.GetOwner($kind).Value
if($owner -notmatch '^S-1-5-(18|32-544|80-\d+(?:-\d+)+)$'){exit 2}
foreach($ace in $acl.GetAccessRules($true,$true,$kind)){
 $sid=$ace.IdentityReference.Value
 if($ace.PropagationFlags -band [System.Security.AccessControl.PropagationFlags]::InheritOnly) {continue}
 if($ace.AccessControlType -eq 'Allow' -and $sid -notmatch '^S-1-5-(18|32-544|80-\d+(?:-\d+)+)$' -and (([int64]$ace.FileSystemRights -band $haz) -ne 0)){exit 3}
}
exit 0
''']
    env=dict(os.environ,KAYOCK_AUDIO_ACL_PATH=str(path))
    if subprocess.run(cmd,env=env,timeout=10).returncode:
        raise PermissionError(f"Cannot verify administrator-only writes to {path.name}. No limiter will be activated.")

def main():
    if os.name!="nt" or not ctypes.windll.shell32.IsUserAnAdmin():
        raise PermissionError("Right-click Install-Kayock-Boost.cmd and choose Run as administrator.")
    source=Path(__file__).resolve().parent/"limiter"/"build"/"KayockLimiter.dll"
    if filehash(source)!=LIMITER_SHA256:
        raise ValueError("Limiter does not match the standalone-tested Windows build.")
    regular(DIR.parent)
    config=locate(APO_CONFIG)
    original=config.read_bytes()
    exe=config.parent.parent/"Benchmark.exe"
    regular(exe)
    DIR.mkdir(exist_ok=True)
    regular(DIR)
    inspect_acl(DIR)
    if not DLL.exists():
        with source.open("rb") as origin, DLL.open("xb") as dest:
            shutil.copyfileobj(origin,dest)
    regular(DLL)
    inspect_acl(DLL)
    if filehash(DLL)!=LIMITER_SHA256:
        raise ValueError("An unexpected DLL occupies the destination. It was not overwritten.")
    if RECEIPT.exists():
        regular(RECEIPT)
        inspect_acl(RECEIPT)
        if RECEIPT.read_text(encoding="ascii").strip()==LIMITER_SHA256:
            print("This limiter is already installed and qualified.")
            return
        raise ValueError("Unexpected previous qualification receipt.")
    # This invented endpoint GUID cannot match an installed physical endpoint.
    gid=str(uuid4())
    text=original.decode("utf-8-sig")
    candidate=(f'If: tolower(deviceGuid) == "{gid}"\n'+plugin_line(6)+
               "Else:\n"+text.rstrip("\r\n")+"\nEndIf:\n").encode("utf-8")
    with TemporaryDirectory(prefix="KayockLimiter-") as td:
        tmp=Path(td)
        rollback=config.with_name("KayockAudio-PreLimiter-"+uuid4().hex+".bak")
        with rollback.open("xb") as out:
            out.write(original)
        if rollback.read_bytes()!=original or config.read_bytes()!=original:
            raise RuntimeError("Configuration changed; nothing was replaced.")
        stage_replace(config,candidate)
        try:
            quiet=benchmark(exe,tmp,gid,"quiet",.1)
            hot=benchmark(exe,tmp,gid,"hot",.99)
            print(f"Equalizer APO offline output: quiet={quiet:.6f} hot={hot:.6f}")
            if not (.198 <= quiet <= .201 and .793 <= hot <= .796):
                raise RuntimeError("Wrong gain or ceiling; boost remains disabled.")
        finally:
            if config.read_bytes()!=candidate:
                raise RuntimeError(f"Config changed during qualification. Original preserved in {rollback.name}.")
            stage_replace(config,original)
            if config.read_bytes()!=original:
                raise RuntimeError(f"Rollback needs attention. Original: {rollback.name}")
    with RECEIPT.open("x",encoding="ascii") as f:
        f.write(LIMITER_SHA256+"\n")
    print("Qualified. Your speaker settings and EQ profile were restored. Relaunch Kayock Audio and start at +1 dB.")

if __name__=="__main__":
    try:
        main()
    except Exception as e:
        print(f"Boost not enabled: {e}")
        raise SystemExit(1)
