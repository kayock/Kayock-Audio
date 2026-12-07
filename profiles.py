"""Profile validation and Equalizer APO profile export. No system writes here."""
from dataclasses import dataclass
import math
import re
from pathlib import Path

BANDS = (31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
PRESETS = {
    "Flat": (0,) * 10,
    "Dialogue": (-4, -3, -2, -1, 0, 1, 3, 3, 1, 0),
    "Warm": (1, 2, 2, 1, 0, 0, -1, -1, 0, 0)
}
ENDPOINT = re.compile(
    r"\{0\.0\.0\.00000000\}\.\{([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\}",
    re.I
)
def guid(endpoint):
    match = ENDPOINT.fullmatch(endpoint)
    if not match:
        raise ValueError("Choose a Windows playback endpoint, not a microphone.")
    return match[1].lower()

def number(value, low, high):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"Expected a finite number between {low} and {high}.")
    return float(value)

@dataclass(frozen=True)
class Profile:
    gains: tuple = PRESETS["Flat"]
    boost: float = 0
    headphones: bool = False
    bypass: bool = False
    def checked(self):
        if len(self.gains) != len(BANDS):
            raise ValueError("Exactly ten gains are required.")
        if type(self.headphones) is not bool or type(self.bypass) is not bool:
            raise ValueError("Invalid profile mode.")
        gains = tuple(number(v, -9, 9) for v in self.gains)
        boost = number(self.boost, 0, 0 if self.headphones else 6)
        return gains, boost

def profile_text(endpoint, profile, *, limiter_ready=False):
    """A scoped include. Unity bypass means this file adds no processing."""
    target = guid(endpoint)
    gains, boost = profile.checked()
    if profile.bypass:
        return "# Kayock Audio: bypass; no processing from this file.\n"
    if boost and not limiter_ready:
        raise ValueError("Positive boost is locked until a limiter is configured and checked.")
    if boost:
        # Do not emit positive gain that could be activated without the limiter.
        raise ValueError("Protected boost is not enabled in this build.")
    lines = [
        "# Kayock Audio: device-scoped profile; verify host headroom before installing.",
        "Stage: post-mix",
        f"Device: {target}",
        "Channel: all",
    ]
    peak = max(gains)
    headroom = max(0.0, peak + 1.0) if peak > 0 else 0.0
    if headroom:
        lines.append(f"Preamp: {-headroom:.1f} dB")
    if any(gains):
        lines.append("GraphicEQ: " + "; ".join(f"{f} {g:.1f}" for f, g in zip(BANDS, gains)))
    return "\n".join(lines) + "\n"

def status(path):
    p = Path(path)
    if not p.is_file():
        return {"installed": False}
    lines = p.read_text(encoding="utf-8-sig").splitlines()
    return {
        "installed": True,
        "direct_preamps": [s.strip() for s in lines if re.match(r"^\s*Preamp\s*:", s, re.I)],
        "limiter_plugin_lines": sum(bool(re.match(r"^\s*VSTPlugin\s*:", s, re.I)) for s in lines),
        "kayock_included": any(re.fullmatch(r"\s*Include\s*:\s*KayockAudio\.txt\s*", s, re.I) for s in lines),
    }
