import json, struct, shutil
import numpy as np, pytest
from holley import tones, sfz, smartloop
from holley.wavio import read_wav, write_wav, WavError, quantize
from holley.analysis import pitch, analyze, levels
from holley.recipe import Recipe, render, resample, publish_audio, carry_loop, rendered_frames
from holley.loopstyles import frame_map, bake_forward, STYLES, FORWARD_LIKE, ONESHOT
from holley.project import Project, ProjectError, Zone, Instrument, sha256, safe_name
from holley.engine import Engine, Sound, MidiIn

R = 44100
hz = lambda m: 440 * 2 ** ((m - 69) / 12)


# ---------- WAV
@pytest.mark.parametrize("bits,ch", [(b, c) for b in (8, 16, 24, 32) for c in (1, 2)])
def test_pcm_roundtrip_is_exact(tmp_path, bits, ch):
    rng = np.random.default_rng(1); s = 2 ** (bits - 1)
    v = rng.integers(-s, s, (999, ch)); v[0] = -s; v[1] = s - 1
    assert write_wav(tmp_path / "a.wav", v / s, R, bits, root=61, cents=-12.5, loops=[(10, 200, "forward")]) == 0
    w = read_wav(tmp_path / "a.wav")
    assert np.array_equal(w.samples, v / s) and (w.rate, w.bits, w.channels) == (R, bits, ch)
    assert w.root == 61 and w.cents == pytest.approx(-12.5, abs=1e-4) and w.loops == [(10, 200, "forward")]


def test_float_and_nan(tmp_path):
    x = np.array([0, .5, np.nan, np.inf, -1.5], "<f4")
    b = b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 3, 1, R, R * 4, 4, 32) + b"data" + struct.pack("<I", 20) + x.tobytes()
    w = read_wav(b"RIFF" + struct.pack("<I", len(b)) + b)
    assert w.samples[:, 0].tolist() == [0, .5, 0, 0, -1.5] and "2 invalid" in w.warnings[0]
    with pytest.raises(WavError): write_wav(tmp_path / "n.wav", x, R)
    assert not list(tmp_path.iterdir())


def test_malformed_wavs_never_crash(tmp_path):
    write_wav(tmp_path / "a.wav", np.zeros(500), R, 24, root=60, loops=[(1, 90, "forward")]); good = (tmp_path / "a.wav").read_bytes()
    rng = np.random.default_rng(2)
    for n in range(0, len(good), 7):
        try: read_wav(good[:n])
        except WavError: pass
    for _ in range(1500):
        b = bytearray(good)
        for i in rng.integers(0, 60, 3): b[i] = rng.integers(0, 256)
        try: w = read_wav(b); assert np.isfinite(w.samples).all()
        except WavError: pass
    for junk in (b"", b"RIFF", b"OggS" + b"\0" * 99): pytest.raises(WavError, read_wav, junk)


def test_quantizer_saturates():
    v, c = quantize([2, -2, 0, 1], 16); assert v.tolist() == [32767, -32768, 0, 32767] and c == 3


# ---------- pitch (gate G1: >=95% correct roots, median error <=5 cents)
def test_pitch_gate_c1_to_c7():
    err, ok, n = [], 0, 0
    for rate in (32000, 44100, 96000):
        for m in range(24, 97, 4):
            for det in (-30, 0, 22):
                for x in (tones.saw(hz(m), .8, rate, 25, det), .5 * np.sin(2 * np.pi * hz(m) * 2 ** (det / 1200) * np.arange(int(.8 * rate)) / rate)):
                    p = pitch(tones.fade(x, rate), rate); n += 1; ok += p["pitched"] and p["midi"] == m
                    if p["f0"]: err.append(abs(1200 * np.log2(p["f0"] / hz(m)) - det))
    print("correct", ok / n, "median cents", np.median(err), "max", max(err))
    assert ok / n >= .95 and np.median(err) <= 5


def test_pitch_vibrato_noise_silence():
    p = pitch(tones.saw(hz(60), 2, R, vib=35), R); assert p["pitched"] and p["midi"] == 60 and abs(p["cents"]) < 15
    rng = np.random.default_rng(3)
    assert not pitch(rng.normal(0, .2, R), R)["pitched"]
    assert not pitch(np.zeros(R), R)["pitched"] and analyze(np.zeros((R, 1)), R)["levels"]["silent"]
    d = tones.demo()
    for k in ("Demo Kick", "Demo Snare", "Demo Hat"): assert not analyze(d[k][0][:, None], R)["pitch"]["pitched"], k
    x = tones.saw(hz(50), 1, R); assert pitch(np.stack([x, -x], 1), R)["midi"] == 50   # opposite-polarity stereo


# ---------- loops
def test_smart_loop_on_demo_sounds():
    for name, (x, root) in tones.demo().items():
        a = analyze(x[:, None], R); f0 = a["pitch"]["f0"] if a["pitch"]["pitched"] else None
        L = smartloop.find(x[:, None], R, a["kind"]["kind"], f0)
        if root is None: assert a["kind"]["kind"] == "drum" and L == []; continue
        assert L and L[0].score >= L[-1].score or L[0].passed
        assert all(0 < l.start < l.end <= len(x) for l in L)
    x = tones.demo()["Demo Organ C3"][0]; l = smartloop.find(x[:, None], R, "organ", hz(48))[0]
    assert l.passed and l.crossfade == 0 and l.metrics["corr"] > .98 and abs(l.metrics["cents"]) <= 5


def test_short_loop_on_a_decay_is_not_passed():
    x = tones.demo()["Demo Bass E1"][0]      # falls ~19 dB/s, so even 4 cycles audibly pump
    assert not any(l.passed for l in smartloop.find(x[:, None], R, "bass", hz(28)))


def test_smart_loop_rejects_a_bad_loop_and_finds_single_cycle():
    x = tones.saw(200, 1, 32000)[:, None]
    assert smartloop.measure(x, 32000, 8000, 8000 + 160 * 20, 160).passed
    assert not smartloop.measure(x, 32000, 8000, 8000 + 160 * 20 + 70, 160).passed
    one = tones.saw(200, .005, 32000, 20)[:, None]; assert len(one) == 160
    two = np.tile(one, (3, 1)); L = smartloop.find(two, 32000, "single_cycle", 200.0)
    assert L[0].passed and (L[0].end - L[0].start) % 160 == 0
    assert smartloop.find(np.zeros((9000, 1)), 32000, "strings", 100) == []


@pytest.mark.parametrize("style", STYLES)
def test_bake_matches_live_playback(style):
    x = np.random.default_rng(4).normal(size=(500, 2)); ls, le = 120, 333; N = 3000
    live = frame_map(np.arange(N), style, 500, ls, le); y = np.vstack([x, [[0, 0]]])[live]
    b, loop = bake_forward(x, style, ls, le)
    m = frame_map(np.arange(N), "oneshot" if loop is None else "forward", len(b), *(loop or (0, 0)))
    assert np.array_equal(np.vstack([b, [[0, 0]]])[m], y)


# ---------- rendering
def test_bypass_is_bit_identical():
    x = np.random.default_rng(5).normal(size=(1000, 2)); assert np.array_equal(render(x, R, Recipe()), x)


@pytest.mark.parametrize("src,dst", [(44100, 32000), (48000, 32000), (96000, 32000), (44100, 22050), (32000, 48000)])
def test_resampler_stopband_and_passband(src, dst):
    t = np.arange(src) / src; nyq = min(src, dst) / 2; mid = slice(dst // 4, 3 * dst // 4)
    for f in (100, .5 * nyq, .88 * nyq):
        y = resample(np.sin(2 * np.pi * f * t)[:, None], src, dst)[mid, 0]
        ref = np.sin(2 * np.pi * f * np.arange(dst) / dst)[mid]; assert np.abs(y - ref).max() < 1e-3
    if dst < src:
        for f in np.linspace(nyq * 1.001, src / 2 * .99, 12):
            y = resample(np.sin(2 * np.pi * f * t)[:, None], src, dst)[mid, 0]
            assert 20 * np.log10(np.sqrt((y ** 2).mean()) / .7071 + 1e-12) < -90


def test_carry_loop_follows_trim_and_rate():
    o = Recipe(loop_style="forward", loop_start=10000, loop_end=20000); n = Recipe(**{**o.to_dict(), "trim_start": 4410, "rate": 32000})
    carry_loop(o, n, 44100, R); assert abs(n.loop_start - (10000 - 4410) * 32000 / R) <= 1 and abs(n.loop_end - (20000 - 4410) * 32000 / R) <= 1
    assert rendered_frames(n, 44100, R) == len(render(np.zeros((44100, 1)), R, n))


# ---------- project
@pytest.fixture
def proj(tmp_path):
    p = Project.create(tmp_path / "My Sounds.holley"); src = tmp_path / "src"; src.mkdir()
    for n, (x, root) in tones.demo().items(): write_wav(src / f"{n}.wav", x, R, 24)
    for f in sorted(src.iterdir()): p.import_wav(f)
    return p


def named(p, n): return next(a for a in p.assets.values() if n in a.name)


def test_project_reopen_and_original_untouched(proj, tmp_path):
    src = tmp_path / "src" / "Demo Pad C4.wav"; h = sha256(src); a = named(proj, "Pad")
    assert a.sha256 == h == sha256(proj.path(a)) and a.recipe.root == 60
    a.recipe = Recipe(trim_start=100, gain_db=-3, rate=32000, loop_style="forward", loop_start=30000, loop_end=60000)
    y = proj.processed(a).copy(); proj.save(); q = Project.open(proj.folder); b = q.assets[a.id]
    assert b == a and np.array_equal(q.processed(b), y) and q.verify() == [] and sha256(src) == h
    moved = tmp_path / "moved.holley"; shutil.copytree(proj.folder, moved); assert Project.open(moved).verify() == []


def test_damaged_project_is_reported(proj):
    f = proj.folder / "project.json"; d = json.loads(f.read_text()) if f.exists() else {}
    proj.save(); d = json.loads(f.read_text())
    for mutate in (lambda d: d["assets"][0].update(sha256="../../evil"), lambda d: d["assets"][0]["recipe"].update(loop_end=10**9),
                   lambda d: d.update(schema=99), lambda d: d.pop("assets")):
        e = json.loads(json.dumps(d)); mutate(e); f.write_text(json.dumps(e)); pytest.raises(ProjectError, Project.open, proj.folder)
    f.write_text("{oops"); pytest.raises(ProjectError, Project.open, proj.folder)


def test_sfz_export_is_portable_and_reimports(proj, tmp_path):
    ids = [a.id for a in proj.assets.values() if a.recipe.pitched]
    for i in ids:
        a = proj.assets[i]; a.recipe.rate = 32000; a.recipe.channels = "average"; L = proj.find_loops(a); assert L, a.name
        a.recipe.loop_start, a.recipe.loop_end, a.recipe.loop_style = L[0].start, L[0].end, "pingpong" if "Pad" in a.name else "forward"
    ins = Instrument("i", "Demo: Set/1", proj.auto_map(ids)); assert proj.map_problems(ins) == []
    assert ins.zones[0].lo == 0 and ins.zones[-1].hi == 127
    out = proj.export_sfz(ins, tmp_path / "out"); new = tmp_path / "elsewhere"; shutil.move(out, new)
    regs, warn = sfz.parse_sfz(next(new.glob("*.sfz"))); assert len(regs) == len(ids) and not warn
    for g, z in zip(regs, ins.zones):
        w = read_wav(g["path"]); a = proj.assets[z.asset]
        assert (g["lo"], g["hi"], g["root"]) == (z.lo, z.hi, a.recipe.root) and w.loops[0][:2] == g["loop"]
        assert (w.rate, w.channels, w.bits) == (32000, 1, 24)
    man = json.loads(next(new.glob("*.manifest.json")).read_text())
    for r in man["files"]: assert sha256(new / r["file"]) == r["sha256"]
    q = Project.create(tmp_path / "q.holley"); ins2, _ = q.import_sfz(next(new.glob("*.sfz")))
    assert [(z.lo, z.hi) for z in ins2.zones] == [(z.lo, z.hi) for z in ins.zones]
    pytest.raises(ProjectError, proj.export_sfz, Instrument("x", "e", []), tmp_path)


def test_export_repeatable(proj, tmp_path):
    a = named(proj, "Keys"); a.recipe.rate = 32000
    h = [proj.export_wav(a, tmp_path / f"{i}.wav")["sha256"] for i in "ab"]; assert h[0] == h[1]


def test_drum_map_and_overlap(proj):
    d = [a.id for a in proj.assets.values() if not a.recipe.pitched]; z = proj.auto_map(d, True)
    assert {proj.assets[q.asset].name: q.lo for q in z} == {"Demo Kick": 36, "Demo Snare": 38, "Demo Hat": 42}
    i = Instrument("x", "x", [Zone(d[0], 0, 60), Zone(d[1], 60, 70), Zone(d[2], 80, 90)]); m = " ".join(proj.map_problems(i))
    assert "overlap" in m and "71-79" in m


def test_sfz_parser_edges(tmp_path):
    (tmp_path / "a.sfz").write_text("/* c */ <control> default_path=s\\\n<global> lovel=1 <group> hikey=c4 ampeg_release=1\n"
        "<region> sample=My Sound 1.wav lokey=c3 pitch_keycenter=b3 // x\n<region>sample=*sine\n<region> sample=k.wav key=zz")
    r, w = sfz.parse_sfz(tmp_path / "a.sfz"); assert len(r) == 1 and r[0]["path"].name == "My Sound 1.wav" and r[0]["path"].parent.name == "s"
    assert (r[0]["lo"], r[0]["hi"], r[0]["root"]) == (48, 60, 59) and len(w) == 3
    assert safe_name("CON") == "_CON" and "/" not in safe_name("a/b:c")


# ---------- engine
def snd(style="forward", **k): return Sound.make(.5 * np.sin(2 * np.pi * 220 * np.arange(32000) / 32000)[:, None], 32000, 57, style, 16000, 16000 + 3200, **k)


def test_engine_pitch_loop_release_panic():
    e = Engine(48000); e.volume = 1; e.set_zones([(0, 127, 1, 127, snd())]); e.on(69, 127)
    y = np.concatenate([e.render(512) for _ in range(300)])       # 3.2 s, longer than the file: it must loop
    p = pitch(y[4800:], 48000); assert abs(p["f0"] - 440) < .5 and np.abs(np.diff(y[:, 0])).max() < .035
    e.off(69); [e.render(512) for _ in range(20)]; assert e.active == 0
    for n in range(40): e.on(40 + n)
    e.render(512); assert e.active == 32; e.panic(); e.render(512); assert e.active == 0


def test_engine_pedal_sources_and_drum_hold():
    e = Engine(48000); e.set_zones([(0, 127, 1, 127, snd())]); e.sustain(True); e.on(60); e.render(64); e.off(60)
    [e.render(512) for _ in range(40)]; assert e.active == 1; e.sustain(False); [e.render(512) for _ in range(20)]; assert e.active == 0
    m = MidiIn(e); m.handle([0x90, 60, 100]); e.on(64); e.render(64); e.release_source("ui"); [e.render(512) for _ in range(10)]
    assert e.active == 1 and e.voices[0].note == 60; m.handle([0x90, 60, 0]); [e.render(512) for _ in range(20)]; assert e.active == 0
    e.set_zones([(36, 36, 1, 127, snd("oneshot", hold=True, track=False))]); e.on(36); e.render(64); e.off(36); [e.render(512) for _ in range(20)]
    assert e.active == 1; [e.render(512) for _ in range(90)]; assert e.active == 0


def test_engine_all_styles_all_notes_finite():
    e = Engine(44100)
    for st in STYLES:
        e.set_zones([(0, 127, 1, 127, snd(st))])
        for n in (0, 60, 127):
            e.on(n); [e.render(256) for _ in range(8)]; e.off(n)
            assert all(np.isfinite(e.render(256)).all() for _ in range(30)) and not e.error


def test_sustain_release_plays_the_tail():
    e = Engine(32000); e.set_zones([(0, 127, 1, 127, snd("sustain_release"))]); e.on(57)
    for _ in range(200): e.render(256)
    assert 15990 < e.cursor < 19200; e.off(57); [e.render(256) for _ in range(20)]; assert e.active == 1 and e.cursor > 19200


def test_crossfade_has_no_click_at_seam_or_after_loop():
    from holley.loopstyles import crossfade_loop
    x = np.sin(2 * np.pi * 100.37 * np.arange(32000) / 32000)[:, None]; y = crossfade_loop(x, 9000, 20123, 800)
    top = np.abs(np.diff(x[:, 0])).max() * 1.15
    assert np.abs(np.diff(y[:, 0])).max() < top and abs(y[9000, 0] - y[20122, 0]) < top
    assert np.array_equal(y[:19323], x[:19323]) and np.array_equal(y[20923:], x[20923:])


def test_level_metrics():
    x = np.zeros((1000, 1)); x[3] = 1; assert levels(x, R)["clipped"] == 1
    assert publish_audio(np.zeros((9, 1)), Recipe())[1] is None and FORWARD_LIKE.isdisjoint(ONESHOT)
