import math
import struct
import unittest
from unittest.mock import patch

from spectrum_dsp import Spectrum, FLOOR_DB
from spectrum_loopback import decode, playback_loopback, wave_format, FLOAT

class SpectrumTests(unittest.TestCase):
    def test_bass_mids_treble_selectivity(self):
        analyzer = Spectrum(48000, 1)
        for band, f in enumerate((120, 1000, 9000)):
            frames = tuple(.2*math.sin(2*math.pi*f*i/48000) for i in range(analyzer.n))
            result = analyzer.analyze(frames)
            self.assertAlmostEqual(result[band],-17,delta=1)
            self.assertGreater(result[band],max(result[j] for j in range(3) if j!=band)+25)
        self.assertEqual(analyzer.analyze((0j,)*analyzer.n),(FLOOR_DB,)*3)

    def test_mixed_stereo_keeps_opposite_phase_voices(self):
        analyzer = Spectrum(48000,2)
        frames=[]
        for i in range(analyzer.n):
            signal = sum(a*math.sin(2*math.pi*f*i/48000) for a,f in ((.16,120),(.10,1000),(.04,9000)))
            frames.append(complex(signal,-signal))
        for actual,expected in zip(analyzer.analyze(frames),(-19,-23,-31)):
            self.assertAlmostEqual(actual,expected,delta=1)

    def test_extensible_float_and_bounded_pcm_decode(self):
        base = struct.pack("<HHIIHHH", 0xfffe, 2, 48000, 384000, 8, 32, 22)
        fmt = wave_format(base + struct.pack("<HI",32,3) + FLOAT.bytes_le)
        self.assertEqual(list(decode(struct.pack("<ff",.25,-.5),1,fmt)),[.25-.5j])
        pcm = wave_format(struct.pack("<HHIIHHH",1,1,44100,88200,2,16,0))
        self.assertEqual(list(decode(struct.pack("<h",-16384),1,pcm)),[-.5+0j])
        pcm24 = wave_format(struct.pack("<HHIIHHH",1,1,44100,132300,3,24,0))
        self.assertEqual(list(decode(bytes.fromhex("0000c0"),1,pcm24)),[-.5+0j])
        with self.assertRaises(ValueError):
            wave_format(base)

    def test_capture_endpoint_rejected_before_com_initialization(self):
        with patch("spectrum_loopback.enumerator",side_effect=AssertionError("Do not open capture devices")):
            with self.assertRaises(ValueError):
                with playback_loopback("{0.0.1.00000000}.{78275716-0a83-459b-a591-f184b4ddc30a}"):
                    pass
