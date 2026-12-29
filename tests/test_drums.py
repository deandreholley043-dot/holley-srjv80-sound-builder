import numpy as np, pytest
from holley.card import build
from holley.drums import NAMES, FREE, assign, recognise, setup, top_layers
from holley.engine import Engine, MidiIn, Sound
from holley.midi.link import LinkError
from holley.midi.sim import pair
from holley.package import export_package, finished_kits, plan_use
from holley.card.build import options
from holley.patch import rhythm, syx
from holley.project import Project
from holley.wavio import write_wav

WHERE = {"Kick": 36, "BassDrum": 36, "BD_808": 36, "Snare": 38, "SD 01": 38, "Rimshot": 37, "hi hat open": 46, "hit hat closed": 42, "HiHatOpen": 46, "HH": 42, "OHH": 46, "Hat Pedal": 44, "Clap": 39, "Crash Cymbal": 49, "Ride Bell": 53, "Ride": 51, "Splash": 55, "China": 52,
         "Triangle open": 81, "triagle mute": 80, "Conga Hi": 63, "conga low": 64, "Conga Slap": 62, "Bongo Lo": 61, "Shaker": 82, "Sleigh Bells": 83, "Cowbell": 56, "Bell Tree": 84, "Tambourine": 54, "High Tom": 50, "Floor Tom": 43, "Tom Low": 45, "Maracas": 70, "Claves": 75, "Woodblock high": 76,
         "Guiro long": 74, "Timbale High": 65, "Cabasa": 69, "Vibraslap": 58, "Agogo Low": 68, "Castanets": 85, "Whistle short": 71, "Cuica open": 79}


@pytest.fixture
def P(tmp_path):
    p = Project.create(tmp_path / "d.holley"); g = np.random.default_rng(5)
    def add(*names):
        out = []
        for i, n in enumerate(names):
            f = tmp_path / "x.wav"; t = np.arange(3000 + 40 * len(p.assets)) / 32000; write_wav(f, (g.normal(0, .3, len(t)) * np.exp(-t * 60))[:, None].clip(-.9, .9), 32000, 16); out.append(p.import_wav(f, n))
        return out
    p.add = add; return p


@pytest.mark.parametrize("name", WHERE)
def test_every_drum_name_finds_its_key(P, name): (kit,), lost = assign(P.add(name)); assert list(kit) == [WHERE[name]] and not lost, NAMES.get(next(iter(kit)))


def test_layout_is_the_same_in_every_kit(P):
    r = setup(P, [a.id for a in P.add("Kick A", "Kick B", "Kick C", "Snare 1", "Snare 2", "Snare 3", "Shaker 1", "Shaker 2", "Weird Zap")], "Kit"); A, B = r["instruments"]; look = lambda i: {z.lo: P.assets[z.asset].name for z in i.zones}
    assert look(A) == {36: "Kick A", 35: "Kick B", 38: "Snare 1", 40: "Snare 2", 82: "Shaker 1", 88: "Weird Zap"} and look(B) == {36: "Kick C", 38: "Snare 3", 82: "Shaker 2"} and r["unknown"] == ["Weird Zap"] and A.rhythm and (A.name, B.name) == ("Kit", "Kit B")


def test_numbered_and_exact_names_share_keys_sensibly(P):
    (k,), _ = assign(P.add("Conga 1", "Conga 2", "Conga mute", "Tom 1", "Tom 2", "Tom 3")); n = {a[0].name: x for x, a in k.items()}; assert n["Conga mute"] == 62 and {n["Conga 1"], n["Conga 2"]} == {63, 64} and n["Tom 1"] > n["Tom 2"] > n["Tom 3"]


def test_plain_name_beats_a_number(P):
    (k,), _ = assign(P.add("Snare 2", "Snare hard", "Snare soft")); assert [a.name for a in k[38]] == ["Snare soft", "Snare hard"] and k[40][0].name == "Snare 2"


def test_strengths_become_velocity_layers(P):
    i, = setup(P, [a.id for a in P.add("Snare hard", "Snare soft", "Kick")], "K")["instruments"]; z = [z for z in i.zones if z.lo == 38]; assert [(P.assets[q.asset].name, q.lovel, q.hivel) for q in z] == [("Snare soft", 1, 64), ("Snare hard", 65, 127)] and [P.assets[q.asset].name for q in top_layers(i)] == ["Kick", "Snare hard"]


def test_rhythm_messages_match_rolands_examples():
    assert syx.rq1((2, 9, 0x24, 0), 0x3A, 17).hex().upper() == "F041106A1102092400000000" + "3A17F7" and syx.dt1((2, 9, 0x26, 0), [0], 17).hex().upper() == "F041106A1202092600004FF7"
    assert len(rhythm.blocks(rhythm.TEMP)) == 65 and rhythm.problems(list(b"Test kit    "), {k: rhythm.BLANK for k in rhythm.KEYS}) == []


def test_thirty_drums_reach_the_card_and_the_rhythm_set(P, tmp_path):
    names = list(WHERE); use_names = [n for i, n in enumerate(names) if WHERE[n] not in [WHERE[m] for m in names[:i]]]; ids = [a.id for a in P.add(*use_names)]; i, = setup(P, ids, "Big kit")["instruments"]; assert len(i.zones) > 30; P.instruments[i.id] = i; i.zones[0].tune = -1.3; i.zones[0].level = 90
    rep, card = build(P, tmp_path / "x.bin"); assert rep["verified"] and len(card.waves) == len(ids) and all(s.root == 60 for s in card.samples)
    (_, c, n), = finished_kits(P, plan_use(P, options(P)), 100); on = {k for k, d in n.items() if d[0]}; assert on == {z.lo for z in i.zones}
    for z in i.zones: d = n[z.lo]; w = d[3] << 4 | d[4]; assert card.lookup(w, 60) == card.lookup(w, z.lo) and card.waves[w].name == P.assets[z.asset].name[:12].rstrip()
    d = n[i.zones[0].lo]; assert (d[0x0C], d[0x0D], d[0x29]) == (59, 20, 90) and n[42][7] == n[46][7] == 1
    out, *_ = export_package(P, tmp_path); files = sorted(f.name for f in (out / "Rhythm Sets").iterdir()); assert files == ["Big kit - hear now.syx", "Big kit - overwrites USER rhythm 1.syx"]; assert rhythm.read((out / "Rhythm Sets" / files[0]).read_bytes()) == {rhythm.TEMP: (c, n)} and "Closed hi-hat" in next(out.glob("*report.txt")).read_text("utf-8")
    assert Project.open(out).instruments == P.instruments and "off_by=1" in next((out / "SFZ").rglob("*.sfz")).read_text("utf-8")


def test_rhythm_set_write_needs_consent_and_backs_up(P, tmp_path):
    i, = setup(P, [a.id for a in P.add("Kick", "Snare")], "Kit")["instruments"]; P.instruments[i.id] = i; (_, c, n), = finished_kits(P, plan_use(P, options(P)), 100); l, s, _ = pair(); old = s.rhythm(rhythm.user(2)); one = s.rhythm(rhythm.user(1))
    l.send_rhythm(c, n); assert s.rhythm(rhythm.TEMP) == (c, n) and s.rhythm(rhythm.user(2)) == old
    with pytest.raises(LinkError, match="confirm"): l.write_rhythm(c, n, 2, tmp_path / "a.syx")
    s.exclusive_protect = True
    with pytest.raises(LinkError, match="Exclusive Protect"): l.write_rhythm(c, n, 2, tmp_path / "a.syx", True)
    s.exclusive_protect = False; l.write_rhythm(c, n, 2, tmp_path / "b.syx", True); assert s.rhythm(rhythm.user(2)) == (c, n) and s.rhythm(rhythm.user(1)) == one and rhythm.read((tmp_path / "b.syx").read_bytes()) == {rhythm.user(2): old} and s.errors == []
    l.set("jv2080", 17)
    with pytest.raises(LinkError, match="not confirmed"): l.send_rhythm(c, n)


def test_channel_10_plays_the_kit_and_open_hat_is_cut():
    x = lambda v: np.full((48000, 1), v); e = Engine(48000); e.volume = 1; e.set_zones([(0, 127, 1, 127, Sound.make(x(.1), 48000, 60))]); K = lambda k, v, g: (k, k, 1, 127, Sound.make(x(v), 48000, 60, track=False, hold=True, group=g)); e.set_kit([K(46, .2, 1), K(42, .3, 1), K(36, .4, 0)]); m = MidiIn(e)
    m.handle([0x90, 46, 127]); a = e.render(4800); assert abs(a[-1, 0] - .1) < 1e-3; m.handle([0x80, 46, 0]); e.panic(); e.render(4800)
    m.handle([0x99, 46, 127]); m.handle([0x99, 36, 127]); assert abs(e.render(4800)[-1, 0] - .6) < 1e-3; m.handle([0x99, 42, 127]); e.render(4800); assert abs(e.render(480)[-1, 0] - .7) < 1e-3
    m.handle([0x89, 36, 0]); assert abs(e.render(4800)[-1, 0] - .7) < 1e-3


def test_harder_hits_open_the_filter_and_it_can_be_off(P):
    i, = setup(P, [a.id for a in P.add("Kick")], "K")["instruments"]; P.instruments[i.id] = i; get = lambda: finished_kits(P, plan_use(P, options(P)), 100)[0][2]; f = lambda d: (d[0x1A], d[0x1B], d[0x1E], d[0x1F]); n = get(); assert f(n[36]) == (1, 90, 103, 100) and f(n[40]) == f(rhythm.BLANK); i.bright = False; assert f(get()[36]) == f(rhythm.BLANK)
    P.save(); assert Project.open(P.folder).instruments[i.id].bright is False
