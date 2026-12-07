"""Spectrum UI. Only three aggregate levels cross the worker process pipe."""
from pathlib import Path
import json
import math
import subprocess
import sys
from threading import Lock, Thread
import tkinter as tk
from tkinter import ttk
from time import monotonic
from audio_ui import ACCENT, WARM
from spectrum_dsp import FLOOR_DB

class PlaybackSource:
    def __init__(self, endpoint):
        self.lock = Lock()
        self.last = None
        self.updated = monotonic()
        self.error = None
        self.process = subprocess.Popen([sys.executable,"-u",str(Path(__file__).with_name("spectrum_loopback.py")),endpoint],
                                        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                                        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        self.reader = Thread(target=self.receive,name="Kayock spectrum levels",daemon=True)
        self.reader.start()

    def receive(self):
        try:
            for line in self.process.stdout:
                packet = json.loads(line)
                with self.lock:
                    if "error" in packet:
                        self.error = str(packet["error"])
                        break
                    levels = tuple(float(x) for x in packet["levels"])
                    if len(levels)!=3 or not all(math.isfinite(v) and FLOOR_DB<=v<=0 for v in levels):
                        raise ValueError("Invalid meter levels")
                    self.last, self.updated = levels, monotonic()
        except (OSError, ValueError, KeyError, TypeError):
            with self.lock:
                self.error = "Invalid response from Windows playback worker."
        finally:
            with self.lock:
                if not self.error:
                    self.error = "Windows playback worker ended."

    def status(self):
        with self.lock:
            if monotonic()-self.updated > 2.5:
                return None,self.error or "Windows did not return playback levels."
            return self.last,self.error

    def close(self):
        p=self.process
        try:
            p.stdin.close()  # EOF asks the worker to stop and release the Windows stream.
        except OSError:
            pass
        def finish():
            try:
                p.wait(timeout=.4)
            except subprocess.TimeoutExpired:
                p.terminate()
                p.wait(timeout=2)
            finally:
                p.stdout.close()
        Thread(target=finish, name="Kayock spectrum cleanup", daemon=True).start()

class SpectrumDisplay:
    def __init__(self, parent):
        self.frame=ttk.LabelFrame(parent,text="Realtek spectrum",padding=(9,5))
        line=ttk.Frame(self.frame)
        line.pack(fill="x")
        self.labels=[]
        self.graphs=[]
        self.bars=[]
        self.levels=(FLOOR_DB,)*3
        for i,(name,hz) in enumerate((("Bass","25–250 Hz"),("Mids","250 Hz–4 kHz"),("Treble","4–20 kHz"))):
            line.columnconfigure(i,weight=1,uniform="spectrum")
            col=ttk.Frame(line)
            col.grid(row=0,column=i,sticky="ew",padx=4)
            value=tk.StringVar(col)
            self.labels.append(value)
            ttk.Label(col,text=f"{name} · {hz}",style="Dim.TLabel").pack(anchor="w")
            graph=tk.Canvas(col,width=155,height=15,background="#303641",highlightthickness=0)
            graph.pack(fill="x",pady=(3,0))
            bar=graph.create_rectangle(0,0,0,15,fill=(ACCENT,"#74b6ff",WARM)[i],width=0)
            self.graphs.append(graph)
            self.bars.append(bar)
            graph.bind("<Configure>",lambda ev,j=i:self.draw_bar(j,ev.width))
            ttk.Label(col,textvariable=value,style="Accent.TLabel").pack(anchor="w")
        self.note=tk.StringVar(parent,value="Waiting for playback…")
        ttk.Label(self.frame,textvariable=self.note,style="Dim.TLabel").pack(anchor="w")
        self.update(self.levels)

    def draw_bar(self,i,width):
        fraction=(self.levels[i]-FLOOR_DB)/(-FLOOR_DB)
        self.graphs[i].coords(self.bars[i],0,0,max(0,min(width,fraction*width)),15)

    def update(self,levels):
        self.levels=tuple(max(v,self.levels[i]-4) for i,v in enumerate(levels))
        for i,v in enumerate(self.levels):
            self.labels[i].set(f"{v:.0f} dBFS" if v>FLOOR_DB else "—")
            self.draw_bar(i,self.graphs[i].winfo_width())

    def clear(self):
        self.levels=(FLOOR_DB,)*3
        self.update(self.levels)
