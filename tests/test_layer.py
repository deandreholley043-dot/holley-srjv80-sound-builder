import numpy as np, pytest
from holley.layer import *
from holley.analysis import pitch
from holley.card import build
from holley.project import Project, Instrument, Zone, sha256
from .test_card import proj, get as asset          # noqa: F401


def L(p, a="Organ", b="Pad", **k): return Layer(Side(asset(p, a).id), Side(asset(p, b).id), **k)


def test_sides_are_independent_and_sum(proj):
    l = L(proj, normalize=False); l.a.gain_db = -6; l.b.delay_ms = 100; y, a, b = render_layer(proj, l), render_layer(proj, l, "a"), render_layer(proj, l, "b"); assert np.allclose(y, a + b) and np.abs(b[:3190]).max() == 0
    l2 = L(proj, normalize=False); q = render_layer(proj, l2, "a"); assert np.allclose(q * 10 ** (-6 / 20), a[:len(q)], atol=1e-9); l.balance = 0; assert np.allclose(render_layer(proj, l), a); l.balance = 100; assert np.allclose(render_layer(proj, l), b)


def test_pitch_shift_and_sustain(proj):
    l = L(proj); l.a.semitones = 7.0; l.seconds = 5; a = render_layer(proj, l, "a"); assert len(a) == 160000 and abs(pitch(a, 32000)["f0"] / (440 * 2 ** ((55 - 69) / 12)) - 1) < 1e-3 and np.sqrt((a[-3200:] ** 2).mean()) > .05      # the loop carries it on
    l.a.sustain = False; assert np.abs(render_layer(proj, l, "a")[-3200:]).max() == 0


def test_crossfade_goes_from_a_to_b(proj):
    l = L(proj, mode="crossfade", xf_start_ms=200, xf_ms=300, normalize=False, seconds=2); y, a, b = render_layer(proj, l), render_layer(proj, l, "a"), render_layer(proj, l, "b"); assert np.allclose(y[:6400], a[:6400]) and np.allclose(y[16010:], b[16010:], atol=1e-9)


def test_cancelling_sounds_are_reported(proj):
    o = asset(proj, "Organ").id; l = Layer(Side(o), Side(o, invert=True))
    with pytest.raises(ValueError, match="cancel"): render_layer(proj, l)
    with pytest.raises(ValueError, match="Choose"): render_layer(proj, Layer())


def test_result_becomes_a_new_sound_and_goes_on_a_card(proj, tmp_path):
    before = {a.id: (sha256(proj.path(a)), a.recipe) for a in proj.assets.values()}; l = L(proj); a, clipped = create(proj, l, "Organ + Pad", tmp_path)
    assert clipped == 0 and a.recipe.root == 48 and a.rate == 32000 and Layer.from_dict(a.layer) == l and all((sha256(proj.path(proj.assets[k])), proj.assets[k].recipe) == v for k, v in before.items())
    c = proj.find_loops(a); assert c; a.recipe.loop_start, a.recipe.loop_end, a.recipe.loop_style = c[0].start, c[0].end, "forward"
    r, _ = build(proj, tmp_path / "x.bin", instruments=[Instrument("i", "Layered", [Zone(a.id, 0, 127)])]); assert r["verified"] and len(r["samples"]) == 1
    proj.save(); assert Project.open(proj.folder).assets[a.id] == a
    assert sha256(proj.path(create(proj, l, "again", tmp_path)[0])) == a.sha256
