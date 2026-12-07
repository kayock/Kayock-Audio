import math
from pathlib import Path
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from profiles import Profile, PRESETS, profile_text, status
import core_audio
import main

OUT = "{0.0.0.00000000}.{78275716-0a83-459b-a591-f184b4ddc30a}"
MIC = OUT.replace("{0.0.0.", "{0.0.1.")

class Profiles(unittest.TestCase):
    def test_dialogue_has_headroom_and_device_scope(self):
        result = profile_text(OUT, Profile(PRESETS["Dialogue"]))
        self.assertIn("Stage: post-mix", result)
        self.assertIn("Device: 78275716-0a83-459b-a591-f184b4ddc30a", result)
        self.assertIn("Preamp: -4.0 dB", result)
        self.assertIn("2000 3.0", result)
    def test_mics_and_injection_rejected(self):
        for bad in [MIC, OUT + "\nPreamp: 99 dB", "Default", ""]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                profile_text(bad, Profile())
    def test_flat_is_unity(self):
        self.assertNotIn("Preamp:", profile_text(OUT, Profile()))
        self.assertNotIn("GraphicEQ:", profile_text(OUT, Profile()))
    def test_bypass_is_unity(self):
        s = profile_text(OUT, Profile(PRESETS["Dialogue"], bypass=True))
        self.assertNotIn("Preamp:", s)
        self.assertNotIn("GraphicEQ:", s)
    def test_boost_locked(self):
        for profile, ready in [(Profile(boost=1), False), (Profile(boost=1), True),
                               (Profile(boost=1, headphones=True), True), (Profile(boost=7), True)]:
            with self.subTest(profile=profile, ready=ready), self.assertRaises(ValueError):
                profile_text(OUT, profile, limiter_ready=ready)
    def test_nonfinite_and_invalid_bands(self):
        for v in [float("inf"), math.nan, -10, True, "7"]:
            with self.subTest(v=v), self.assertRaises(ValueError):
                profile_text(OUT, Profile((0,)*9 + (v,)))
        with self.assertRaises(ValueError):
            profile_text(OUT, Profile((0,)*9))
    def test_config_probe_reads_existing_gain_without_modifying(self):
        with TemporaryDirectory() as d:
            target = Path(d) / "config.txt"
            self.assertEqual(status(target), {"installed":False})
            text = "Preamp: 16 dB\nInclude: example.txt\n"
            target.write_text(text, encoding="utf-8")
            self.assertEqual(status(target)["direct_preamps"], ["Preamp: 16 dB"])
            self.assertFalse(status(target)["kayock_included"])
            self.assertEqual(target.read_text(encoding="utf-8"), text)
    def test_volume_request_validation_precedes_native_calls(self):
        with patch("core_audio.enumerator", side_effect=AssertionError("should not invoke COM")):
            for kwargs in [{"volume":101},{"volume":True},{"volume":-1},{"muted":1}]:
                with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                    core_audio.apply(OUT, **kwargs)
    def test_status_entry_point(self):
        with patch("core_audio.endpoints", return_value=[]), patch("main.status", return_value={"installed":False}), patch("builtins.print") as emit:
            main.main(["--status"])
            self.assertIn('"devices": []', emit.call_args.args[0])


    def test_meter_rejects_capture_and_invalid_endpoints_before_com(self):
        with patch("core_audio.enumerator", side_effect=AssertionError("should not invoke COM")):
            for endpoint in (MIC, "default", OUT+"\n"):
                with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                    with core_audio.output_meter(endpoint):
                        pass

    def test_meter_display_scale(self):
        from audio_ui import peak_fraction
        for value, expected in [(0, 0), (.001, 0), (.01, 1/3), (.1, 2/3), (1., 1), (math.nan, 0)]:
            with self.subTest(value=value):
                self.assertAlmostEqual(peak_fraction(value), expected)

    def test_tray_actions_use_current_level_and_touch_only_the_requested_control(self):
        from contextlib import nullcontext
        with patch("core_audio.enumerator", return_value=nullcontext((None, "enumerator"))), \
             patch("core_audio.out", return_value="device"), \
             patch("core_audio.scoped", side_effect=nullcontext), \
             patch("core_audio.controller", return_value=nullcontext("control")), \
             patch("core_audio.values") as values, patch("core_audio.invoke") as invoke:
            for action, start, slot, target in [("up", 98, 7, 1.0), ("down", 2, 7, 0.0),
                                                 ("mute", 50, 14, True)]:
                with self.subTest(action=action):
                    values.return_value = {"volume": start, "muted": False}
                    invoke.reset_mock()
                    core_audio.adjust_output(OUT, action)
                    self.assertEqual(invoke.call_count, 1)
                    self.assertEqual(invoke.call_args.args[1], slot)
                    self.assertEqual(invoke.call_args.args[3], target)
            values.return_value = {"volume": 100, "muted": True}
            invoke.reset_mock()
            core_audio.adjust_output(OUT, "up")
            invoke.assert_not_called()

    def test_tray_actions_refuse_microphone_and_unknown_action_before_com(self):
        with patch("core_audio.enumerator", side_effect=AssertionError("should not invoke COM")):
            for endpoint, action in [(MIC, "mute"), (OUT, "reset"), (OUT, "up ")]:
                with self.subTest(endpoint=endpoint, action=action), self.assertRaises(ValueError):
                    core_audio.adjust_output(endpoint, action)

if __name__ == "__main__":
    unittest.main()
