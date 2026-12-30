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


def test_bell_that_ends_by_itself_is_left_whole(P):
    """Reported by the user: a bell was looped and faded although the recording was complete."""
    y = strike(60, 3.2) * np.exp(-np.arange(int(3.2 * R)) / R * 1.5)[:, None]; a = P.add("Bell C4", y); assert a.sound_kind == "bell" and P.find_loops(a) == [] and a.recipe.loop_style == "oneshot" and np.array_equal(P.processed(a), P.original(a)) and P.find_loops(a, None, "piano")
    cut = P.add("Cut C4", y[:R]); assert cut.sound_kind == "piano"                # stops while still ringing: this one needs a loop
    from holley.patch.model import from_instrument
    q, _ = from_instrument(P, Instrument("i", "Bell", [Zone(a.id, 0, 127)]), 100); assert q.t(0, "aenv_t4") == 95 and q.t(0, "aenv_l3") > 0


def tubular(rate=R, top=1046.5):
    """Tubular bell: the overtones sit near 2:3:4 of a tone that is not there."""
    t = np.arange(int(2.5 * rate)) / rate; y = sum(g * np.sin(2 * np.pi * top * k * t + k) * np.exp(-t * d) for k, g, d in ((.313, .1, 2.5), (.613, .3, 3), (1, 1, 2.5), (1.478, .9, 3), (2.05, .7, 3.5), (2.69, .5, 4))); return (y / np.abs(y).max() * .8)[:, None]


def test_bell_root_comes_from_its_name_when_an_overtone_agrees(P, tmp_path):
    a = P.add("Tubular-Bell-C6", tubular()); assert a.sound_kind == "bell" and a.recipe.root == 84 and abs(a.recipe.cents) < 5
    b = P.add("Tubular-Bell-A2", tubular()); assert b.analysis["pitch"].get("source") != "name"            # nothing in the sound supports that name
    P.instruments = {"i": Instrument("i", "B", [Zone(a.id, 0, 127)])}; rep, card = build(P, tmp_path / "x.bin"); assert card.samples[0].root in (84, 85) and not any("Tuning measured" in m["text"] for m in rep["messages"])


def test_different_sounds_on_one_note_stay_apart(P):
    from holley.piano import family, split_families
    y = strike(60, 1); n = lambda *g: [[a.name for a in q] for q in split_families([P.add(k, y, root=60 if "C4" in k else 72) for k in g])]
    assert n("Steel-Bell-C4", "Tubular-Bell-C4") == [["Steel-Bell-C4"], ["Tubular-Bell-C4"]] and n("Pno C4 soft", "Pno C4 hard", "Pno C5 soft") == [["Pno C4 soft", "Pno C4 hard", "Pno C5 soft"]] and n("left C4", "right C5") == [["left C4", "right C5"]] and family("Grand_C#4_v12") == family("Grand F3 v100") == "grand"


def test_card_names_stay_different():
    from holley.piano import card_title
    u = set(); L = [card_title(n, u) for n in ("Korg TR Rack Tubular Bell", "Korg TR Rack Tinkle Bells", "Alesis Fusion Tubular Bells", "Steel Bell", "x" * 40)]; assert L == ["Tubular Bell", "Tinkle Bells", "Tubular Be 2", "Steel Bell", "x" * 12] and all(len(n) <= 12 for n in L)


def test_a_whole_piano_note_stops_on_release_but_a_bell_rings(P):
    from holley.patch.model import from_instrument
    y = strike(60, 3.2) * np.exp(-np.arange(int(3.2 * R)) / R * 1.5)[:, None]; K = {n: P.add(n, y).sound_kind for n in ("Toy Piano C4", "Real Thing C4", "Tubular Bell C4")}; assert K == {"Toy Piano C4": "struck", "Real Thing C4": "struck", "Tubular Bell C4": "bell"}
    assert P.add("Mystery C6", tubular()).sound_kind == "bell"; a = next(iter(P.assets.values())); assert P.find_loops(a) == [] and a.recipe.loop_style == "oneshot"
    q, _ = from_instrument(P, Instrument("i", "T", [Zone(a.id, 0, 127)]), 100); assert q.t(0, "aenv_t4") == 30
