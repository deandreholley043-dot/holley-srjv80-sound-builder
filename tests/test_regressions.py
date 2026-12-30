"""One test for each bug found by the 0.7.1 bug hunt."""
import copy
import numpy as np, pytest
from holley import even, pianoloop, smartloop
from holley.card import build
from holley.card.build import options
from holley.package import export_package, finished_kits, plan_use
from holley.patch.model import Patch
from holley.patch import syx
from holley.piano import setup
from holley.project import Instrument, Project, Zone, safe_name
from holley.recipe import render
from holley.wavio import read_wav, write_wav
from .test_piano import strike, R


@pytest.fixture
def P(tmp_path):
    p = Project.create(tmp_path / "p.holley")
    def add(n, y, **k): f = tmp_path / "x.wav"; write_wav(f, y, R, 24, **k); return p.import_wav(f, n)
    p.add = add; return p


def test_one_very_short_sound_does_not_stop_new_piano(P):
    a, b = P.add("Tiny", strike(69, .02)), P.add("C4", strike(60, 3)); a.recipe.pitched = True; a.recipe.root = 69; assert P.find_loops(a, None, "piano") is not None and pianoloop.find(strike(69, .02), R, 440., smartloop.POLICY["piano"]) == []
    r = setup(P, [a.id, b.id], "P"); assert len(r["assets"]) == 2 and "Tiny" in r["oneshot"]


def test_loop_in_silence_fails_cleanly():
    l = smartloop.measure(np.zeros((R, 1)), R, 8000, 16000, 100., True); assert not l.passed and all(np.isfinite(v) for v in l.metrics.values() if v is not None)


def test_same_names_do_not_break_the_package(P, tmp_path):
    a = P.add("A", strike(60, 1)); P.instruments = {k: Instrument(k, "Same", [Zone(a.id, 0, 127)]) for k in "xy"}; k = [Instrument(k, "Kit", [Zone(a.id, 36, 36)], True, rhythm=True) for k in "uv"]; P.instruments.update({i.id: i for i in k})
    out, *_ = export_package(P, tmp_path); assert sorted(x.name for x in (out / "SFZ").iterdir()) == ["Kit", "Kit 2", "Same", "Same 2"] and len(list((out / "Rhythm Sets").iterdir())) == 4


def test_one_silent_patch_or_high_drum_does_not_block_the_rest(P, tmp_path):
    a = P.add("A", strike(60, 1)); i = Instrument("k", "Kit", [Zone(a.id, 36, 36), Zone(a.id, 110, 110)], True, rhythm=True); P.instruments = {"k": i}; q = Patch.new("Empty")
    for t in range(4): q.tone(t, on=0)
    P.patches = {q.id: q}; out, *_ = export_package(P, tmp_path); assert len(syx.read(next((out / "Patches").glob("*.syx")).read_bytes())) == 1
    (_, _, n), = finished_kits(P, plan_use(P, options(P)), 100); assert [k for k, d in n.items() if d[0]] == [36]; rep, _ = build(P, tmp_path / "x.bin"); assert any("B1 to D7" in m["text"] for m in rep["messages"])


def test_names_fit_windows(P, tmp_path):
    for s in ("a" * 47 + " .b", "x" * 200, "con", " . ", "q" * 47 + ". "): n = safe_name(s); assert 0 < len(n) <= 49 and n[-1] not in " ." and n.lower() != "con"
    P.name = "n" * 120; a = P.add("s" * 200, strike(60, 1)); P.instruments = {"i": Instrument("i", "i" * 150, [Zone(a.id, 0, 127)])}; out, *_ = export_package(P, tmp_path); assert max(len(str(f)) for f in out.rglob("*")) - len(str(tmp_path)) < 190


def test_evening_never_pushes_a_note_into_clipping(P, tmp_path):
    Z = []
    for n, m in enumerate(range(40, 90, 5)): y = strike(m, 1.5); y *= (.1 if m == 60 else .98) / np.abs(y).max(); Z.append(Zone(P.add(f"n{m}", y, root=m).id, m, m + 4))
    r = even.plan(P, P.assets, Z); assert max(np.abs(P.processed(P.assets[k], c)).max() for k, c in r["recipes"].items()) <= .9751 and r["volume"][1] < r["volume"][0]
    A = copy.deepcopy(P.assets)
    for k, c in r["recipes"].items(): A[k].recipe = c
    P.assets = A; assert P.export_wav(A[Z[4].asset], tmp_path / "o.wav") and np.abs(read_wav(tmp_path / "o.wav").samples).max() < 1


@pytest.mark.parametrize("root,cents", ((0, -100.), (0, 100.), (127, 100.), (127, -100.)))
def test_extreme_roots_still_build(P, tmp_path, root, cents):
    a = P.add("A", strike(60, 1)); a.recipe.root, a.recipe.cents = root, cents; P.instruments = {"i": Instrument("i", "I", [Zone(a.id, 0, 127)])}; assert build(P, tmp_path / "x.bin")[1].samples[0].root in range(128)


def test_patch_without_any_card_instrument_is_explained(P):
    from holley.card import CardError
    from holley.package import finished_patches
    q = Patch.new("P"); q.tone(0, on=1); q.links[0] = ["gone", 0]; P.patches = {q.id: q}
    with pytest.raises(CardError, match="no longer on the card"): finished_patches(P, plan_use(P, options(P)), 100)
