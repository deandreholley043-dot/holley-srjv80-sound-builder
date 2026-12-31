import numpy as np, pytest
from holley import stereo as S
from holley.card.build import build, card_waves, card_recipe, options, plan, CardError
from holley.patch.model import Patch, from_instrument, make_layers, resolve
from holley.project import Project, Instrument, Zone
from holley.wavio import write_wav
R = 32000


def tone(f, secs=2.0, wide=True, amp=.3, seed=5, decay=0.0, flip=False):
    """Harmonics whose phases differ between the sides: steady, exactly periodic, truly stereo."""
    g = np.random.default_rng(seed); t = np.arange(int(secs * R)) / R; out = []
    for c in range(2):
        p = np.random.default_rng(seed).uniform(0, 6.28, 9) + (c if wide else 0) * np.random.default_rng(seed + 1).uniform(-1.4, 1.4, 9); out.append(sum(np.sin(2 * np.pi * f * k * t + p[k]) / k for k in range(1, 9)))
    x = np.stack(out, 1) * np.exp(-decay * t)[:, None]; x *= amp / np.abs(x).max()
    if flip: x[:, 1] = -x[:, 0]
    return x * np.minimum(1, t / .005)[:, None]


@pytest.fixture
def proj(tmp_path):
    p = Project.create(tmp_path / "S.holley"); (tmp_path / "w").mkdir(); p.w = tmp_path / "w"; return p


def add(p, name, x, kind="strings", loop=True, **k):
    f = p.w / f"{name}.wav"; write_wav(f, x, R, 24); a = p.import_wav(f)
    a.kind = kind; r = a.recipe; r.pitched = True
    for q, v in k.items(): setattr(r, q, v)
    if loop: r.loop_style, r.loop_start, r.loop_end = "forward", 16000, 16000 + round(R / 200 * 100); a.loop_state = "passed"
    return a


def inst(p, name, zones, stereo=True): i = Instrument(name.lower(), name, zones, stereo=stereo); p.instruments[i.id] = i; return i


def test_wide_pair_reaches_card(proj):
    a = add(proj, "Pad", tone(200)); i = inst(proj, "Pad", [Zone(a.id, 0, 127)]); rep, card = build(proj)
    assert [w.name for w in card.waves] == ["Pad L", "Pad R"] and len(card.samples) == 2
    s, t = card.samples; assert (s.frames, s.loop - s.start, s.root, s.fine) == (t.frames, t.loop - t.start, t.root, t.fine)
    y = np.stack([card.decode(s), card.decode(t)], 1).astype(float); x = proj.original(a)[:len(y)]
    for c in range(2): assert np.corrcoef(y[:, c], x[:, c])[0, 1] > .9999 and abs(np.corrcoef(y[:, c], x[:, 1 - c])[0, 1]) < .99
    assert (y.std(0)[0] / y.std(0)[1]) == pytest.approx(x.std(0)[0] / x.std(0)[1], rel=.002)         # balance kept
    assert [w["side"] for w in rep["waves"]] == ["left", "right"]


def test_sides_stay_in_step_when_resampled(proj):
    a = add(proj, "Pad", tone(200)); a.rate = 44100; a.recipe.loop_start, a.recipe.loop_end = 22000, 40000
    from holley.card.build import _prepare
    d = _prepare(proj, a, options(proj), [], True); assert set(d) == {"left", "right"} and d["left"].loop == d["right"].loop and len(d["left"].x) == len(d["right"].x)


def test_level_is_turned_down_together(proj):
    x = tone(200, amp=.99); x[:, 1] *= .4; a = add(proj, "Loud", x); inst(proj, "Loud", [Zone(a.id, 0, 127)]); d = plan(proj); assert len({q.gain_db for q in d["preps"]}) == 1


def test_mono_sound_is_stored_once(proj):
    a = add(proj, "One", tone(200)[:, :1]); i = inst(proj, "One", [Zone(a.id, 0, 127)]); rep, card = build(proj); assert len(card.waves) == 2 and len(card.samples) == 1 and any("both sides are the same" in m["text"] for m in rep["messages"])


def test_same_sound_in_mono_and_stereo(proj):
    a = add(proj, "P", tone(200)); inst(proj, "A", [Zone(a.id, 0, 127)]); inst(proj, "B", [Zone(a.id, 0, 127)], False); rep, card = build(proj); assert [w.name for w in card.waves] == ["A L", "A R", "B"] and len(card.samples) == 3


def test_out_of_phase_sound_works_in_stereo_only(proj):
    a = add(proj, "Flip", tone(200, flip=True)); i = inst(proj, "Flip", [Zone(a.id, 0, 127)]); build(proj); i.stereo = False
    with pytest.raises(CardError): build(proj)


def test_verify_catches_swapped_sides(proj):
    from holley.card import build as _; from holley.card.build import verify, image, encode
    a = add(proj, "Pad", tone(200)); inst(proj, "Pad", [Zone(a.id, 0, 127)]); rep, card = build(proj); d = plan(proj); d["patches"] = []; card.waves.reverse(); issues = []
    for w, n in zip(card.waves, ("Pad L", "Pad R")): w.name = n
    verify(proj, d, card, issues); assert any("wrong sound" in i.text for i in issues)


def two(p, n=2, stereo=True):
    v = np.linspace(0, 127, n + 1).round().astype(int); Z = [Zone(add(p, f"L{k}", tone(200, seed=5 + 3 * k, amp=.1 + .1 * k)).id, 0, 127, int(v[k]) + 1, int(v[k + 1])) for k in range(n)]; return inst(p, "Grand", Z, stereo)


def test_two_strengths_make_a_full_patch(proj):
    i = two(proj); q, n = from_instrument(proj, i, 100); proj.patches[q.id] = q; rep, card = build(proj); assert [w.name for w in card.waves] == ["Grand v1L", "Grand v1R", "Grand v2L", "Grand v2R"]
    assert [q.t(k, "tone_pan") for k in range(4)] == [0, 127, 0, 127] and [q.t(k, "vel_lo") for k in range(4)] == [1, 1, 65, 65] and all(q.t(k, "on") for k in range(4))
    _, T_, bad = resolve(q, plan(proj)["use"], 100); from holley.patch.params import T, get; assert not bad and [get(t, T["wave"]) for t in T_] == [0, 1, 2, 3]


def test_three_strengths_keep_the_outer_two(proj):
    i = two(proj, 3); W = card_waves(i); assert [(w[1], w[2]) for w in W] == [(1, 63), (1, 63), (64, 127), (64, 127)] and {z.asset for w in W for z in w[3]} == {i.zones[0].asset, i.zones[2].asset}
    rep, card = build(proj); assert len(card.waves) == 4 and any("stayed off the card" in m["text"] for m in rep["messages"]); assert not S.advice(proj, i)[0]


def test_switch_and_back(proj):
    i = two(proj, 3, False); q, _ = from_instrument(proj, i, 100); q.tone(0, cutoff=77); proj.patches[q.id] = q
    assert S.switch(proj, i, True) == [] and [l[1] for l in q.links] == [0, S.RIGHT, 1, 1 + S.RIGHT] and q.t(1, "cutoff") == 77 and q.t(2, "vel_lo") == 64; build(proj)
    assert S.switch(proj, i, False) == [] and [l and l[1] for l in q.links] == [0, 1, 2, None] and [q.t(k, "tone_pan") for k in range(3)] == [64] * 3 and not q.t(3, "on"); assert [q.t(k, "vel_lo") for k in range(3)] == [z.lovel for z in i.zones]; build(proj)


def test_switch_with_velocity_tones_from_one_strength(proj):
    a = add(proj, "P", tone(200), "piano"); i = inst(proj, "P", [Zone(a.id, 0, 127)], False); q, _ = from_instrument(proj, i, 100); make_layers(q, 0, 3); proj.patches[q.id] = q; S.switch(proj, i, True)
    R_ = [(q.t(k, "vel_lo"), q.t(k, "vel_hi")) for k in range(4)]; assert R_[0] == R_[1] and R_[2] == R_[3] and R_[0][0] == 1 and R_[0][1] + 1 == R_[2][0] and R_[2][1] == 127 and [l[1] for l in q.links] == [0, 1000, 0, 1000]


def test_switch_keeps_other_tones_or_says_no(proj):
    i = two(proj, 1, False); o = inst(proj, "Other", [Zone(i.zones[0].asset, 0, 127)], False); q, _ = from_instrument(proj, i, 100); q.tones[1] = list(q.tones[0]); q.links[1] = [o.id, 0]; q.tone(1, cutoff=55); proj.patches[q.id] = q
    assert S.switch(proj, i, True) == [] and [l and tuple(l) for l in q.links] == [(i.id, 0), (i.id, 1000), (o.id, 0), None] and q.t(2, "cutoff") == 55
    S.switch(proj, i, False); assert [l and tuple(l) for l in q.links] == [(i.id, 0), (o.id, 0), None, None]
    for k in (2, 3): q.tones[k] = list(q.tones[1]); q.links[k] = [o.id, 0]
    was = [list(t) for t in q.tones]; assert S.switch(proj, i, True) == [q.name] and q.tones == was


def test_layers_from_a_pair(proj):
    a = add(proj, "P", tone(200)); i = inst(proj, "P", [Zone(a.id, 0, 127)]); q, _ = from_instrument(proj, i, 100); assert make_layers(q, 1, 4) == 2 and [l[1] for l in q.links] == [0, 1000, 0, 1000] and [q.t(k, "tone_pan") for k in range(4)] == [0, 127, 0, 127] and q.t(0, "cutoff") < q.t(2, "cutoff")


@pytest.mark.parametrize("wide,kind,ch,want", [(True, "strings", 2, True), (True, "piano", 2, True), (True, "bell", 2, True), (False, "piano", 2, False), (True, "bass", 2, False), (True, "piano", 1, False)])
def test_advice(proj, wide, kind, ch, want):
    a = add(proj, "X", tone(200, wide=wide)[:, :ch], kind); i = inst(proj, "X", [Zone(a.id, 0, 127)], False); assert S.advice(proj, i)[0] is want


def test_loop_must_hold_on_both_sides(proj):
    x = tone(200); t = np.arange(len(x)) / R; x[:, 1] = .3 * np.sin(2 * np.pi * 203.3 * t)      # the right side does not repeat with the left
    a = add(proj, "Bad", x); assert not S.holds(proj, a, a.recipe, True); b = add(proj, "Good", tone(200)); assert S.holds(proj, b, b.recipe, True); b.recipe.channels = "average"; r, s = S.sound(proj, b, True); assert (r.channels, s) == ("keep", "passed") and b.recipe.channels == "average"


def test_saved_and_old_projects(proj):
    i = two(proj); proj.save(); assert Project.open(proj.folder).instruments[i.id].stereo; d = proj.to_dict()
    for x in d["instruments"]: x.pop("stereo")
    import json; (proj.folder / "project.json").write_text(json.dumps(d)); assert not Project.open(proj.folder).instruments[i.id].stereo


@pytest.mark.parametrize("wide", [True, False])
def test_new_piano(proj, wide):
    from holley.piano import setup
    A = [add(proj, f"Grand {n}", tone(f, 5, wide, seed=9, decay=.9), "piano", False).id for n, f in (("C3", 130.81), ("C4", 261.63))]; r = setup(proj, A, "Piano 1"); assert r["stereo"] is wide
    for a in r["assets"]: proj.assets[a.id] = a; assert (a.recipe.channels == "keep") is wide
    proj.instruments["p"] = r["instrument"]; r["instrument"].id = "p"; q = r["patch"]
    for l in q.links: l and l.__setitem__(0, "p")
    proj.patches[q.id] = q; rep, card = build(proj); assert len(card.waves) == (2 if wide else 1) and not resolve(q, plan(proj)["use"], 100)[2]; assert sum(q.t(k, "on") for k in range(4)) == (4 if wide else 3)


def test_package_exports_stereo(proj, tmp_path):
    from holley.package import export_package
    i = two(proj); q, _ = from_instrument(proj, i, 100); proj.patches[q.id] = q; proj.save(); out, rep, card, n = export_package(proj, tmp_path / "w"); assert n == 1 and "Grand v2R" in (out / f"{proj.name} report.txt").read_text("utf-8")
