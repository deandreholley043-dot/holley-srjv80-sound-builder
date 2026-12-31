import os, sys; sys.path.insert(0, os.path.dirname(__file__))
import numpy as np, pytest
from holley.card import half, reader
from holley.card.build import build, plan
from holley.engine import Engine, Sound
from holley.patch.model import from_instrument
from holley.project import Zone, Project
from test_stereo import proj, add, inst, tone, two
R = 32000


def dark(f=200, secs=2.0, n=8, wide=False): x = tone(f, secs, wide=wide); return x if wide else x[:, :1]
def gain(x, f, rate): t = np.arange(len(x)) / rate; w = np.hanning(len(x)); return abs((x * w * np.exp(-2j * np.pi * f * t)).sum()) / w.sum() * 2


def test_same_pitch_and_level_at_half_the_space(proj):
    a = add(proj, "Pad", dark()); inst(proj, "Pad", [Zone(a.id, 0, 127)], False); r0, c0 = build(proj); a.half_rate = True; r1, c1 = build(proj); s, t = c0.samples[0], c1.samples[0]
    assert t.pitch - s.pitch == 12 and t.frames < .51 * s.frames and r1["samples"][0]["half_rate"] and any("half rate" in m["text"] for m in r1["messages"]) and abs(r1["samples"][0]["tuning_error_cents"]) < 1
    x, y = reader.playback(c0, s)[0], reader.playback(c1, t)[0]
    for k in range(1, 9): assert 20 * np.log10(gain(y[4000:12000], 200 * k, 16000) / gain(x[8000:24000], 200 * k, 32000)) == pytest.approx(0, abs=.05)


@pytest.mark.parametrize("bright", [False, True])
def test_treble_matches_full_rate_after_the_synths_softening(bright):
    from holley.card.build import _brighten
    for f in (500, 3000, 5000, 7000):
        x = .2 * np.sin(2 * np.pi * f * np.arange(64000) / R); y, _ = half.halve(x, None, bright); full = _brighten(x, None) if bright else x
        assert 20 * np.log10(gain(reader.soften(y, None)[4000:28000], f, 16000) / gain(reader.soften(full, None)[8000:56000], f, R)) == pytest.approx(0, abs=.1)


def test_nothing_folds_back():
    for f in (8100, 9000, 12000, 15500): assert np.abs(half.halve(np.sin(2 * np.pi * f * np.arange(64000) / R), None)[0][2000:-2000]).max() < 1e-4


@pytest.mark.parametrize("L", [160, 161, 3200, 3201])
def test_loop_is_exact(L):
    t = np.arange(20000); x = np.sin(2 * np.pi * 5 * t / L); s = 7000; y, (a, b) = half.halve(x, (s, s + L)); assert len(y) == b and (b - a) in (L // 2, L) and (b - a) % 1 == 0
    z = np.concatenate([y, np.resize(y[a:], 3 * (b - a))]); want = half.halve(np.sin(2 * np.pi * 5 * np.arange(60000) / L), None)[0][:len(z)]; assert np.abs(z - want)[600:].max() < 1e-6


def test_odd_crossfaded_loop_does_not_double(proj):
    a = add(proj, "Odd", dark()); a.recipe.loop_end = a.recipe.loop_start + 16001; a.recipe.crossfade_ms = 50; a.recipe.rate = 32000; inst(proj, "Odd", [Zone(a.id, 0, 127)], False); a.half_rate = True; d = plan(proj); s, e = d["preps"][0].loop; assert e - s + 1 == 8000
    a.recipe.loop_style = "pad"; d = plan(proj); s, e = d["preps"][0].loop; assert e - s + 1 == 8000


def test_stereo_sides_stay_in_step(proj):
    a = add(proj, "Wide", dark(wide=True)); inst(proj, "Wide", [Zone(a.id, 0, 127)]); a.half_rate = True; r, c = build(proj); s, t = c.samples; assert (s.frames, s.loop - s.start, s.root) == (t.frames, t.loop - t.start, t.root)


def test_drum_kit_and_unpitched(proj):
    a = add(proj, "Low Tom", dark(80, 1), "drum", False); a.recipe.pitched = False; a.half_rate = True; i = inst(proj, "Kit", [Zone(a.id, 45, 45)], False); i.drum = i.rhythm = True; r, c = build(proj); assert c.samples[0].root == 72
    i.rhythm = False; r, c = build(proj); assert c.samples[0].root == 57


def test_bright_sounds_are_refused_or_flagged(proj):
    g = np.random.default_rng(1).normal(0, .1, (64000, 1)); assert not half.verdict(half.treble(g), 60)[0] and half.verdict(half.treble(dark()), 60)[0] and not half.verdict(-90, 120)[0]
    click = dark().copy(); click[20000:20200] += g[:200]; assert not half.verdict(half.treble(click), 60)[0]          # one bright moment is enough
    a = add(proj, "Air", g, loop=False); a.half_rate = True; inst(proj, "Air", [Zone(a.id, 0, 127)], False); assert any("no longer suits" in i.text for i in plan(proj)["issues"])


def test_saved_undone_and_exported(proj, tmp_path):
    from holley.package import export_package
    i = two(proj); proj.assets[i.zones[0].asset].half_rate = True; q, _ = from_instrument(proj, i, 100); proj.patches[q.id] = q; proj.save(); assert Project.open(proj.folder).assets[i.zones[0].asset].half_rate
    out, rep, card, n = export_package(proj, tmp_path / "w"); assert sum(s["half_rate"] for s in rep["samples"]) == 2 and "1/2" in (out / f"{proj.name} report.txt").read_text("utf-8")


def test_engine_plays_the_same_note(proj):
    a = add(proj, "Pad", dark()); inst(proj, "Pad", [Zone(a.id, 0, 127)], False); out = []
    for h in (False, True):
        a.half_rate = h; _, c = build(proj); s = c.samples[0]; x, l = reader.playback(c, s); e = Engine(48000); e.set_zones([(0, 127, 1, 127, Sound.make(x[:, None], 32000, s.pitch, "forward", *l))]); e.on(67, 100); out.append(np.concatenate([e.render(512).copy() for _ in range(100)])[10000:, 0])
    f = [np.fft.rfftfreq(len(o), 1 / 48000)[np.abs(np.fft.rfft(o * np.hanning(len(o)))).argmax()] for o in out]; assert abs(f[0] - f[1]) < 1.5 and out[0].std() == pytest.approx(out[1].std(), rel=.01)
