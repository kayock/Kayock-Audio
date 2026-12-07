"""WASAPI render-loopback source for the visualizer; emits aggregate levels only."""
from collections import deque
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
import json
import math
import os
import struct
import sys
from threading import Event, Thread
from time import monotonic
from uuid import UUID

from core_audio import GUID, P, REF, U, enumerator, invoke, out, require_output, scoped
from spectrum_dsp import Spectrum, FLOOR_DB

CLIENT = GUID.parse("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2")
CAPTURE = GUID.parse("C8ADBD64-E71E-48A0-A4DE-185C395CD317")
PCM = UUID("00000001-0000-0010-8000-00aa00389b71")
FLOAT = UUID("00000003-0000-0010-8000-00aa00389b71")

def wave_format(raw):
    tag, channels, rate, _, block, bits, extra = struct.unpack_from("<HHIIHHH",raw)
    if tag == 0xfffe:
        if extra < 22 or len(raw) < 40:
            raise ValueError("Incomplete Windows audio format.")
        dtype = UUID(bytes_le=raw[24:40])
    else:
        dtype = PCM if tag == 1 else FLOAT if tag == 3 else None
    if not 1 <= channels <= 32 or not 16000 <= rate <= 384000 or block != channels*(bits//8):
        raise ValueError("Unsupported Windows audio endpoint format.")
    if dtype == PCM and bits in (16,24,32):
        code = {16:"h",24:None,32:"i"}[bits]
    elif dtype == FLOAT and bits in (32,64):
        code = {32:"f",64:"d"}[bits]
    else:
        raise ValueError("Unsupported Windows audio sample encoding.")
    return channels, rate, block, bits, dtype, code

def decode(raw, frames, fmt):
    channels, _, stride, bits, dtype, code = fmt
    used = min(channels,2)
    if code:
        unpack = struct.Struct("<"+code*used).unpack_from
        if dtype == FLOAT:
            def read(offset):
                return tuple(v if math.isfinite(v) else 0.0 for v in unpack(raw,offset))
        else:
            scale = 2**(bits-1)
            def read(offset):
                return tuple(v/scale for v in unpack(raw,offset))
    else:
        def read(offset):
            return tuple(int.from_bytes(raw[offset+3*j:offset+3*j+3],"little",signed=True)/8388608
                         for j in range(used))
    for i in range(frames):
        yield complex(*read(i*stride))

@contextmanager
def playback_loopback(endpoint):
    require_output(endpoint)
    with enumerator() as (ole, en):
        with scoped(out(en, 5, (w.LPCWSTR, endpoint))) as device:
            with scoped(out(device, 3, (c.POINTER(GUID), REF(CLIENT)), (w.DWORD, 23), (P, None))) as client:
                ptr = P()
                invoke(client, 8, [c.POINTER(P)], REF(ptr))
                if not ptr:
                    raise OSError("Windows did not return a playback format.")
                try:
                    header = c.string_at(ptr,18)
                    ext = struct.unpack_from("<H",header,16)[0]
                    raw = c.string_at(ptr,40) if ext >= 22 and header[:2] == b"\xfe\xff" else header
                    fmt = wave_format(raw)
                    invoke(client, 3, [c.c_int,w.DWORD,c.c_int64,c.c_int64,P,P],
                           0, 0x20000, 0, 0, ptr, None)  # shared render loopback
                finally:
                    ole.CoTaskMemFree(ptr)
                with scoped(out(client, 14, (c.POINTER(GUID), REF(CAPTURE)))) as stream:
                    invoke(client, 10, [])
                    try:
                        yield stream, fmt
                    finally:
                        invoke(client, 11, [])

def collect(stream, fmt, frames):
    count = U()
    got = False
    for _ in range(32):
        invoke(stream, 5, [c.POINTER(U)], REF(count))
        if not count.value:
            break
        buf, n, flags = P(), U(), w.DWORD()
        invoke(stream, 3, [c.POINTER(P),c.POINTER(U),c.POINTER(w.DWORD),P,P],
               REF(buf), REF(n), REF(flags), None, None)
        try:
            if flags.value & 1:  # discontinuity; don't bridge two chunks
                frames.clear()
            take = min(n.value,frames.maxlen)
            if take:
                got = True
                if flags.value & 2 or not buf:
                    frames.extend([0j]*take)
                else:
                    stride = fmt[2]
                    tail = c.string_at(buf.value+(n.value-take)*stride,take*stride)
                    frames.extend(decode(tail,take,fmt))
        finally:
            invoke(stream, 4, [U], n.value)
    return got

def measure(endpoint, stop, emit):
    with playback_loopback(endpoint) as (stream, fmt):
        analyzer = Spectrum(fmt[1], min(fmt[0],2))
        frames = deque(maxlen=analyzer.n)
        last_sample = last_display = monotonic()
        while not stop.is_set():
            got = collect(stream, fmt, frames)
            now = monotonic()
            if got:
                last_sample = now
            if now-last_display >= .075:
                if now-last_sample > .18:
                    frames.clear()
                levels = analyzer.analyze(tuple(frames)) if len(frames)==analyzer.n else (FLOOR_DB,)*3
                emit(levels)
                last_display = now
            stop.wait(.015)

def run(endpoint):
    stop = Event()
    def watch():
        try:
            os.read(sys.stdin.fileno(),1)
        finally:
            stop.set()
    Thread(target=watch, daemon=True).start()
    try:
        measure(endpoint, stop, lambda levels: print(json.dumps({"levels":levels}),flush=True))
    except (OSError, ValueError) as exc:
        print(json.dumps({"error":str(exc)}),flush=True)

if __name__ == "__main__":
    run(sys.argv[1])
