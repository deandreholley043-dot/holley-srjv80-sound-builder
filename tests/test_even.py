import numpy as np, pytest
from holley import even
from holley.card import build
from holley.piano import setup
from holley.project import Instrument, Project, Zone
from holley.recipe import Recipe
from holley.wavio import write_wav
from .test_piano import strike, R
NOTES = range(36, 97, 5)


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """Thirteen notes. One is 6 dB too loud, one is dull, one starts 60 ms late."""
    d = tmp_path_factory.mktemp("e"); p = Project.create(d / "p.holley"); Z = []
    for i, m in enumerate(NOTES):
        y = strike(m, 3, .7) * .25
        if m == 56: y = y * 10 ** (6 / 20)
        if m == 66: y = even.apply(y, R, 0, np.interp(np.log(even.CENTRES), np.log([300, 3000]), [0, -8]))
        if m == 76: y = np.vstack([np.zeros((R * 6 // 100, 1)), y])
        write_wav(d / "x.wav", y, R, 24, root=m); a = p.import_wav(d / "x.wav", f"P{m}"); Z.append(Zone(a.id, m - 2, m + 2))
    return p, Z


def test_filter_hits_its_targets_and_never_sounds_early():
    t = np.zeros(28); t[12:18] = 5; h = even.filter_taps(t, 32000); f = 20 * np.log10(np.abs(np.fft.rfft(h, 1 << 16))); assert np.abs(f[(even.CENTRES[:27] / 32000 * (1 << 16)).astype(int)] - t[:27]).max() < .6
    x = np.zeros((4000, 1)); x[1000] = 1; y = even.apply(x, 32000, 0, t); assert np.abs(y[:1000]).max() < 1e-9 and len(y) == 4000 and np.array_equal(even.apply(x, 32000, 0, []), x)


def test_odd_notes_are_found_and_corrected(made):
    p, Z = made; r = even.plan(p, p.assets, Z); q = {k["root"]: k for k in r["rows"]}; assert max(q.values(), key=lambda k: abs(k["volume"]))["root"] == 56 and q[56]["volume"] > 5 and abs(q[56]["volume_after"]) < .5 and max(abs(k["volume_after"]) for k in q.values()) < .5
    assert r["volume"][1] < .2 * r["volume"][0] and q[66]["tone"] > 1.5 and q[66]["tone_after"] < .5 * q[66]["tone"]; late = next(k for k, a in p.assets.items() if a.name == "P76"); assert 1500 < r["recipes"][late].trim_start < 1920
    assert all(abs(k["volume"] - k["volume_after"]) < 2.5 for m, k in q.items() if m not in (56, 66))               # good notes are barely touched


def test_light_removal_and_repeat(made):
    p, Z = made; full, light = even.plan(p, p.assets, Z), even.plan(p, p.assets, Z, .5); assert full["volume"][1] < light["volume"][1] < light["volume"][0]
    import copy
    A = copy.deepcopy(p.assets)
    for k, r in full["recipes"].items(): A[k].recipe = r
    again = even.plan(p, A, Z); assert all(abs(again["recipes"][k].even_db - r.even_db) < .3 for k, r in full["recipes"].items())      # never piles up


def test_too_few_notes_and_gaps(made):
    p, Z = made; r = even.plan(p, p.assets, Z[:3]); assert r["few"] == [3] and all(not x.even_db and not x.even_tone for x in r["recipes"].values()) and r["gaps"]
    assert even.gaps([dict(layer=0, root=k) for k in range(24, 109, 4)]) == [] and even.gaps([dict(layer=0, root=k) for k in (24, 28, 48, 52, 104)])[:2] == [38, 78]


def test_new_piano_is_even_and_reaches_the_card(made, tmp_path):
    p, Z = made; r = setup(p, [z.asset for z in Z], "Piano"); assert r["even"]["volume"][1] < 1
    for a in r["assets"]: p.assets[a.id] = a
    assert sum(a.recipe.loop_style == "piano" for a in r["assets"]) >= 10; p.instruments["x"] = r["instrument"]; rep, _ = build(p, tmp_path / "x.bin"); assert rep["verified"]; p.save(); assert Project.open(p.folder).assets == p.assets; again = even.plan(p, p.assets, r["instrument"].zones); assert again["rows"]
    del p.instruments["x"]


def test_bad_values_are_refused():
    for d in (dict(even_tone=[1, 2]), dict(even_db=float("nan")), dict(even_tone=[99] * 28)):
        with pytest.raises(ValueError): Recipe.from_dict(d)
