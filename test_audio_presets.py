from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from audio_presets import PresetStore, LATE_NIGHT, MAX_PRESETS
from profiles import Profile, PRESETS

class PresetTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file=Path(tmp.name)/"presets.json"
        self.store=PresetStore(self.file)

    def test_seed_existing_and_load_across_windows(self):
        everyday=Profile(PRESETS["Warm"],boost=1)
        self.assertEqual(self.store.seed(everyday),{"Everyday":everyday,"Late Night":LATE_NIGHT})
        self.assertEqual(PresetStore(self.file).read(),self.store.read())
        self.store.delete("Everyday")
        self.assertEqual(self.store.seed(everyday),{"Late Night":LATE_NIGHT})

    def test_named_unicode_preset_preserves_bands_and_selected_boost(self):
        p=Profile(PRESETS["Dialogue"],boost=1.5)
        self.assertEqual(self.store.save("  Movies & café  ",p),"Movies & café")
        self.assertEqual(PresetStore(self.file).read(),{"Movies & café":p})
        self.assertIn("café",self.file.read_text(encoding="utf-8"))

    def test_names_replace_only_with_permission(self):
        self.store.save("Quiet",Profile())
        with self.assertRaises(FileExistsError):
            self.store.save("quiet",LATE_NIGHT)
        self.assertEqual(self.store.read()["Quiet"],Profile())
        self.store.save("quiet",LATE_NIGHT,replace=True)
        self.assertEqual(self.store.read(),{"Quiet":LATE_NIGHT})

    def test_invalid_saved_data_and_profile_are_never_overwritten(self):
        for name,p in (("line\nbreak",Profile()),("bad boost",Profile(boost=.23)),
                       ("mic",Profile(headphones=True)),("overflow",Profile(boost=8))):
            with self.subTest(name=name),self.assertRaises(ValueError):
                self.store.save(name,p)
        self.assertFalse(self.file.is_file())
        raw=b"not json"
        self.file.write_bytes(raw)
        with self.assertRaises(ValueError):
            self.store.save("Good",Profile())
        self.assertEqual(self.file.read_bytes(),raw)

    def test_maximum_count_and_deletion(self):
        for i in range(MAX_PRESETS):
            self.store.save(f"Preset {i}",Profile())
        with self.assertRaises(ValueError):
            self.store.save("Another",Profile())
        self.store.delete("Preset 0")
        self.store.save("Another",Profile())
        self.assertEqual(len(self.store.read()),MAX_PRESETS)
