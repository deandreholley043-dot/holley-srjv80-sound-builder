import json, os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from dataclasses import replace
import numpy as np, pytest
from holley import fx
from holley.fx import filters as F, color, level
from holley.analysis import pitch
from holley.recipe import Recipe, out_rate, render, rendered_frames, carry_loop, resample
from holley.project import Project
from holley.wavio import write_wav
from holley.card import build as cardbuild, Options
from tests.test_ui import ui, pick

R = 32000; S = fx.new_slot; db = lambda v: 20 * np.log10(max(float(v), 1e-12)); rms = lambda x: float(np.sqrt(np.mean(np.square(x))))
t = np.arange(4 * R) / R
sine = lambda f, a=.5, n=4 * R: (a * np.sin(2 * np.pi * f * t[:n]))[:, None]
saw = sum(np.sin(2 * np.pi * 220 * k * t) / k for k in range(1, 30))[:, None] * .3
run = lambda x, s, r=R: fx.run_slot(x, r, s)
at = lambda q, y, f: float(np.interp(f, q, y))
FOUR = ("cem3320", "cem3328", "cem3372", "cem3396")


def harmonics(y, f=220):
    y = y[R:3 * R, 0]; s = np.abs(np.fft.rfft(y * np.blackman(len(y)))); h = [s[2 * f * n - 4:2 * f * n + 5].max() for n in range(1, 9)]; return 100 * np.sqrt(sum(v * v for v in h[1:])) / h[0], h


def test_catalog_is_complete_and_dry():
    assert len(fx.THE_27) == 27 and len(set(fx.THE_27)) == 27 and len([f for f in fx.LIST if f.group == "curtis"]) == 5 and {f.group for f in fx.LIST} == set(fx.GROUPS)
    assert not any(w in (f.key + f.name).lower() for f in fx.LIST for w in ("chorus", "reverb", "delay", "echo", "flanger"))
    assert len(fx.presets()) == 15 and all(len(p["slots"]) <= 8 for p in fx.presets().values())


def test_bypass_is_exact():
    off = fx.rack(S("tube", on=False), S("bit8", mix=0)); alloff = {**fx.rack(S("tube")), "on": False}
    for d in ({}, off, alloff, fx.rack(), fx.rack(eq=fx.new_eq("three"))):
        y = fx.apply(saw, R, d); assert np.array_equal(y, saw)
    a = render(saw, R, Recipe()); assert np.array_equal(a, render(saw, R, Recipe(fx=off))) and Recipe(fx=off).key("x") == Recipe().key("x") != Recipe(fx=fx.rack(S("tube"))).key("x")


@pytest.mark.parametrize("key", list(fx.ALL))
def test_every_effect_is_safe_repeatable_and_does_something(key):
    r = np.random.default_rng(1); s = S(key); bad = dict(silence=np.zeros((500, 1)), one=np.full((1, 1), .5), short=r.normal(size=(37, 2)), square=np.sign(sine(80, 1, 6000)), dc=np.ones((3000, 1)))
    for x in bad.values():
        for rate in (8000, 32000, 96000): y = run(x, s, rate); assert np.isfinite(y).all() and y.shape == x.shape
    x = np.concatenate([saw, .6 * np.roll(saw, 50, 0)], 1)[:R]; s["p"].update({"shifter": dict(semi=2.0), "midside": dict(side=3.0), "jdspec": dict(b3=6.0), "limiter": dict(push=12.0), "gate": dict(threshold=0.0), "expander": dict(threshold=0.0)}.get(key, {})); y = run(x, s); assert np.array_equal(y, run(x, s)) and not np.array_equal(y, x)


@pytest.mark.parametrize("key", list(fx.ALL))
def test_extreme_settings_stay_finite(key):
    x = np.concatenate([sine(110, 1, 3000), np.zeros((500, 1))])
    for pick_ in (0, 1):
        s = S(key); s["p"] = {c.key: c.choices[-1 if pick_ else 0][0] if c.choices else (c.hi if pick_ else c.lo) for c in fx.ALL[key].params}; s["p"].update({k: v for k, v in dict(sound="driven", osc="on").items() if k in s["p"]})
        y = run(x, s); assert np.isfinite(y).all() and np.abs(y).max() < 2000
        if fx.ALL[key].group == "curtis" and key != "cem3350": assert np.abs(y).max() < 40


# ---------------------------------------------------------------- Curtis-derived filters
@pytest.mark.parametrize("fc", [100, 1000, 4000, 10000])
def test_cutoff_is_where_it_says_and_slope_is_24_db(fc):
    for k in FOUR:
        for res in (0, 40, 80): q, y = fx.response([S(k, cutoff=fc, res=res)], None, 96000, 1 << 16); assert abs(at(q, y, fc) - at(q, y, max(3, fc / 40)) + 3.01) < .1
        if fc <= 100: q, y = fx.response([S(k, cutoff=fc, res=40)], None, 96000, 1 << 16); assert -25.5 < at(q, y, fc * 16) - at(q, y, fc * 8) < -23


def test_each_model_handles_the_low_end_differently():
    low = {k: fx.response([S(k, cutoff=2000, res=100, **({"comp": c} if c is not None else {}))], None, R)[1][2] for k, c in (("cem3320", None), ("cem3372", None), ("cem3396", None), ("cem3328", 0))}
    assert low["cem3320"] < -13 and low["cem3328"] < -13 and -1 < low["cem3372"] < 0 and -6.5 < low["cem3396"] < -5.5
    assert abs(fx.response([S("cem3328", cutoff=2000, res=100, comp=100)], None, R)[1][2]) < .01


def test_resonance_peak_grows_and_clean_never_oscillates():
    for k in FOUR:
        pk = [max(fx.response([S(k, cutoff=2000, res=r)], None, R)[1]) for r in (30, 60, 90)]; assert pk[0] < pk[1] < pk[2]
        x = np.zeros((2 * R, 1)); x[0] = .5; y = run(x, S(k, cutoff=2000, res=100)); assert np.abs(y[-2000:]).max() < 1e-6


@pytest.mark.parametrize("mode", ["lp", "hp", "bp", "ap"])
def test_sample_by_sample_solver_matches_the_exact_filter(mode):
    x = np.random.default_rng(2).normal(size=(4000, 1)) * .1
    for res in (0, 50, 95):
        for fc in (60, 2000, 12000):
            a = F.curtis(x, R, "cem3320", S("cem3320", mode=mode, cutoff=fc, res=res)["p"])[:, 0]; r = F.feedback("cem3320", res, False); g = F.pole_gain(mode, r, fc, R)
            for sat, fb in ((0, True), (1e-3, True), (1e-3, False)): assert np.abs(F._four_loop(x[:, 0], g, mode, r, 0, sat, fb) - a).max() < 1e-4 * np.abs(a).max()


def test_other_responses_of_the_3320_type():
    q, y = fx.response([S("cem3320", mode="hp", cutoff=1000, res=0)], None, 96000, 1 << 16); assert abs(at(q, y, 1000) + 3.01) < .1 and -25 < at(q, y, 60) - at(q, y, 120) < -22
    q, y = fx.response([S("cem3320", mode="bp", cutoff=1000, res=30)], None, 96000, 1 << 16); assert abs(q[np.argmax(y)] - 1000) < 10 and -13.5 < at(q, y, 16000) - at(q, y, 8000) < -11
    s = S("cem3320", mode="ap", cutoff=1000, res=0); q, y = fx.response([s], None, R); assert np.abs(y[2:-2]).max() < .01
    s["mix"] = 50.; q, y = fx.response([s], None, R, 1 << 16); assert y[2:-2].min() < -30


def test_dual_filter():
    q, y = fx.response([S("cem3350", cutoff=1000, q=8, level="pass")], None, 96000, 1 << 16); assert abs(at(q, y, 20)) < .1 and abs(y.max() - db(8)) < .2 and -13 < at(q, y, 8000) - at(q, y, 4000) < -11.5
    assert abs(fx.response([S("cem3350", cutoff=1000, q=8, level="peak")], None, 96000, 1 << 16)[1].max()) < .2
    x = np.random.default_rng(2).normal(size=(4000, 1)) * .1
    for m in ("lp", "hp", "bp"): p = S("cem3350", mode=m, cutoff=900, q=3)["p"]; a = F.curtis(x, R, "cem3350", p); b = F._svf_loop(x[:, 0], np.full(4000, np.tan(np.pi * 900 / R)), m, 3) * F.curtis(x, R, "cem3350", p)[50, 0] / F._svf_loop(x[:, 0], np.full(4000, np.tan(np.pi * 900 / R)), m, 3)[50]; assert np.abs(a[:, 0] - b).max() < 1e-9


def test_driven_distortion_matches_the_design_targets():
    d, h = harmonics(run(sine(220), S("cem3320", sound="driven", res=0))); assert .05 < d < .2 and h[1] > 20 * h[2]         # clean, mostly second harmonic
    for k in ("cem3372", "cem3396"): d, h = harmonics(run(sine(220), S(k, sound="driven", res=0))); assert .8 < d < 1.2 and h[2] > 20 * h[1]
    a, b = (harmonics(run(sine(220), S("cem3372", sound="driven", res=0, drive=v)))[0] for v in (0, 12)); assert b > 5 * a
    assert harmonics(run(sine(220), S("cem3372", res=0)))[0] < 1e-4


def test_self_oscillation_is_bounded_and_in_tune():
    x = np.concatenate([sine(220, .3, 2000), np.zeros((2 * R, 1))]); y = run(x, S("cem3372", cutoff=1000, res=100, sound="driven", osc="on"))[-R:, 0]; assert .02 < np.abs(y).max() < 1
    f = np.argmax(np.abs(np.fft.rfft(y * np.hanning(R)))); assert abs(f - 1000 / F.corner(1.08)) < 15
    assert np.abs(run(x, S("cem3372", cutoff=1000, res=100, sound="driven"))[-2000:]).max() < 1e-3


def test_movement_starts_the_same_every_time():
    x = np.random.default_rng(1).normal(size=(3 * R, 1)) * .1; hi = lambda y: rms(np.diff(y[:, 0])) / rms(y)
    y = run(x, S("cem3372", cutoff=300, mod="sweep", depth=4, up_ms=1000)); p = [hi(y[i * R // 2:(i + 1) * R // 2]) for i in range(6)]; assert p[0] < p[1] < p[2] and abs(p[4] - p[5]) < .05
    y = run(x, S("cem3372", cutoff=300, mod="sweep", depth=4, up_ms=500, down_ms=500)); p = [hi(y[i * R // 2:(i + 1) * R // 2]) for i in range(6)]; assert p[5] < .3 * p[1]
    z = S("cem3350", mod="lfo", rate=2, depth=1); assert np.array_equal(run(x, z), run(x, z))


# ---------------------------------------------------------------- equalizer and plain filters
def test_equalizer_types():
    e = fx.new_eq("graphic"); e["graphic"][5] = 6.; e["graphic"][8] = -9.; q, y = fx.response([], e, 48000, 1 << 16); assert abs(at(q, y, 1000) - 6) < .3 and abs(at(q, y, 8000) + 9) < .3 and abs(at(q, y, 60)) < .1
    assert len(F.eq_sections({**e, "graphic": [3.] * 10}, 32000)) == 9 and len(F.eq_sections({**e, "graphic": [3.] * 10}, 48000)) == 10          # 16 kHz does not fit in 32 kHz audio
    e = fx.new_eq("three", three=[6., 0., -6.]); q, y = fx.response([], e, 48000, 1 << 16); assert abs(at(q, y, 25) - 6) < .3 and abs(at(q, y, 20000) + 6) < .4
    e = fx.new_eq("para"); e["para"][0].update(on=True, type="bell", f=700., g=12., q=4.); q, y = fx.response([], e, 48000, 1 << 16); assert abs(y.max() - 12) < .05 and abs(q[np.argmax(y)] - 700) < 5
    e["para"][0].update(type="lp", q=.7071); assert abs(at(*fx.response([], e, 48000, 1 << 16), 700) + 3.01) < .1


def test_plain_filters():
    for sl, d in (("12", 12), ("24", 24), ("48", 48)): q, y = fx.response([S("lowpass", freq=500, slope=sl, q=.7071)], None, 96000, 1 << 16); assert abs(at(q, y, 500) + 3.01) < .1 and abs(at(q, y, 4000) - at(q, y, 2000) + d) < 1.2
    q, y = fx.response([S("notch", freq=1000)], None, 48000, 48000); assert at(q, y, 1000) < -60
    y = run(sine(220) + .2, S("lowcut", freq=10)); assert abs(y[R:].mean()) < 1e-4 and abs(rms(y[R:]) / rms(sine(220)) - 1) < .01


# ---------------------------------------------------------------- digital
def test_quantizer():
    x = np.linspace(-1.5, 1.5, 100001)
    for b in (4, 8, 12): y = color.quantize(x, b); n = 2 ** (b - 1); assert len(np.unique(y)) == 2 ** b and y.min() == -1 and y.max() == 1 - 1 / n and np.abs(y - x)[np.abs(x) < 1 - 1 / n].max() <= .5 / n + 1e-9
    for b in (8, 12): x = sine(997.13, .999); assert abs(db(rms(x) / rms(color.quantize(x, b) - x)) - 6.02 * b - 1.76) < 1
    x = sine(997.13, .9); a = color.quantize(x, 8, "tpdf", 5); assert np.array_equal(a, color.quantize(x, 8, "tpdf", 5)) and not np.array_equal(a, color.quantize(x, 8, "tpdf", 6)) and abs(db(rms(x) / rms(a - x)) - (49.92 - 4.77 - .9)) < .6


def test_clean_clock_removes_what_it_cannot_carry():
    for f, r in ((9000, 32000), (9000, 44100), (14000, 44100)):
        x = (.5 * np.sin(2 * np.pi * f * np.arange(3 * r) / r))[:, None]; y = run(x, S("reducer", factor=r / 16000), r)[r:2 * r]; assert db(rms(y) / rms(x)) < -90
        assert db(rms(run(x, S("reducer", factor=r / 16000, alias="creative"), r)[r:2 * r]) / rms(x)) > -3
    y = run(sine(1000), S("bit12", bits=16, clock=16000, dither="off")); assert db(rms((y - sine(1000))[R:3 * R]) / rms(sine(1000))) < -90        # and stays in step with the dry sound


# ---------------------------------------------------------------- analog, dynamics, stereo, pitch
def test_analog_colors():
    for k in ("tape", "tube", "softclip", "overdrive"):
        y = run(sine(220), S(k)); d, h = harmonics(y); assert d > 1 and abs(np.abs(y).max() - .5) < 1e-6 and abs(y[R:].mean()) < 2e-3
        assert harmonics(run(sine(220), S(k, drive=24)))[0] > d
    a, b = harmonics(run(sine(220), S("tube")))[1], harmonics(run(sine(220), S("tape", bias=0)))[1]; assert a[1] > 20 * b[1]
    y = run(sine(5000), S("tube", drive=18))[:, 0]; s = np.abs(np.fft.rfft(y * np.blackman(len(y)))); q = np.arange(len(s)) * R / len(y); keep = np.min([np.abs(q - 5000 * n) for n in range(5)], 0) > 60; assert db(s[keep].max() / s.max()) < -70


def test_compressor_and_limiter():
    for L in (-30, -6, 0): y = run(sine(1000, 10 ** (L / 20)), S("compressor", attack=.1, release=2000, knee=0, ratio=4)); assert abs(db(np.abs(y[-R:]).max()) - (L if L < -18 else -18 + (L + 18) / 4)) < .3
    x = np.random.default_rng(0).normal(size=(R, 2)) * .4; y = run(x, S("limiter", push=18, ceiling=-3)); assert np.abs(y).max() <= 10 ** (-3 / 20) + 1e-9 and db(np.abs(resample(y, R, 4 * R)).max()) < -2.6
    assert np.array_equal(run(x * .1, S("limiter", ceiling=0)), x * .1)


def test_gate_expander_transient():
    x = np.concatenate([sine(300, .5, 8000), sine(300, .0005, 24000)]); y = run(x, S("gate", threshold=-40, hold=20, release=30)); assert np.allclose(y[1000:7900], x[1000:7900], atol=2e-3) and db(rms(y[-8000:]) / rms(x[-8000:])) < -70
    assert -31 < db(rms(run(x, S("expander", threshold=-40))[-8000:]) / rms(x[-8000:])) < -15
    d = sine(200, .8, R) * np.exp(-t[:R] * 6)[:, None]; g = lambda y, a, b: db(rms(y[a:b]) / rms(d[a:b]))
    for v in (6, -6): y = run(d, S("transient", attack=v)); assert abs(g(y, 0, 800) - v) < 1 and abs(g(y, 20000, 24000)) < .3; y = run(d, S("transient", attack=0, sustain=v)); assert abs(g(y, 0, 300)) < .5 and abs(g(y, 16000, 24000) - v) < 1


def test_stereo_keeps_the_mono_sum():
    x = np.concatenate([saw, np.roll(saw, 40, 0)], 1)
    for s in (S("widen", width=200), S("narrow", width=0), S("midside", side=-24)): assert np.allclose(run(x, s).sum(1), x.sum(1))
    assert np.array_equal(run(saw, S("widen")), saw) and np.allclose(*run(x, S("narrow", width=0)).T)


def test_pitch_effects():
    for s in (-12, -5, 3, 12): y = run(saw, S("shifter", semi=s)); f = pitch(y[R:3 * R], R)["f0"]; assert len(y) == len(saw) and abs(1200 * np.log2(f / 220 / 2 ** (s / 12))) < 1 and abs(db(rms(y[R:3 * R]) / rms(saw))) < .5
    y = run(saw, S("shifter", semi=12, length="tape")); assert len(y) == len(saw) // 2 and abs(pitch(y, R)["f0"] - 440) < .2
    x = np.zeros((R, 1)); x[8000:8400, 0] = np.random.default_rng(3).normal(size=400) * np.exp(-np.arange(400) / 60); y = np.abs(run(x, S("shifter", semi=5, material="hits"))[:, 0]); assert abs(int(np.argmax(y)) - 8000) < 64 and db(y[:7900].max() / y.max()) < -20
    s = np.abs(np.fft.rfft(run(saw, S("octave", down=-6))[R:3 * R, 0])); assert s[218:223].max() > .3 * s[438:443].max()


# ---------------------------------------------------------------- JD-990 style
def test_seven_distortion_steps_rise_in_order():
    for drive in (20, 50, 80):
        y = [run(sine(220), S("jddist", type=str(i), drive=drive)) for i in range(1, 8)]
        from holley.fx import jd
        edge = [harmonics(jd.curve(S("jddist", type=str(i), drive=drive)["p"])(sine(220)))[0] for i in range(1, 8)]; assert all(a < b for a, b in zip(edge, edge[1:])), edge
        assert all(abs(np.abs(v).max() - .5) < 1e-6 and abs(v[R:].mean()) < 5e-3 for v in y)
    for i in "1234567": a, b = (harmonics(jd.curve(S("jddist", type=i, drive=d)["p"])(sine(220)))[0] for d in (0, 100)); assert b > 1.2 * a
    assert abs(np.abs(run(sine(220), S("jddist", level=50))).max() - .25) < 1e-6 and not run(sine(220), S("jddist", level=0)).any()


def test_distortion_tones_fit_their_descriptions():
    x = np.random.default_rng(4).normal(size=(4 * R, 1)) * .1; q = np.fft.rfftfreq(len(x), 1 / R)
    def tone(i): s = np.abs(np.fft.rfft(run(x, S("jddist", type=str(i)))[:, 0])) ** 2; b = lambda a, c: db(np.sqrt(s[(q > a) & (q < c)].mean())); return b(60, 200) - b(500, 1000), b(4000, 9000) - b(500, 1000)
    T = {i: tone(i) for i in range(1, 8)}; assert T[1][1] < T[2][1] < T[3][1] and T[4][1] < T[5][1] and T[3][1] > 0 and T[5][1] > 0         # 1 and 4 dark, 3 and 5 bright
    assert all(T[i][0] > 2 and T[i][1] > 2 for i in (6, 7))                          # boosted lows and highs


def test_spectrum_bands_and_width():
    for i, f in enumerate((250, 500, 1000, 2000, 4000, 8000), 1):
        for g in (15, -15): q, y = fx.response([S("jdspec", **{f"b{i}": g})], None, 48000, 1 << 16); assert abs(at(q, y, f) - g) < .05
    w = []
    for k in range(1, 6): q, y = fx.response([S("jdspec", b3=12, width=k)], None, 48000, 1 << 16); w.append((y > 6).sum())
    assert all(a > b for a, b in zip(w, w[1:])) and run(saw, S("jdspec")) is saw


def test_enhancer_makes_overtones_that_were_not_there():
    x = sine(1500, .3); h = lambda y: np.abs(np.fft.rfft(y[R:3 * R, 0] * np.hanning(2 * R)))[[6000 * k // 2 for k in (2, 3)]]; assert (h(run(x, S("jdenh"))) > 100 * h(x)).all()
    sh = lambda y: rms(np.diff(y[:, 0])) / rms(y); a, b, c = (sh(run(saw, S("jdenh", sens=50, mix=m))) for m in (0, 40, 100)); assert a < b < c and run(saw, S("jdenh", sens=0)) is saw and np.abs(run(saw, S("jdenh", mix=100))).max() <= np.abs(saw).max() + 1e-9


def test_phaser_notches_resonance_and_movement():
    for res in (0, 60): q, y = fx.response([S("jdphase", manual=1000, res=res)], None, 48000, 1 << 16); assert at(q, y, 414.2) < -30 and at(q, y, 2414.2) < -30 and abs(at(q, y, 1000)) < .05 and y.max() < .01
    a, b = (np.mean(fx.response([S("jdphase", res=r)], None, 48000)[1] < -6) for r in (0, 90)); assert b > a                 # resonance leaves narrower peaks
    assert run(saw, S("jdphase", pmix=0)) is saw and np.abs(run(saw, S("jdphase", res=100))).max() < 2 * np.abs(saw).max()
    x = np.tile(np.random.default_rng(1).normal(size=(R, 1)) * .1, (4, 1)); y = run(x, S("jdphase", rate=1, depth=80)); assert np.abs(y[2 * R:3 * R] - y[R:2 * R]).max() < 1e-6 and np.abs(run(x, S("jdphase", rate=1.5, depth=80))[2 * R:3 * R] - y[R:2 * R]).max() > .01          # whole turns repeat exactly


def test_repeating_movement_is_matched_to_the_loop(proj):
    a = next(iter(proj.assets.values())); r = a.recipe; L = proj.find_loops(a); r.loop_style, r.loop_start, r.loop_end = "forward", L[0].start, L[0].end; sec = (r.loop_end - r.loop_start) / R
    for s in (S("jdphase", rate=1.37 / sec if sec > 1 else 1.37, depth=70), S("cem3372", mod="lfo", rate=1.37, depth=1.5)):
        d = fx.rack(s); assert fx.turns(d); e = fx.fit_turns(d, sec); n = e["slots"][0]["p"]["rate"] * sec; assert abs(n - round(n)) < 1e-9 and n > .5 and fx.drift(e, r.loop_start / R, r.loop_end / R, .1) < .02
        assert "still moving" not in str(proj.check_loop(a, replace(r, fx=e)).failures)
    bad = fx.rack(S("jdphase", rate=max(.1, 1.5 / sec), depth=100)); assert "still moving" in str(proj.check_loop(a, replace(r, fx=bad)).failures) and not fx.turns(fx.rack(S("tube")))


def test_fuzz_does_not_alias():
    y = run(sine(3000), S("jddist", type="7", drive=100))[:, 0]; s = np.abs(np.fft.rfft(y * np.blackman(len(y)))); q = np.arange(len(s)) * R / len(y); keep = np.min([np.abs(q - 3000 * n) for n in range(7)], 0) > 60; assert db(s[keep].max() / s.max()) < -38


# ---------------------------------------------------------------- recipes, projects, cards
def test_bad_settings_are_refused_and_wild_ones_pulled_in():
    for d in (dict(slots=[dict(fx="reverb")]), dict(slots=[S("tube")] * 9), dict(slots=[dict(fx="tube", p=dict(drive=float("nan")))]), dict(slots=[dict(fx="cem3320", p=dict(mode="x"))]), dict(eq=dict(mode="odd")), dict(eq=dict(graphic=[0])), dict(slots=5), dict(slots=[7]), dict(eq=dict(para=[1] * 8)), dict(rooted="x")):
        with pytest.raises(ValueError): Recipe.from_dict(dict(fx=d))
    d = fx.clean(dict(slots=[dict(fx="tube", p=dict(drive=900))])); assert d["slots"][0]["p"]["drive"] == 36 and fx.clean(d) == d and fx.clean(json.loads(json.dumps(d))) == d and fx.clean(None) == {}


@pytest.fixture
def proj(tmp_path):
    p = Project.create(tmp_path / "p.holley"); write_wav(tmp_path / "Tone A3.wav", saw * .9, R, 24); p.import_wav(tmp_path / "Tone A3.wav"); return p


def test_order_matters_and_projects_remember_it(proj):
    a = next(iter(proj.assets.values())); o = proj.original(a).copy(); A, B = S("tube", drive=24), S("cem3320", cutoff=500); a.recipe.fx = fx.rack(A, B); x = proj.processed(a); y = proj.processed(a, replace(a.recipe, fx=fx.rack(B, A))); assert rms(x - y) > .01
    e = fx.new_eq("three", three=[12., 0, 0]); assert rms(fx.apply(saw, R, fx.rack(A, eq=e)) - fx.apply(saw, R, fx.rack(A, eq={**e, "post": True}))) > .01
    proj.save(); q = Project.open(proj.folder); b = next(iter(q.assets.values())); assert b.recipe == a.recipe and np.array_equal(q.processed(b), x) and np.array_equal(q.original(b), o) and q.verify() == []


def test_effects_reach_the_card_and_the_report(proj):
    a = next(iter(proj.assets.values())); from holley.project import Instrument
    L = proj.find_loops(a); a.recipe.loop_style, a.recipe.loop_start, a.recipe.loop_end = "forward", L[0].start, L[0].end; a.loop_state = "passed"; I = Instrument("i", "Tone", proj.auto_map([a.id])); proj.instruments["i"] = I
    r0, c0 = cardbuild(proj, opt=Options(date="2026-01-01")); a.recipe.fx = fx.rack(S("cem3372", cutoff=1500, res=30, sound="driven"), S("bit12")); assert proj.check_loop(a).passed; r1, c1 = cardbuild(proj, opt=Options(date="2026-01-01"))
    x, y = c0.decode(c0.samples[0]), c1.decode(c1.samples[0]); assert len(x) == len(y) and rms(np.diff(y)) < .7 * rms(np.diff(x)); assert r1["samples"][0]["effects"] == ["3372 type, full-bodied", "12-bit"] and not r0["samples"][0]["effects"] and r1["wav_only_effects"] == "none included"
    a.recipe.fx = fx.rack(S("shifter", semi=3)); r, _ = cardbuild(proj, opt=Options(date="2026-01-01")); assert not any("Tuning measured" in m["text"] for m in r["messages"]) and abs(r["samples"][0]["tuning_error_cents"] - 300) < 5


def test_tape_shift_carries_the_loop():
    old = Recipe(loop_style="forward", loop_start=20000, loop_end=60000); new = replace(old, fx=fx.rack(S("shifter", semi=12, length="tape"))); carry_loop(old, new, 4 * R, R)
    assert rendered_frames(new, 4 * R, R) == 2 * R == len(render(saw, R, new)) and abs(new.loop_start - 10000) <= 1 and abs(new.loop_end - 30000) <= 1


def test_a_sweep_must_be_over_before_the_loop_and_its_blend(proj):
    d = fx.rack(S("cem3372", cutoff=400, mod="sweep", depth=4, up_ms=1000)); assert fx.sweep_time(d) == 1 and fx.drift(d, 1.0, 3, 0) < .01 < 1 < fx.drift(d, 1.1, 3, .5) and fx.drift(d, 1.5, 3, .5) < .01
    o = fx.rack(S("cem3350", mod="lfo", rate=1, depth=2)); assert fx.drift(o, 1, 3, .3) < .02 and fx.drift(o, 1, 2.5, .3) > 2
    a = next(iter(proj.assets.values())); r = a.recipe; L = proj.find_loops(a); r.loop_style, r.loop_start, r.loop_end = "forward", L[0].start, L[0].end; assert proj.check_loop(a).passed
    long = fx.rack(S("cem3372", cutoff=400, mod="sweep", depth=4, up_ms=8000)); c = proj.check_loop(a, replace(r, fx=long)); assert "still moving" in str(c.failures)
    e, l = proj.fit_sweep(a, replace(r, fx=long)); t = fx.sweep_time(e); assert .3 < t < 3.9 and l.passed and (l.start - l.crossfade) / R > .8 * t and fx.drift(e, l.start / R, l.end / R, l.crossfade / R) <= .5
    assert long["slots"][0]["p"]["up_ms"] == 8000


# ---------------------------------------------------------------- the page
def test_page_edit_undo_ab_and_presets(ui):
    a = pick(ui, "Organ"); ui.wave.find(); ui.wait(lambda: a.loop_state == "passed"); ui.goto(ui.fxp); P = ui.fxp; ui.wait(); P.pre.setCurrentIndex(P.pre.findData("Warm 12-bit")); P._preset(0); ui.wait()
    assert [s["fx"] for s in a.recipe.fx["slots"]] == ["cem3372", "bit12"] and P.l.count() == 3 and P.g.c and "loop still passes" in P.stat.text()
    P.l.setCurrentRow(1); P.knobs["cutoff"].b.setValue(1200); P.knobs["cutoff"].b.setValue(900); ui.wait(lambda: not P.t.isActive()); assert a.recipe.fx["slots"][0]["p"]["cutoff"] == 900
    ui.undo(); ui.wait(); assert a.recipe.fx["slots"][0]["p"]["cutoff"] == 9000 and P.knobs["cutoff"].b.value() == 9000; ui.redo(); ui.wait(); assert P.knobs["cutoff"].b.value() == 900
    P.ab.button(1).click(); ui.wait(); assert P.heard(a.recipe, a).fx == {}; P.ab.button(0).click(); ui.wait(); assert P.heard(a.recipe, a) is a.recipe
    P.b_dn.click(); ui.wait(lambda: not P.t.isActive()); assert [s["fx"] for s in a.recipe.fx["slots"]] == ["bit12", "cem3372"]; P.store("Mine"); assert P.pre.currentData() == "Mine" and P.b_del.isVisible()
    b = pick(ui, "Pad"); assert P.l.count() == 1 and b.recipe.fx == {}; P.pre.setCurrentIndex(P.pre.findData("Mine")); P._preset(0); ui.wait(); assert [s["fx"] for s in b.recipe.fx["slots"]] == ["bit12", "cem3372"]; P._drop(); assert P.pre.findData("Mine") < 0


def test_page_every_effect_and_equalizer_opens(ui):
    from PySide6.QtCore import Qt
    a = pick(ui, "Pad"); ui.goto(ui.fxp); P = ui.fxp; n = 0
    for k in fx.ALL:
        if len(P.d["slots"]) == 8: P.d["slots"].clear(); P.sel = 0
        P.add(k); assert P.knobs and P.l.currentRow() == P._row(P._slot()); g = P._graph(P.d, P._slot(), R, saw[:R]); assert g[1] or g[2]
    assert not P.b_add.isEnabled() or len(P.d["slots"]) < 8
    P.d["slots"].clear(); P.sel = 0; P._changed_list()
    for i in (1, 2, 3): P.eq_mode.setCurrentIndex(i); P.eq_mode.activated.emit(i); ui.wait(lambda: not P.t.isActive()); assert P.bands and P.g.c
    P.l.item(0).setCheckState(Qt.Unchecked); ui.wait(lambda: not P.t.isActive()); assert not fx.sounding(a.recipe.fx)


def test_page_root_follows_and_batch(ui):
    a = pick(ui, "Organ"); root = a.recipe.root; ui.goto(ui.fxp); P = ui.fxp; P.add("shifter"); P.knobs["semi"].b.setValue(3); ui.wait(lambda: not P.t.isActive() and P.b_root.isVisible()); f = a.recipe.f0; P.b_root.click(); ui.wait()
    assert a.recipe.root == root + 3 and abs(a.recipe.f0 / f - 1) < 1e-9 and not P.b_root.isVisible(); assert P.heard(a.recipe, a) is a.recipe; P.without = True; h = P.heard(a.recipe, a); P.without = False; assert h.root == root and not h.fx
    ids = [k for k in ui.p.assets if k != a.id]; P.spread(ids); ui.wait(lambda: not ui.busy, 90); assert all(ui.p.assets[k].recipe.fx["slots"][0]["p"]["semi"] == 3 and ui.p.assets[k].recipe.fx["rooted"] == 0 for k in ids); ui.undo(); ui.wait(); assert not any(ui.p.assets[k].recipe.fx for k in ids)


def test_page_matches_the_phaser_to_the_loop(ui):
    a = pick(ui, "Organ"); ui.wave.find(); ui.wait(lambda: a.loop_state == "passed"); ui.goto(ui.fxp); P = ui.fxp; sec = (a.recipe.loop_end - a.recipe.loop_start) / out_rate(a.recipe, a.rate); P.add("jdphase"); P.knobs["depth"].b.setValue(100); P.knobs["rate"].b.setValue(min(10, 1.5 / sec)); ui.wait(lambda: not P.t.isActive())
    if not P.b_turn.isHidden(): P.b_turn.click(); ui.wait(lambda: not P.t.isActive()); n = a.recipe.fx["slots"][0]["p"]["rate"] * sec; assert abs(n - round(n)) < 1e-6 or n < 1; assert n < 1 or P.b_turn.isHidden()


def test_page_fits_a_sweep(ui):
    a = pick(ui, "Pad"); ui.wave.find(); ui.wait(lambda: not ui.busy); ui.goto(ui.fxp); P = ui.fxp; P.pre.setCurrentIndex(P.pre.findData("Opening sweep")); P._preset(0); ui.wait(); P._fit(); ui.wait(lambda: not ui.busy, 90)
    if a.loop_state == "passed": assert ui.p.check_loop(a).passed and P.b_fit.isHidden()


def test_page_with_nothing_selected(ui):
    ui.p.instruments.clear(); [ui.p.assets.pop(k) for k in list(ui.p.assets)]; ui.select(None); ui.goto(ui.fxp); ui.wait(); assert not ui.fxp.b_add.isEnabled() and not ui.fxp.b_all.isEnabled(); ui.fxp.add("tube"); assert not ui.fxp.d["slots"]
