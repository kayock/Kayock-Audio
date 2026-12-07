"""Build the Kayock speaker icon and install one shortcut for the current Windows user."""
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
ICON = ROOT / "Kayock-Audio.ico"

def sample(x, y):
    # Rounded charcoal tile with a mint speaker and two sound arcs.
    cx, cy = min(12.4, max(3.6, x)), min(12.4, max(3.6, y))
    distance = math.hypot(x-cx, y-cy)
    if distance > 2.8:
        return (0, 0, 0, 0)
    if distance > 2.1:
        base = (42, 65, 69, 255)
    else:
        base = (17, 32, 37, 255)
    cone = 5.7 <= x <= 8.5 and abs(y-8) <= 1.6 + (x-5.7)*.77
    box = 3.0 <= x <= 5.8 and 6.4 <= y <= 9.6
    radius = math.hypot(x-8.5, y-8)
    angle = abs(math.atan2(y-8, x-8.5))
    waves = angle < .70 and (abs(radius-2.35)<.49 or abs(radius-4.30)<.50)
    return (113, 245, 201, 255) if cone or box or waves else base

def frame(size):
    pixels = bytearray()
    mask = bytearray()
    stride = 4 * ((size + 31)//32)
    for y in range(size-1, -1, -1):
        row = bytearray(stride)
        for x in range(size):
            samples = [sample((x+(i+.5)/4)*16/size, (y+(j+.5)/4)*16/size)
                       for i in range(4) for j in range(4)]
            opaque = [p for p in samples if p[3]]
            if opaque:
                r,g,b = [round(sum(p[k] for p in opaque)/len(opaque)) for k in range(3)]
                pixels.extend((b,g,r,round(255*len(opaque)/16)))
            else:
                pixels.extend((0,0,0,0))
                row[x//8] |= 0x80 >> (x % 8)
        mask.extend(row)
    head = struct.pack("<IiiHHIIiiII",40,size,size*2,1,32,0,len(pixels),0,0,0,0)
    return head + pixels + mask

def icon_bytes():
    sizes = (16,20,24,32,40,48,64)
    offset = 6+16*len(sizes)
    header = bytearray(struct.pack("<HHH",0,1,len(sizes)))
    images = []
    for size in sizes:
        blob = frame(size)
        header.extend(struct.pack("<BBBBHHII",size,size,0,0,1,32,len(blob),offset))
        images.append(blob)
        offset += len(blob)
    return bytes(header)+b"".join(images)

SHORTCUT = r"""
$ErrorActionPreference = 'Stop'
$programs = [Environment]::GetFolderPath([Environment+SpecialFolder]::Programs)
if (-not $programs -or -not (Test-Path -LiteralPath $programs -PathType Container)) {
    throw 'Current Windows user has no accessible Start menu Programs folder.'
}
$dest = Join-Path $programs 'Kayock Audio.lnk'
$target = $env:KAYOCK_PYTHONW
$arguments = '"' + (Join-Path $env:KAYOCK_APP 'main.py') + '"'
$icon = (Join-Path $env:KAYOCK_APP 'Kayock-Audio.ico') + ',0'
$shell = New-Object -ComObject WScript.Shell
if (Test-Path -LiteralPath $dest) {
    $existing = $shell.CreateShortcut($dest)
    if ($existing.TargetPath -ne $target -or $existing.Arguments -ne $arguments) {
        throw 'A different shortcut named Kayock Audio already exists. It was left alone.'
    }
} else {
    $pending = Join-Path $programs ('.kayock-' + [guid]::NewGuid().ToString('N') + '.lnk')
    try {
        $link = $shell.CreateShortcut($pending)
        $link.TargetPath = $target
        $link.Arguments = $arguments
        $link.WorkingDirectory = $env:KAYOCK_APP
        $link.IconLocation = $icon
        $link.Description = 'Kayock Audio: Windows equalizer, boost and Realtek tray controls'
        $link.Save()
        [IO.File]::Move($pending, $dest)
    } finally {
        if (Test-Path -LiteralPath $pending) { Remove-Item -LiteralPath $pending }
    }
}
$readback = $shell.CreateShortcut($dest)
if ($readback.TargetPath -ne $target -or $readback.Arguments -ne $arguments -or ($readback.IconLocation -replace ",\s*(?=0$)", ",") -ne $icon -or $readback.WorkingDirectory -ne $env:KAYOCK_APP) {
    throw 'Shortcut properties did not match. No existing shortcut was overwritten.'
}
[pscustomobject]@{
    shortcut = $dest
    target = $readback.TargetPath
    arguments = $readback.Arguments
    icon = $readback.IconLocation
    working_directory = $readback.WorkingDirectory
    user = [Environment]::UserName
} | ConvertTo-Json -Compress
"""

def install():
    if sys.platform != "win32":
        raise OSError("The Start menu shortcut requires Windows.")
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.is_file() or not (ROOT/"main.py").is_file():
        raise FileNotFoundError("Kayock Audio or the Python desktop launcher was not found.")
    data = icon_bytes()
    if ICON.exists():
        if ICON.read_bytes() != data:
            raise FileExistsError("A different Kayock-Audio.ico exists. It was left alone.")
    else:
        with ICON.open("xb") as file:
            file.write(data)
    env = {**os.environ, "KAYOCK_APP": str(ROOT), "KAYOCK_PYTHONW": str(pythonw)}
    result = subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",SHORTCUT],
                            env=env,capture_output=True,text=True,timeout=15,check=False)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "Windows did not create the shortcut.")
    verified = json.loads(result.stdout)
    verified["icon_sha256"] = hashlib.sha256(ICON.read_bytes()).hexdigest()
    return verified

if __name__ == "__main__":
    print(json.dumps(install(), ensure_ascii=True))
