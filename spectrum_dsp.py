"""Small FFT for the Kayock playback visualization. No audio is stored."""
import cmath
import math

BANDS = ((25, 250), (250, 4000), (4000, 20000))
FLOOR_DB = -64.0

class Spectrum:
    def __init__(self, rate, channels):
        self.n = 2048 if rate <= 48000 else 4096
        self.channels = channels
        n = self.n
        bits = n.bit_length()-1
        self.reverse = tuple(int(f"{i:0{bits}b}"[::-1], 2) for i in range(n))
        self.window = tuple(.5-.5*math.cos(2*math.pi*i/n) for i in range(n))
        self.norm = n*sum(w*w for w in self.window)*channels
        self.twiddles = tuple(cmath.exp(-2j*math.pi*k/n) for k in range(n//2))
        self.bins = tuple(range(max(1, math.ceil(low*n/rate)),
                                min(n//2, math.ceil(high*n/rate))) for low, high in BANDS)

    def analyze(self, frames):
        n = self.n
        if len(frames) != n:
            raise ValueError("Spectrum needs one complete FFT window.")
        if not any(frames):
            return (FLOOR_DB,)*3
        data = [frames[j]*self.window[j] for j in self.reverse]
        twiddles = self.twiddles
        width = 2
        while width <= n:
            half, stride = width//2, n//width
            for start in range(0, n, width):
                for i in range(half):
                    a, b = start+i, start+i+half
                    u, v = data[a], data[b]*twiddles[i*stride]
                    data[a], data[b] = u+v, u-v
            width *= 2
        # Pack L and R into the real/imaginary parts. Summing ± bins separately
        # preserves stereo energy even when L and R have opposite phase.
        def band_db(bins):
            energy = sum(abs(data[k])**2 + abs(data[-k])**2 for k in bins)/self.norm
            return max(FLOOR_DB, min(0.0, 10*math.log10(energy))) if energy > 0 else FLOOR_DB
        return tuple(band_db(bins) for bins in self.bins)
