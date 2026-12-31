"""Checks that run inside the packaged app, so a release is tested as shipped."""
from __future__ import annotations
import json, os, platform, sys, tempfile, time, traceback
from pathlib import Path
import numpy as np
from . import __version__, tones


def checks(progress=lambda i, n: True):
    from .wavio import read_wav, write_wav
    from .project import Project, Instrument, sha256
    from .engine import Engine, Sound, MidiIn
    from .analysis import pitch
    out = []; tmp = tempfile.TemporaryDirectory(prefix="holley-test-", ignore_cleanup_errors=True); T = Path(tmp.name); S = {}
    def imp():
        S["p"] = p = Project.create(T / "t.holley")
        for n, (x, _) in tones.demo().items(): write_wav(T / f"{n}.wav", x, 44100, 24); p.import_wav(T / f"{n}.wav")
        assert [a.recipe.root for a in p.assets.values() if a.recipe.pitched] == [60, 48, 28, 64]; return "7 sounds, 4 roots correct"
    def loop():
        p = S["p"]; a = next(x for x in p.assets.values() if "Organ" in x.name); a.recipe.rate = 32000; L = p.find_loops(a); assert L[0].passed
        a.recipe.loop_style, a.recipe.loop_start, a.recipe.loop_end = "forward", L[0].start, L[0].end; S["a"] = a; return f"score {L[0].score:.0f}"
    def export():
        p = S["p"]; I = Instrument("i", "Self test", p.auto_map([a.id for a in p.assets.values() if a.recipe.pitched])); d = p.export_sfz(I, T / "out"); q = Project.create(T / "u.holley"); j, w = q.import_sfz(d / "Self test.sfz")
        assert len(j.zones) == 4 and not w; w = read_wav(d / "Demo Organ C3.wav"); assert w.rate == 32000 and w.loops; return "SFZ and WAVs read back"
    def play():
        p, a = S["p"], S["a"]; e = Engine(48000); e.set_zones([(0, 127, 1, 127, Sound.make(p.processed(a), 32000, 48, "forward", a.recipe.loop_start, a.recipe.loop_end))]); e.on(60); t = time.perf_counter(); y = np.concatenate([e.render(512) for _ in range(280)]); t = time.perf_counter() - t
        f = pitch(y, 48000)["f0"]; assert abs(f - 261.63) < .5 and not e.error; return f"C4 measured {f:.2f} Hz, {len(y) / 48000 / t:.0f}x faster than real time"
    def store():
        p = S["p"]; p.save(); q = Project.open(p.folder); assert q.verify() == [] and q.assets == p.assets; return "saved and reopened unchanged"
    def card():
        from .card import build, Options
        p = S["p"]; I = Instrument("c", "Self test", p.auto_map([a.id for a in p.assets.values() if a.recipe.pitched])); r, _ = build(p, T / "t.bin", Options(date="2026-01-01"), instruments=[I])
        assert r["verified"] and (T / "t.bin").stat().st_size == 8 << 20; return f"{r['used_percent']}% used, checks passed, SHA-256 {r['bin_sha256'][:12]}"
    def stereo():
        from .card import build, Options
        t = np.arange(64000) / 32000; x = np.stack([np.sin(2 * np.pi * 200 * t), np.sin(2 * np.pi * 200 * t + 1)], 1) * .4; q = Project.create(T / "st.holley"); write_wav(T / "st.wav", x, 32000, 24); a = q.import_wav(T / "st.wav"); q.instruments["s"] = Instrument("s", "Wide", q.auto_map([a.id]), stereo=True)
        r, c = build(q, None, Options(date="2026-01-01")); l, m = (c.decode(s) for s in c.samples); a.half_rate = True; h = build(q, None, Options(date="2026-01-01"))[1].samples[0]; assert h.root == c.samples[0].root + 12 and h.frames < .52 * len(l); assert [w.name for w in c.waves] == ["Wide L", "Wide R"] and len(l) == len(m) and np.abs(l - m).max() > 1000; return "left and right read back as two waves of equal length"
    def package():
        from .package import export_package; from .patch.model import from_instrument
        p = S["p"]; p.instruments["c"] = I = Instrument("c", "Self test", p.auto_map([a.id for a in p.assets.values() if a.recipe.pitched])); q, _ = from_instrument(p, I, 100); p.patches[q.id] = q
        out, r, _, n = export_package(p, T, 1, date="2026-01-01"); assert n == 1 and len(r["checks"]) == 8; return f"{sum(x.is_file() for x in out.rglob('*'))} files, SYX and project read back"
    def synth():
        from .midi.sim import pair; from .patch import syx; from .patch.params import blank_common, blank_tone
        l, s, _ = pair(); c, t = blank_common("Self test"), [blank_tone() for _ in range(4)]; t[1][0x51] = 40; assert l.identify()[0][0].key == "xp30"; l.send_temp(c, t); assert l.read_patch() == (c, t)
        l.write_user([(c, t)], 9, T / "old.syx", True); assert s.patch(syx.user(8)) == (c, t) and not s.errors; return "simulated XP-30 only"
    def effects():
        from . import fx
        x = np.sin(2 * np.pi * 220 * np.arange(16000) / 32000)[:, None] * .5; assert len(fx.THE_27) == 27 and fx.apply(x, 32000, fx.rack(fx.new_slot("tube", on=False))) is x
        for k in fx.ALL: y = fx.run_slot(x, 32000, fx.new_slot(k)); assert np.isfinite(y).all() and np.array_equal(y, fx.run_slot(x, 32000, fx.new_slot(k)))
        f, y = fx.response([fx.new_slot("cem3372", cutoff=1000, res=0)], None, 32000, 32768); d = float(np.interp(1000, f, y)); assert abs(d + 3.01) < .1; return f"{len(fx.ALL)} effects repeat exactly; filter {d:.2f} dB at its cutoff"
    def drivers():
        import sounddevice as sd, rtmidi; return f"{sd.get_portaudio_version()[1].split(',')[0]}, {len(Engine.devices())} outputs, {len(MidiIn.ports())} MIDI inputs"
    T_ = [("Import and pitch detection", imp), ("Smart Loop", loop), ("WAV and SFZ export", export), ("Playback engine", play), ("Project storage", store), ("Dry effects", effects), ("Card image build and decode", card), ("Stereo and half rate", stereo), ("XP-30 patches and export package", package), ("Synthesizer messages", synth), ("Audio and MIDI libraries", drivers)]
    for i, (n, f) in enumerate(T_):
        if not progress(i, len(T_)): break
        try: out.append((n, True, f()))
        except Exception as e: out.append((n, False, f"{e!r} {traceback.format_exc().splitlines()[-3].strip()}"))
    tmp.cleanup(); return out


def run(path):
    """--self-test FILE: engine checks plus a real window; writes a JSON report."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); r = checks()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        try:
            from .ui.main import start; from PySide6.QtCore import QThreadPool
            app, w = start([sys.argv[0]], Path(d) / "ui.holley", audio=False); w.show()
            def pump(until, secs=60):
                t = time.time()
                while time.time() - t < secs and not until(): app.processEvents(); time.sleep(.005)
                assert until(), "timed out"
            w.lib.demo(); pump(lambda: len(w.p.assets) == 7 and not w.busy); w.select(next(k for k, a in w.p.assets.items() if "Organ" in a.name)); w.wave.find(); pump(lambda: not w.busy); assert w.cur.loop_state == "passed"
            for i in range(w.nav.count()): w.nav.setCurrentRow(i); pump(lambda: not w.jobs)
            assert not w.grab().isNull(); w.b_keys.setChecked(False); assert w.dock.isHidden(); w.close(); r.append(("Interface", True, f"Qt platform {app.platformName()}"))
        except Exception as e: r.append(("Interface", False, f"{e!r} {traceback.format_exc()[-400:]}"))
    ok = all(x[1] for x in r)
    Path(path).write_text(json.dumps(dict(version=__version__, passed=ok, platform=platform.platform(), machine=platform.machine(), python=platform.python_version(), frozen=bool(getattr(sys, "frozen", False)), checks=[dict(name=n, passed=p, detail=d) for n, p, d in r]), indent=1), "utf-8")
    return 0 if ok else 1
