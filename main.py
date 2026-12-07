"""Kayock Audio. Local Windows endpoint controls; profile export never activates effects."""
import argparse
import json
import os
from pathlib import Path
import sys
import core_audio
from profiles import Profile, BANDS, PRESETS, profile_text, status
from live_eq import apply_live, describe_live, read_live, REALTEK
from limiter_gate import limiter_ready
from audio_presets import PresetStore

TITLE = "Kayock Equalizer, Audio Controller & Sound Booster"
APO_CONFIG = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "EqualizerAPO" / "config" / "config.txt"

def gui(smoke=False, *, config_path=APO_CONFIG, exercise_reset=False, exercise_tray=False, presets_path=None):
    import tkinter as tk
    from tkinter import ttk, messagebox, filedialog, simpledialog
    from audio_ui import dark_theme, dark_title, slider as db_slider, PeakDisplay
    from spectrum_view import PlaybackSource, SpectrumDisplay
    root = tk.Tk()
    if smoke:
        root.withdraw()
    root.title(TITLE)
    icon_path = Path(__file__).with_name("Kayock-Audio.ico")
    if icon_path.is_file():
        try:
            root.iconbitmap(default=str(icon_path))
        except tk.TclError:
            pass
    root.geometry(f"860x{min(770, max(500, root.winfo_screenheight()-105))}")
    root.minsize(760, 495)
    dark_theme(root)
    viewport = tk.Canvas(root, background=root.cget("background"), highlightthickness=0)
    scroll = ttk.Scrollbar(root, orient="vertical", command=viewport.yview)
    scroll.pack(side="right", fill="y")
    viewport.configure(yscrollcommand=scroll.set)
    viewport.pack(side="left", fill="both", expand=True)
    pane = ttk.Frame(viewport, style="Page.TFrame", padding=(17, 10))
    window = viewport.create_window(0, 0, window=pane, anchor="nw")
    def fit(event):
        viewport.itemconfigure(window, width=event.width)
    viewport.bind("<Configure>", fit)
    pane.bind("<Configure>", lambda _ev: viewport.configure(scrollregion=viewport.bbox(window)))
    root.bind("<MouseWheel>", lambda event: viewport.yview_scroll(-int(event.delta/120), "units"))
    header = ttk.Frame(pane, style="Page.TFrame")
    header.pack(fill="x")
    ttk.Label(header, text="Kayock Audio", style="Title.TLabel", font=("Segoe UI", 22, "bold")).pack(side="left")
    ttk.Button(header, text="Refresh devices", command=lambda: refresh_all()).pack(side="right")
    hide_button = ttk.Button(header, text="Hide to tray", command=lambda: root.withdraw(), state="disabled")
    hide_button.pack(side="right", padx=(0, 6))
    ttk.Label(pane, text="Windows speakers, headphones and microphones · local only", style="Page.TLabel").pack(anchor="w")
    footer = tk.StringVar(value="Nothing changes until you click an Apply button.")
    device_groups = {}
    active = {"output": [], "input": []}

    def selected(kind):
        combo = device_groups[kind][0]
        n = combo.current()
        return active[kind][n] if 0 <= n < len(active[kind]) else None

    def show(kind):
        _, volume, muted, button = device_groups[kind]
        item = selected(kind)
        can_write = bool(item and "volume" in item)
        button.configure(state="normal" if can_write else "disabled")
        volume.set(item.get("volume", 0) if item else 0)
        muted.set(item.get("muted", False) if item else False)

    def refresh():
        try:
            devices = core_audio.endpoints()
            for kind, group in device_groups.items():
                old = selected(kind)
                active[kind] = [d for d in devices if d["kind"] == kind]
                group[0]["values"] = [
                    d["name"] + (" • default" if d["default"] else "") +
                    (" • volume unavailable" if "error" in d else "") for d in active[kind]]
                items = active[kind]
                if items:
                    i = next((i for i, d in enumerate(items) if old and d["id"] == old["id"]),
                             next((i for i, d in enumerate(items) if d["default"]), 0))
                    group[0].current(i)
                else:
                    group[0].set("")
                show(kind)
            footer.set(f"Found {len(active['output'])} playback and {len(active['input'])} recording devices.")
        except Exception as exc:
            footer.set(f"Couldn't read Core Audio: {exc}")

    def apply(kind):
        item = selected(kind)
        if not item:
            return
        _, volume, muted, _ = device_groups[kind]
        try:
            # Apply only the values edited, never an old snapshot of the other control.
            v, m = int(volume.get()), bool(muted.get())
            got = core_audio.apply(item["id"],
                                   volume=v if v != item["volume"] else None,
                                   muted=m if m != item["muted"] else None)
            item.update(got)
            show(kind)
            footer.set(f"{item['name']}: {got['volume']}%, {'muted' if got['muted'] else 'unmuted'}.")
        except Exception as exc:
            messagebox.showerror("Windows audio", str(exc))

    for kind, lab in (("output", "Playback"), ("input", "Microphone / recording")):
        row = ttk.LabelFrame(pane, text=lab, padding=8)
        row.pack(fill="x", pady=(9, 0))
        volume, muted = tk.IntVar(), tk.BooleanVar()
        combo = ttk.Combobox(row, state="readonly", width=46)
        combo.pack(side="left", padx=(0, 8))
        combo.bind("<<ComboboxSelected>>", lambda ev, k=kind: show(k))
        slider = ttk.Spinbox(row, from_=0, to=100, width=4, textvariable=volume)
        slider.pack(side="left")
        ttk.Label(row, text="%").pack(side="left", padx=(3, 10))
        ttk.Checkbutton(row, text="Mute", variable=muted).pack(side="left", padx=(0, 8))
        button = ttk.Button(row, text="Apply level / mute", command=lambda k=kind: apply(k))
        button.pack(side="left")
        device_groups[kind] = combo, volume, muted, button
    meter_box = ttk.Frame(pane, style="Page.TFrame")
    meter_box.pack(fill="x", pady=(8, 0))
    meter = PeakDisplay(meter_box, core_audio.output_meter)
    spectrum = SpectrumDisplay(meter_box)
    meter.frame.pack(fill="x")
    use_spectrum = tk.BooleanVar(value=False)
    source = None
    source_key = None
    started = 0.0
    def stop_spectrum(clear=True):
        nonlocal source, source_key
        if source:
            source.close()
        source = source_key = None
        if clear:
            spectrum.clear()
    def switch_meter():
        if use_spectrum.get():
            meter.sample(None)
            meter.frame.pack_forget()
            spectrum.note.set("Waiting for Realtek playback…")
            spectrum.frame.pack(fill="x")
        else:
            stop_spectrum()
            spectrum.frame.pack_forget()
            meter.frame.pack(fill="x")
    ttk.Checkbutton(meter_box, text="Show bass, mids and treble", variable=use_spectrum,
                    command=switch_meter).pack(anchor="w", before=meter.frame)

    panel = ttk.LabelFrame(pane, text="System-wide EQ • Realtek speakers", padding=10)
    panel.pack(fill="x", pady=(9, 0))
    gains = [tk.DoubleVar(value=0) for _ in BANDS]
    heads = tk.BooleanVar(value=False)
    band_controls = []
    for k, (f, g) in enumerate(zip(BANDS, gains)):
        panel.columnconfigure(k, weight=1, uniform="band")
        band = ttk.Frame(panel)
        band.grid(row=0, column=k, sticky="n", padx=2)
        label = f"{f} Hz" if f < 1000 else f"{f // 1000} kHz"
        ttk.Label(band, text=label).pack()
        control, db = db_slider(band, g, vertical=True)
        band_controls.append(control)
        control.pack()
        ttk.Label(band, textvariable=db, width=8, anchor="center", style="Accent.TLabel").pack()
    sub = ttk.Frame(panel)
    sub.grid(row=2, column=0, columnspan=10, sticky="ew", pady=(6,0))
    for label, curve in PRESETS.items():
        def preset(items=curve):
            for variable, v in zip(gains, items):
                variable.set(v)
        ttk.Button(sub, text=label, command=preset).pack(side="left", padx=3)
    ttk.Checkbutton(sub, text="Headphones profile", variable=heads).pack(side="left", padx=8)

    gainrow=ttk.Frame(panel)
    gainrow.grid(row=3,column=0,columnspan=10,sticky="w",pady=(8,0))
    positive=tk.DoubleVar(value=0)
    ttk.Label(gainrow,text="Speaker boost (dB):").pack(side="left",padx=(0,6))
    boost_control, boost_db = db_slider(gainrow, positive, vertical=False)
    boost_control.pack(side="left")
    ttk.Label(gainrow, textvariable=boost_db, width=8, anchor="center", style="Accent.TLabel").pack(side="left")
    boost_label=tk.StringVar(value="Realtek speakers only; waiting for a verified limiter.")
    ttk.Label(gainrow, textvariable=boost_label, style="Dim.TLabel").pack(side="left", padx=5)
    saved_text = tk.StringVar()
    draft_text = tk.StringVar()
    saved = None
    store = PresetStore(presets_path)
    preset_note = tk.StringVar()
    known_presets = {}

    def is_realtek_selected():
        choice = selected("output")
        return bool(choice and choice["id"].lower() == REALTEK and not heads.get())

    def current_profile(export_only=False):
        return Profile(tuple(x.get() for x in gains), 0 if export_only else positive.get(), heads.get())

    def show_draft(*_):
        if not is_realtek_selected() or saved is None:
            draft_text.set("Select Realtek speakers for live controls. Other profiles are export only."
                           if not is_realtek_selected() else "Live controls unavailable. Profile export only.")
            return
        try:
            draft = current_profile()
            draft.checked()
            draft_text.set("Unapplied changes" if draft != saved else "Controls match saved settings")
        except (tk.TclError, ValueError):
            draft_text.set("Enter EQ values from −9 to +9 dB and boost from 0 to +6 dB.")

    def sync_live(*_, load_draft=False):
        nonlocal saved
        try:
            saved = read_live(config_path)
        except (OSError, ValueError):
            saved = None
        selected_realtek = is_realtek_selected()
        verified = limiter_ready() if (selected_realtek or (saved and saved.boost)) else False
        if saved is None:
            saved_text.set("Realtek saved settings unavailable. No changes made.")
        else:
            note = describe_live(saved)
            if saved.boost and not verified:
                note += " · Limiter not verified"
            saved_text.set(note)
            if load_draft:
                for var, value in zip(gains, saved.gains):
                    var.set(value)
                positive.set(saved.boost)
        writable = bool(saved is not None and selected_realtek)
        boost_control.configure(state="normal" if writable and verified else "disabled")
        boost_label.set("0 to +6 dB · verified limiter" if writable and verified
                        else "Boost unavailable on this output or without the verified limiter.")
        apply_button.configure(state="normal" if writable else "disabled")
        reset_button.configure(state="normal" if writable else "disabled")
        sync_presets()
        show_draft()

    def refresh_all():
        refresh()
        sync_live()

    def open_dashboard():
        root.deiconify()
        root.lift()
        root.after_idle(lambda: dark_title(root))

    def change_live(reset=False, from_tray=False, named=None):
        if not from_tray and not is_realtek_selected():
            return
        try:
            profile = store.read()[named] if named is not None else (Profile(bypass=True) if reset else current_profile())
            apply_live(config_path, REALTEK, profile)
            sync_live(load_draft=is_realtek_selected())
            footer.set(f"Applied Realtek preset: {named}." if named is not None
                       else "Realtek reset: EQ flat and boost off. Windows volume and mute unchanged." if reset
                       else "Realtek settings saved.")
        except PermissionError:
            sync_live()
            if from_tray and not smoke:
                open_dashboard()
            messagebox.showerror("Windows permission", "Windows blocked the profile write. No audio permissions were changed. If you choose, reopen Kayock Audio as administrator for live EQ.")
        except Exception as exc:
            sync_live()
            if from_tray and not smoke:
                open_dashboard()
            messagebox.showerror("Live EQ", "That preset is no longer available." if isinstance(exc, KeyError) else str(exc))

    def sync_presets(prefer=None):
        nonlocal known_presets
        try:
            known_presets = store.read()
        except (OSError, ValueError):
            known_presets = {}
            preset_note.set("Couldn’t read saved presets. The file was left alone.")
        else:
            preset_note.set("Save sliders without changing playback. Apply to switch.")
        names = sorted(known_presets, key=str.casefold)
        combo_presets["values"] = names
        selection = prefer or combo_presets.get()
        if selection not in known_presets:
            selection = names[0] if names else ""
        combo_presets.set(selection)
        ready = bool(known_presets and selection)
        apply_preset.configure(state="normal" if ready and saved is not None and is_realtek_selected() else "disabled")
        save_preset.configure(state="normal" if is_realtek_selected() else "disabled")
        delete_preset.configure(state="normal" if ready else "disabled")

    def save_sliders():
        name = simpledialog.askstring("Save Realtek preset", "Preset name:", parent=root)
        if name is None:
            return
        try:
            profile = current_profile()
            try:
                actual = store.save(name, profile)
            except FileExistsError as exc:
                if not messagebox.askyesno("Replace preset?", f"Replace {exc.args[0]} with these sliders?", parent=root):
                    return
                actual = store.save(exc.args[0], profile, replace=True)
            sync_presets(actual)
            refresh_tray_controls()
            footer.set(f"Saved {actual}. Playback unchanged.")
        except (OSError, ValueError, tk.TclError) as exc:
            messagebox.showerror("Save preset",str(exc),parent=root)

    def delete_selected():
        name = combo_presets.get()
        if not name or not messagebox.askyesno("Delete preset?", f"Delete {name}? Current audio settings will stay as they are.", parent=root):
            return
        try:
            store.delete(name)
            sync_presets()
            refresh_tray_controls()
            footer.set(f"Deleted {name}. Playback unchanged.")
        except (OSError, ValueError) as exc:
            messagebox.showerror("Delete preset",str(exc),parent=root)

    def tray_allowed(action):
        realtek = any(d["id"].lower() == REALTEK for d in active["output"])
        if action == "reset" or action.startswith("preset:"):
            try:
                return bool(realtek and read_live(config_path) and
                            (action == "reset" or action[7:] in known_presets))
            except (OSError, ValueError):
                return False
        return realtek or action in ("open", "exit")

    exiting = False

    def tray_action(action):
        nonlocal exiting
        if action == "open":
            open_dashboard()
        elif action == "exit":
            exiting = True
            root.destroy()
        elif action == "reset" and tray_allowed(action):
            change_live(reset=True, from_tray=True)
        elif action.startswith("preset:") and tray_allowed(action):
            change_live(from_tray=True, named=action[7:])
        elif action in ("up", "down", "mute") and tray_allowed(action):
            try:
                result = core_audio.adjust_output(REALTEK, action)
                # Keep other devices and unapplied level controls alone.
                current = selected("output")
                if current and current["id"].lower() == REALTEK:
                    _, volume, muted, _ = device_groups["output"]
                    key, var = ("muted", muted) if action == "mute" else ("volume", volume)
                    current[key] = result[key]
                    var.set(result[key])
                footer.set(f"Realtek: {result['volume']}%, {'muted' if result['muted'] else 'unmuted'}.")
            except (OSError, ValueError) as exc:
                if not smoke:
                    open_dashboard()
                messagebox.showerror("Realtek quick controls", str(exc))

    def export():
        item = selected("output")
        if not item:
            messagebox.showinfo("Kayock Audio", "Select an output device first.")
            return
        try:
            content = profile_text(item["id"], current_profile(export_only=True))
            path = filedialog.asksaveasfilename(title="Export an inactive profile", defaultextension=".txt",
                      initialfile="KayockAudio-preview.txt", filetypes=[("Text profile","*.txt")])
            if path:
                dst = Path(path).resolve()
                # Keep all live APO files untouched, including existing includes.
                if dst.is_relative_to(APO_CONFIG.parent.resolve()):
                    raise ValueError("Export outside the live Equalizer APO config folder.")
                if dst.exists():
                    raise FileExistsError("Choose a new file name. Kayock Audio doesn't overwrite exports.")
                with dst.open("x", encoding="utf-8", newline="\n") as f:
                    f.write(content)
                footer.set(f"Exported {dst.name}. No live audio effects changed.")
        except Exception as exc:
            messagebox.showerror("EQ profile", str(exc))

    row4 = ttk.Frame(panel)
    row4.grid(row=4, column=0, columnspan=10, sticky="w", pady=(8,0))
    apply_button = ttk.Button(row4, text="Apply live EQ", style="Apply.TButton", command=change_live)
    apply_button.pack(side="left", padx=3)
    reset_button = ttk.Button(row4, text="Back to normal", command=lambda: change_live(True))
    reset_button.pack(side="left", padx=3)
    ttk.Button(row4, text="Export inactive profile…", command=export).pack(side="left", padx=3)
    ttk.Label(panel, textvariable=saved_text, wraplength=730, style="Accent.TLabel", font=("Segoe UI", 10, "bold")).grid(
        row=5, column=0, columnspan=10, sticky="w", pady=(10,0))
    ttk.Label(panel, textvariable=draft_text, wraplength=760).grid(
        row=6, column=0, columnspan=10, sticky="w")
    preset_panel = ttk.LabelFrame(pane, text="My Realtek presets", padding=(9,5))
    preset_panel.pack(fill="x", pady=(7,0))
    preset_row = ttk.Frame(preset_panel)
    preset_row.pack(fill="x")
    combo_presets = ttk.Combobox(preset_row, state="readonly", width=23)
    combo_presets.pack(side="left", padx=(0,6))
    combo_presets.bind("<<ComboboxSelected>>", lambda _ev: sync_presets())
    apply_preset = ttk.Button(preset_row, text="Apply preset", style="Apply.TButton",
                              command=lambda: change_live(named=combo_presets.get()))
    apply_preset.pack(side="left", padx=(0,5))
    save_preset = ttk.Button(preset_row, text="Save sliders…", command=save_sliders)
    save_preset.pack(side="left", padx=(0,5))
    delete_preset = ttk.Button(preset_row, text="Delete…", command=delete_selected)
    delete_preset.pack(side="left")
    ttk.Label(preset_panel, textvariable=preset_note, style="Dim.TLabel").pack(anchor="w")
    ttk.Label(pane, textvariable=footer, wraplength=730, style="Page.TLabel").pack(anchor="w", pady=(10,0))
    device_groups["output"][0].bind("<<ComboboxSelected>>", lambda _ev: (show("output"), sync_live()))
    heads.trace_add("write", sync_live)
    for var in (*gains, positive):
        var.trace_add("write", show_draft)
    refresh()
    sync_live(load_draft=True)
    tray = None
    def refresh_tray_controls():
        if tray:
            names = sorted(known_presets,key=str.casefold)
            tray.set_presets(names)
            actions = [a for a in ("up","down","mute","open","exit") if tray_allowed(a)]
            if tray_allowed("reset"):
                actions.append("reset")
                actions.extend("preset:"+name for name in names)
            tray.set_allowed(actions)

    if not smoke or exercise_tray:
        try:
            from windows_tray import Tray
            tooltip = "Kayock Audio (tray test)" if smoke else "Kayock Audio · right-click for Realtek controls"
            tray = Tray(tray_action, tooltip=tooltip, probe=exercise_tray)
            hide_button.configure(state="normal")
        except (OSError, AttributeError) as exc:
            # Without a tray icon there is nowhere to bring back a hidden window.
            footer.set(f"Tray unavailable. Dashboard still works. ({exc})")
            if exercise_tray:
                root.destroy()
                raise
    if smoke:
        root.update_idletasks()
        spectrum.update((-12., -30., -51.))
        if not (spectrum.levels[0] > spectrum.levels[1] > spectrum.levels[2]):
            raise RuntimeError("The spectrum did not render distinct band levels.")
        if not active["output"]:
            root.destroy()
            raise RuntimeError("No playback device was enumerated")
        before = saved_text.get()
        tray_verified = False
        if exercise_tray:
            from unittest.mock import patch
            if not tray or not tray.added or config_path.resolve() == APO_CONFIG.resolve():
                raise RuntimeError("Tray smoke requires a temporary profile and an accepted icon.")
            try:
                from time import sleep, monotonic
                from windows_tray import CALLBACK, WM_RBUTTONUP, WM_LBUTTONUP
                refresh_tray_controls()
                native = tray.native
                assert native.post(native.hwnd, CALLBACK, 1, WM_RBUTTONUP)
                if not tray.menu_probed.wait(2):
                    raise RuntimeError("Right-click callback did not build the Windows tray menu")
                assert native.post(native.hwnd, CALLBACK, 1, WM_LBUTTONUP)
                # Verify the queue receives the native click without showing a real window.
                dispatched = []
                tray.dispatch = dispatched.append
                until = monotonic() + 2
                while not dispatched and monotonic() < until:
                    tray.pump()
                    sleep(.015)
                if dispatched != ["open"]:
                    raise RuntimeError("Left-click callback did not route through the queue")
                tray.dispatch = tray_action
                if presets_path is not None:
                    names = sorted(known_presets,key=str.casefold)
                    tray.probe_selection = names.index("Late Night") + 1001
                    tray.menu_probed.clear()
                    assert native.post(native.hwnd, CALLBACK, 1, WM_RBUTTONUP)
                    if not tray.menu_probed.wait(2):
                        raise RuntimeError("Preset submenu did not build")
                    until = monotonic()+2
                    while not footer.get().startswith("Applied Realtek preset: Late Night") and monotonic()<until:
                        tray.pump()
                        sleep(.015)
                    if read_live(config_path) != known_presets["Late Night"]:
                        raise RuntimeError("Tray submenu did not apply Late Night to the test profile")
                    tray.probe_selection = 0
                with patch("core_audio.adjust_output", return_value={"volume":80,"muted":False}) as adjust:
                    tray.dispatch("up")
                    tray.dispatch("mute")
                    if [args.args for args in adjust.call_args_list] != [(REALTEK, "up"), (REALTEK, "mute")]:
                        raise RuntimeError("Tray did not route the controls to Realtek")
                tray.dispatch("reset")
                if read_live(config_path) != Profile():
                    raise RuntimeError("Tray reset did not clear the temporary profile")
                tray_verified = True
            finally:
                tray.close()
        if exercise_reset:
            if config_path.resolve() == APO_CONFIG.resolve():
                raise ValueError("Reset smoke test requires a fixture, not the live config.")
            i = next(i for i,d in enumerate(active["output"]) if d["id"].lower() == REALTEK)
            device_groups["output"][0].current(i)
            sync_live(load_draft=True)
            root.update_idletasks()
            if str(reset_button["state"]) != "normal":
                raise RuntimeError("Fixture reset button is disabled")
            band_controls[0].set(-5)
            if gains[0].get() != -5 or draft_text.get() != "Unapplied changes":
                raise RuntimeError("Moving an EQ slider did not flag a pending change")
            boost_control.set(2.5)
            if positive.get() != 2.5:
                raise RuntimeError("Moving the boost slider did not update its value")
            if read_live(config_path).boost != 1:
                raise RuntimeError("Moving a slider wrote the fixture without Apply")
            reset_button.invoke()
            if not saved_text.get().startswith("Realtek saved: Normal") or draft_text.get() != "Controls match saved settings":
                raise RuntimeError("Reset did not clear the fixture and pending edit")
        choice = selected("output")
        peak = meter.sample(choice["id"] if choice else None)
        peak_status = meter.note.get()
        meter.close()
        meter.show_peak(.5)
        lit = any(meter.canvas.itemcget(item, "fill") == "#65eac4" for item in meter.canvas.find_withtag("meter"))
        if not lit:
            raise RuntimeError("Playback meter did not render a supplied peak")
        print(json.dumps({"ui_created": True, "outputs": len(active["output"]), "inputs": len(active["input"]),
                          "saved_at_launch": before, "saved_after": saved_text.get(), "draft": draft_text.get(),
                          "dark": root.cget("background"), "band_sliders": len(band_controls),
                          "endpoint_peak": peak, "peak_status": peak_status, "meter_rendered": lit,
                          "content_height": pane.winfo_reqheight(), "content_width": pane.winfo_reqwidth(),
                          "tray_verified": tray_verified}))
        root.destroy()
    else:
        def poll():
            if root.state() == "normal":
                sync_live()
            root.after(2500, poll)
        def poll_meter():
            nonlocal source, source_key, started
            if root.state() != "normal":
                meter.sample(None)
                if source_key:
                    stop_spectrum()
                root.after(350, poll_meter)
                return
            choice = selected("output")
            endpoint = choice["id"].lower() if choice else None
            if not use_spectrum.get():
                meter.sample(endpoint)
            elif endpoint != REALTEK:
                if source_key:
                    stop_spectrum()
                spectrum.note.set("Select Realtek speakers for the spectrum. Other outputs can use the peak meter.")
            else:
                from time import monotonic
                if source_key != endpoint:
                    stop_spectrum()
                    source_key, started = endpoint, monotonic()
                    spectrum.note.set("Opening Realtek playback…")
                    try:
                        source=PlaybackSource(endpoint)
                    except OSError:
                        spectrum.note.set("Spectrum unavailable. Uncheck the box to use the peak meter.")
                if source:
                    levels, error = source.status()
                    if error:
                        spectrum.clear()
                        spectrum.note.set("No spectrum data. Uncheck the box to use the peak meter.")
                    elif levels is not None:
                        spectrum.update(levels)
                        spectrum.note.set("Windows playback · left and right · no recording")
                    elif monotonic()-started > 1:
                        spectrum.note.set("Waiting for Windows playback…")
            root.after(80 if use_spectrum.get() else 60, poll_meter)
        def poll_tray():
            if not tray or not tray.worker.is_alive():
                hide_button.configure(state="disabled")
                if root.state() == "withdrawn":
                    open_dashboard()
                footer.set("Windows tray unavailable. Dashboard still works.")
                return
            tray.pump()
            if not exiting:
                root.after(120, poll_tray)
        root.after(2500, poll)
        root.after(80, poll_meter)
        if tray:
            refresh_tray_controls()
            def poll_tray_settings():
                if root.state() != "normal":
                    sync_presets()
                refresh_tray_controls()
                root.after(2500, poll_tray_settings)
            root.after(0, poll_tray)
            root.after(2500, poll_tray_settings)
        root.after_idle(lambda: dark_title(root))
        try:
            root.mainloop()
        finally:
            stop_spectrum(clear=False)
            meter.close()
            if tray:
                tray.close()

def main(argv=None):
    parser = argparse.ArgumentParser(description=TITLE)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--status", action="store_true", help="Read-only Windows endpoints and APO status")
    group.add_argument("--ui-smoke", action="store_true", help="Create and close the UI without changing audio")
    args = parser.parse_args(argv)
    if args.status:
        print(json.dumps({"devices": core_audio.endpoints(), "equalizer_apo": status(APO_CONFIG)}, ensure_ascii=True))
    else:
        gui(args.ui_smoke)

if __name__ == "__main__":
    main()
