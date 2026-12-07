# Kayock Audio 1.0.0

A Windows desktop equalizer, speaker boost, and tray controller by Kayock.

- 10-band EQ and limiter-protected boost for the qualified Realtek speakers
- Playback peak meter and optional bass, mids, and treble spectrum
- Separate Windows endpoint volume and mute controls
- Named local presets and Windows tray switching

## Run on Windows

The verified dashboard uses Python 3.14 with Tk at C:/Python314. Extract
the release ZIP and run Launch-Kayock-Audio.cmd. It does not install
Python, audio drivers, Equalizer APO, or a startup entry. The included
install_start_shortcut.py optionally creates a per-user shortcut.

The live EQ in this version binds to the original qualified Realtek
endpoint and a pre-existing guarded Equalizer APO configuration. On
another PC the dashboard can still expose Windows volume and mute, but
live EQ, boost, and the Realtek spectrum are not plug-and-play. The
optional administrator limiter repair is for the already-qualified
original configuration, not a general installer. This release is not
code signed.

Personal presets and recovery snapshots are not included. The app stores
named presets locally. The visualizer analyzes playback in memory and
never opens a microphone or saves audio.

## Checks

Use python -m unittest -q from the extracted application directory. The
separate limiter/verify_dll.py can test the bundled DLL offline. Run
Verify-Kayock-Audio.cmd to check the release ZIP contents after extraction.
