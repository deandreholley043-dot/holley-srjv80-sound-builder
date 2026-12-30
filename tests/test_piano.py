import re
import numpy as np, pytest
from holley import pianoloop, smartloop
from holley.analysis import analyze
from holley.card import build
from holley.engine import Engine, Sound
from holley.patch.model import make_layers, from_instrument, SPLITS
from holley.piano import setup, strike_order, named_note, fix_roots
from holley.project import Project
from holley.wavio import write_wav
R = 32000


def strike(midi, secs=6, hard=1.0, rate=R, seed=1):
    """A struck string pair: stretched overtones, each with its own decay, beating, and a noisy hammer."""
    g = np.random.default_rng(seed + midi); t = np.arange(int(secs * rate)) / rate; f = 440 * 2 ** ((midi - 69) / 12); y = np.zeros(len(t))
    for k in range(1, 40):
        h = f * k * np.sqrt((1 + 4e-4 * k * k) / (1 + 4e-4))
        if h > .42 * rate: break
        for d in (0, .4 + .1 * g.random()): y += np.sin(2 * np.pi * (h + d) * t + 6 * g.random()) * np.exp(-t * (.45 + .12 * k)) / k ** (2.2 - 1.2 * hard)
    y += g.normal(0, .3, len(t)) * np.exp(-t * 60); y *= np.minimum(1, t / .002); return (y / np.abs(y).max() * .8 * hard)[:, None]


def held(y, l, secs=10):
    from holley.loopstyles import frame_map
    x = np.vstack([y, np.zeros((1, 1))])[frame_map(np.arange(l.start + secs * R), "forward", len(y), l.start, l.end)][l.start:, 0]; h = R // 20; e = 20 * np.log10(np.sqrt((x[:len(x) // h * h].reshape(-1, h) ** 2).mean(1))); return e.max() - e.min()


@pytest.mark.parametrize("midi", (28, 40, 52, 60, 72, 84))
def test_piano_loop_is_steady_and_keeps_the_strike(midi):
    y = strike(midi); f0 = pianoloop.pitch_at(y, R, R) or 0; f = 440 * 2 ** ((midi - 69) / 12); L = pianoloop.find(y, R, f, smartloop.POLICY["piano"]); assert L and L[0].passed, L and L[0].failures
    l = L[0]; z = pianoloop.render_tail(y, R, l.start, l.end, l.crossfade, f); assert np.array_equal(z[:l.start - l.crossfade], y[:l.start - l.crossfade]) and held(z, l) < 2 and abs(l.metrics["cents"]) < 5
    s = smartloop.find(y, R, "piano", f)[0]; x = pianoloop.render_tail(y, R, l.start, l.end, l.crossfade, f); assert np.array_equal(x, z)          # same input, same bytes
    assert held(z, l) < held(y, s)


@pytest.fixture
def pno(tmp_path):
    p = Project.create(tmp_path / "p.holley"); d = tmp_path / "w"; d.mkdir()
    for m, n in ((48, "C3"), (60, "C4"), (72, "C5")):
        for h, w in ((.35, "soft"), (.9, "hard")): f = d / f"Pno {n} {w}.wav"; write_wav(f, strike(m, 5, h, 44100), 44100, 24); p.import_wav(f)
    return p


def apply(p, r):
    for a in r["assets"]: p.assets[a.id] = a
    p.instruments[r["instrument"].id] = r["instrument"]; p.patches[r["patch"].id] = r["patch"]


def test_setup_with_recorded_layers_goes_on_a_card(pno, tmp_path):
    before = {k: a.recipe for k, a in pno.assets.items()}; r = setup(pno, list(pno.assets), "Piano"); assert {k: a.recipe for k, a in pno.assets.items()} == before and r["real_layers"] == 2 and not r["oneshot"]; apply(pno, r)
    for z in r["instrument"].zones: assert ("soft" in pno.assets[z.asset].name) == (z.lovel == 1)
    q = r["patch"]; assert [q.t(i, "on") for i in range(4)] == [1, 1, 0, 0] and q.t(0, "vel_hi") + 1 == q.t(1, "vel_lo") and q.t(0, "aenv_l3") == 0
    rep, _ = build(pno, tmp_path / "x.bin"); assert rep["verified"] and len(rep["samples"]) == 6 and not [m for m in rep["messages"] if m["level"] == "error"]
    pno.save(); assert Project.open(pno.folder).assets == pno.assets
    text = next((pno.export_sfz(r["instrument"], tmp_path)).glob("*.sfz")).read_text("utf-8"); assert text.count("ampeg_sustain=0") == 6


def test_setup_from_one_sample_makes_three_velocity_tones(pno):
    k = next(i for i, a in pno.assets.items() if a.name == "Pno C4 hard"); r = setup(pno, [k], "Piano"); z, = r["instrument"].zones; assert (z.lo, z.hi, z.lovel, z.hivel) == (0, 127, 1, 127) and r["assets"][0].recipe.root == 60
    q = r["patch"]; g = lambda n: [q.t(i, n) for i in range(3)]; assert g("on") == [1] * 3 and q.t(3, "on") == 0 and g("vel_lo") == [1, 51, 96] and g("vel_hi") == [50, 95, 127] and sorted(set(g("cutoff"))) == g("cutoff") and sorted(set(g("tone_level"))) == g("tone_level") and q.links[:3] == [[r["instrument"].id, 0]] * 3


@pytest.mark.parametrize("n", SPLITS)
def test_layers_cover_every_velocity_once(pno, n):
    q = setup(pno, [next(iter(pno.assets))], "P")["patch"]; make_layers(q, 0, n); hit = [sum(q.t(t, "on") and q.t(t, "vel_lo") <= v <= q.t(t, "vel_hi") for t in range(4)) for v in range(1, 128)]; assert set(hit) == {1}


def test_loop_fades_in_the_app(pno):
    r = setup(pno, [next(iter(pno.assets))], "P"); a, = r["assets"]; d = pno.tail_decay(a); assert 1.5 <= d < 60; c = a.recipe; e = Engine(48000); e.set_zones([(0, 127, 1, 127, Sound.make(pno.processed(a), 32000, c.root, "piano", c.loop_start, c.loop_end, decay=d))]); e.on(c.root); lev = lambda x: 20 * np.log10(np.sqrt((x ** 2).mean()))
    n = int(c.loop_start / 32000 * 48000); e.render(n); a1 = lev(e.render(24000)); e.render(48000 * 2 - 24000); a2 = lev(e.render(24000)); assert abs((a1 - a2) / 2 - d) < 1
    for _ in range(60): e.render(48000)
    assert e.active == 0


def test_strength_names_loudness_and_missed_notes(pno):
    class A:
        def __init__(s, n, pk=0): s.name, s.analysis = n, dict(levels=dict(peak_db=pk))
    o = lambda *g: [a.name for a in strike_order(list(g))]
    assert o(A("C4 ff"), A("C4 pp"), A("C4 mf")) == ["C4 pp", "C4 mf", "C4 ff"] and o(A("C4v14"), A("C4v4")) == ["C4v4", "C4v14"] and o(A("a", -3), A("b", -20)) == ["b", "a"] and o(A("b"), A("a")) == ["a", "b"]
    assert [named_note(n) for n in ("Pno C4 hard", "Ds1v4", "Bb2", "Grand A#3", "Lead 12", "Pad", "0c2-Bell-C6")] == [60, 27, 46, 58, None, None, 84]
    L = list(pno.assets.values()); L[0].analysis["pitch"]["midi"] += 12; L[0].recipe.root += 12; assert fix_roots(L) == [L[0].name] and L[0].recipe.root == 48


def test_quiet_noisy_tail_does_not_hide_the_pitch():
    y = strike(60, 14, .5) * .05; y += np.random.default_rng(3).normal(0, 1.5e-4, y.shape); a = analyze(y, R); assert a["pitch"]["pitched"] and a["pitch"]["midi"] == 60 and a["kind"]["kind"] == "piano"


def test_more_notes_than_a_card_wave_holds(tmp_path):
    p = Project.create(tmp_path / "p.holley"); f = tmp_path / "a.wav"
    for m in range(40, 60): write_wav(f, strike(m, 1.5), R, 24, root=m); p.import_wav(f, f"n{m}")
    r = setup(p, list(p.assets), "P"); z = r["instrument"].zones; assert (r["notes"], r["found"], len(z)) == (16, 20, 16) and z[0].lo == 0 and z[-1].hi == 127
