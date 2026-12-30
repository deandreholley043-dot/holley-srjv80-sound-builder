import numpy as np, pytest
from holley import padloop, smartloop
from holley.analysis import analyze
from holley.card import build
from holley.loopstyles import crossfade_loop
from holley.patch.model import from_instrument
from holley.project import Instrument, Project, Zone
from holley.wavio import write_wav
from .test_piano import strike, R


def pad(midi=48, hold=3.0, rel=1.2, seed=4, attack=True):
    """Detuned layers with their own slow swells, a struck attack on top, then a release."""
    g = np.random.default_rng(seed); n = int((hold + rel) * R); t = np.arange(n) / R; f = 440 * 2 ** ((midi - 69) / 12); y = np.zeros(n)
    for k in range(1, 14):
        for d in (-.35, 0, .42): y += np.sin(2 * np.pi * f * k * (1 + d / 200) * t + 6 * g.random()) * (1 + .4 * np.sin(2 * np.pi * (.2 + .5 * g.random()) * t + 6 * g.random())) / k ** 1.3
    y *= np.minimum(1, t / .15) * np.where(t < hold, 1, np.exp(-(t - hold) * 9)); y = y / np.abs(y).max() * .5
    if attack: s = strike(midi + 12, .5)[:, 0] * .4; y[:len(s)] += s
    return y[:, None]


@pytest.fixture
def P(tmp_path):
    p = Project.create(tmp_path / "p.holley")
    def add(n, y): f = tmp_path / "x.wav"; write_wav(f, y, 32000, 24); return p.import_wav(f, n)
    p.add = add; return p


@pytest.mark.parametrize("seed", range(4))
def test_pad_loop_keeps_attack_and_movement_without_sinking(seed):
    y = pad(seed=seed); L = padloop.find(y, R, smartloop.POLICY["strings"]); assert L and L[0].passed, L and [(l.failures, l.metrics) for l in L]; l = L[0]; z = padloop.render_pad(y, R, l.start, l.end, l.crossfade)
    assert np.array_equal(z[:l.start], y[:l.start]) and l.end < 3.1 * R and l.end - l.start >= R and np.array_equal(z, padloop.render_pad(y, R, l.start, l.end, l.crossfade))
    a, b = padloop.dip(z, y, R, l.start, l.end, l.crossfade), padloop.dip(crossfade_loop(y, l.start, l.end, l.crossfade), y, R, l.start, l.end, l.crossfade); assert a < 2 and a < b + .3
    q = z[l.end - 1, 0], z[l.start, 0]; assert abs(q[0] - q[1]) < 3 * np.abs(np.diff(y[l.start - 400:l.start + 400, 0])).max()


def test_held_sounds_are_told_from_dying_ones():
    t = np.arange(10 * R) / R; fade = np.sin(2 * np.pi * 262 * t) * np.exp(-t * .4) * (1 + .3 * np.sin(4 * t)); assert padloop.plateau(pad()[:, 0], R) and padloop.plateau(strike(60, 4)[:, 0], R) is None and padloop.plateau(fade, R) is None


def test_pad_goes_all_the_way_to_a_card(P, tmp_path):
    a = P.add("Slow Pad C3", pad()); assert a.sound_kind == "strings" and a.recipe.root == 48; l = P.find_loops(a)[0]; assert l.style == "pad" and l.passed; r = a.recipe; r.loop_style, r.loop_start, r.loop_end, r.crossfade_ms = "pad", l.start, l.end, l.crossfade / 32; c = P.check_loop(a); assert c.passed, c.failures
    P.instruments = {"i": Instrument("i", "Pad", [Zone(a.id, 0, 127)])}; rep, card = build(P, tmp_path / "x.bin"); assert rep["verified"] and card.samples[0].loop and P.tail_decay(a) == 0; q, _ = from_instrument(P, P.instruments["i"], 100); assert q.t(0, "aenv_t1") == 0 and q.t(0, "aenv_l3") > 0
    P.save(); assert Project.open(P.folder).assets == P.assets


def test_octave_comes_from_the_name_when_that_note_sounds():
    y = pad(36) * .3; y = y + pad(48, seed=9) * .9; assert analyze(y, R, 440., 48)["pitch"]["midi"] == 48
    assert analyze(strike(60, 1), R, 440., 48)["pitch"]["midi"] == 60                      # nothing sounds an octave below, so the name is not believed
