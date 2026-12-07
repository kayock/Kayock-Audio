from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from live_eq import apply_live, locate, read_live, describe_live, WRAPPER, REALTEK, SUFFIX
from profiles import Profile, PRESETS

class LiveInline(unittest.TestCase):
    def setUp(self):
        t=TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.main=Path(t.name) / "config.txt"
        self.baseline=WRAPPER.replace("\n","\r\n",2).encode("utf-8")
        self.main.write_bytes(self.baseline)
        self.main.with_name("KayockAudio-Realtek-pre-dashboard-20261207.bak").write_bytes(self.baseline)
        self.old=self.main.with_name("KayockAudio-Realtek-original-20261207.txt")
        self.old.write_text("Preamp: 16 dB\n",encoding="utf-8")
    def test_scoped_eq_updates_only_approved_branch(self):
        apply_live(self.main,REALTEK,Profile(PRESETS["Dialogue"]))
        text=locate(self.main).read_text()
        self.assertTrue(text.endswith(SUFFIX))
        self.assertIn("Preamp: -4.0 dB", text)
        self.assertIn("2000 3.0",text)
        self.assertEqual(self.old.read_text(),"Preamp: 16 dB\n")
    def test_bypass_returns_to_neutral(self):
        apply_live(self.main,REALTEK,Profile(gains=(-6,)*10))
        self.assertTrue(apply_live(self.main,REALTEK,Profile(bypass=True))["bypass"])
        self.assertEqual(self.main.read_bytes(),self.baseline)
    @patch("live_eq.limiter_ready", return_value=False)
    def test_refuses_unsafe_writes(self, _unavailable_limiter):
        for key,prof in ((REALTEK.replace("78275","12345"),Profile()),(REALTEK,Profile(headphones=True)),(REALTEK,Profile(boost=1))):
            with self.assertRaises(ValueError):
                apply_live(self.main,key,prof)
        self.assertEqual(self.main.read_text(),WRAPPER)
    def test_refuses_existing_third_party_changes(self):
        for s in ("Preamp: 12 dB",WRAPPER.replace("Preamp: 0 dB","Preamp: 16 dB"),WRAPPER.replace("Preamp: 0 dB","Include: rogue.txt")):
            self.main.write_text(s,encoding="utf-8")
            with self.assertRaises(ValueError):
                apply_live(self.main,REALTEK,Profile())
            self.assertEqual(self.main.read_text(),s)
    def test_all_cut_profile_round_trips(self):
        apply_live(self.main,REALTEK,Profile(gains=(-6,)*10))
        self.assertIn("500 -6.0",locate(self.main).read_text())

    def test_gain_lives_only_inside_verified_limiter(self):
        from limiter_gate import plugin_line
        with patch("live_eq.limiter_ready",return_value=True):
            apply_live(self.main,REALTEK,Profile(boost=3))
        text=locate(self.main).read_text(encoding="utf-8")
        self.assertIn(plugin_line(3),text)
        self.assertNotIn("Preamp: 3",text)
        with patch("live_eq.limiter_ready",return_value=False):
            with self.assertRaises(ValueError):
                apply_live(self.main,REALTEK,Profile(boost=3))
            self.assertTrue(apply_live(self.main,REALTEK,Profile(bypass=True))["bypass"])
        self.assertEqual(self.main.read_bytes(),self.baseline)

    def test_fractional_and_headphone_boost_rejected(self):
        with patch("live_eq.limiter_ready",return_value=True):
            for p in (Profile(boost=.2),Profile(boost=6.5),Profile(boost=.5,headphones=True)):
                with self.assertRaises(ValueError):
                    apply_live(self.main,REALTEK,p)
        self.assertEqual(self.main.read_bytes(),self.baseline)


    def test_readback_and_reset_with_protected_boost(self):
        with patch("live_eq.limiter_ready", return_value=True):
            apply_live(self.main, REALTEK, Profile(PRESETS["Dialogue"], boost=1))
        before=self.main.read_bytes()
        self.assertEqual(read_live(self.main), Profile(PRESETS["Dialogue"], boost=1))
        self.assertEqual(describe_live(read_live(self.main)), "Realtek saved: Dialogue · Boost +1 dB")
        self.assertEqual(self.main.read_bytes(), before)
        apply_live(self.main, REALTEK, Profile(bypass=True))
        self.assertEqual(read_live(self.main), Profile())
        self.assertIn("Normal", describe_live(read_live(self.main)))
        self.assertEqual(self.main.read_bytes(), self.baseline)
        self.assertEqual(self.old.read_text(), "Preamp: 16 dB\n")

    def test_readback_refuses_unmanaged_config(self):
        self.main.write_text(WRAPPER.replace("Preamp: 0 dB","Preamp: 16 dB"))
        before=self.main.read_bytes()
        with self.assertRaises(ValueError):
            read_live(self.main)
        self.assertEqual(self.main.read_bytes(), before)

    def test_manual_fraction_is_rounded_before_headroom(self):
        apply_live(self.main, REALTEK, Profile((0.04,)*10))
        self.assertEqual(read_live(self.main), Profile())
        apply_live(self.main, REALTEK, Profile((0.16,)*10))
        self.assertEqual(read_live(self.main), Profile((0.2,)*10))
