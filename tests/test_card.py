import ast, json, os
from dataclasses import make_dataclass
from pathlib import Path
import numpy as np, pytest
from holley import tones
from holley.card import build, plan, CardError, Options, image, reader
from holley.card.build import velocity_layers, card_recipe, WAV_ONLY
from holley.card.encode import encode, FULL
from holley.project import Project, Instrument, Zone, sha256
from holley.recipe import Recipe
from holley.wavio import write_wav
from holley.engine import Engine, Sound
from holley.analysis import pitch
from .upstream import descramble as up

R = 32000
hz = lambda m: 440 * 2 ** ((m - 69) / 12)


def totals(q, e): return np.cumsum(q.astype(np.int64) << np.repeat(e, 16)[:len(q)].astype(np.int64))


@pytest.mark.parametrize("seed", range(40))
def test_encoder_any_signal_any_loop(seed):
    rng = np.random.default_rng(seed); n = int(rng.integers(80, 6000)); kind = seed % 4
    x = [rng.uniform(-1, 1, n), np.sin(np.arange(n) * rng.uniform(.01, 3)), np.sign(np.sin(np.arange(n) * .05)), rng.normal(0, .0005, n)][kind].clip(-1, 1)
    ls = int(rng.integers(1, n - 10)); loop = (ls, n - 1) if seed % 5 else None; q, e, v = encode(x, loop)
    assert np.array_equal(totals(q, e), v) and np.abs(v).max() <= FULL
    err = v - x * FULL; m = slice(0, n - 320) if loop else slice(None)
    if n > 400: assert np.abs(err[m]).max() <= 2.0 ** e.max()          # rounding only, never slope overload
    if loop: assert v[-1] == v[ls - 1] and e[ls // 16] == e[(n - 1) // 16]


def test_encoder_quality():
    for f, want in ((60, 60), (440, 60), (2000, 45)):
        x = .8 * np.sin(2 * np.pi * f * np.arange(R) / R); _, _, v = encode(x); assert 10 * np.log10((x ** 2).mean() / ((v / FULL - x) ** 2).mean()) > want


def test_reader_is_independent_and_scrambling_matches_upstream(tmp_path):
    src = Path(reader.__file__).read_text(); mods = {n.module or "" for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom)}
    assert not mods & {"encode", "image", "build", ""}
    b = np.random.default_rng(0).integers(0, 256, 1 << 20, np.uint8).tobytes(); s = image.scramble(b); assert reader._unscramble(s) == b and s != b
    for i in np.random.default_rng(1).integers(0, 1 << 20, 3000): assert b[up.descramble_addr(int(i), 8)] == up.descramble_data8(s[i])


@pytest.fixture
def proj(tmp_path):
    p = Project.create(tmp_path / "Card.holley")
    for n, (x, _) in tones.demo().items(): write_wav(tmp_path / f"{n}.wav", x, 44100, 24); p.import_wav(tmp_path / f"{n}.wav")
    for a in p.assets.values():
        a.recipe.rate = R; L = p.find_loops(a)
        if L: a.recipe.loop_start, a.recipe.loop_end, a.recipe.loop_style = L[0].start, L[0].end, L[0].style; a.recipe.crossfade_ms = L[0].crossfade / R * 1000; a.loop_state = "passed" if L[0].passed else "review"
    t = [a.id for a in p.assets.values() if a.recipe.pitched]; dr = [a.id for a in p.assets.values() if not a.recipe.pitched]
    p.instruments["k"] = Instrument("k", "Demo Keyboard Set", p.auto_map(t)); p.instruments["d"] = Instrument("d", "Demo Drums", p.auto_map(dr, True), True); return p


def get(p, n): return next(a for a in p.assets.values() if n in a.name)


def test_build_verifies_and_reads_with_upstream_tools(proj, tmp_path):
    f = tmp_path / "card.bin"; r, c = build(proj, f, Options(date="2026-12-28")); b = f.read_bytes()
    assert len(b) == 8 << 20 and b[:12] == b"Roland JV80 " and r["bin_sha256"] == sha256(f) and r["verified"] and not r["hardware_tested"]
    assert [w.name for w in c.waves] == ["Demo Keyboar", "Demo Drums"] and len(c.samples) == 7
    assert all(s["loop_drift"] == 0 and s["same_exponent"] for s in r["samples"] if "loop" in s) and min(s["snr_db"] for s in r["samples"] if "Hat" not in s["name"] and "Snare" not in s["name"]) > 45
    assert all(abs(s["tuning_error_cents"]) < 3 for s in r["samples"] if "tuning_error_cents" in s)
    plain, width = up.descramble(str(f)); assert width == 8 and bytes(plain) == c.plain and plain[32:38] == b"CUS100"
    assert "NOT TESTED" in (tmp_path / "card.report.txt").read_text() and json.loads((tmp_path / "card.report.json").read_text())["free_bytes"] == r["free_bytes"]
    build(proj, tmp_path / "again.bin", Options(date="2026-12-28")); assert (tmp_path / "again.bin").read_bytes() == b


def test_card_plays_in_tune_and_loops_forever(proj):
    r, c = build(proj); s = c.samples[next(i for i, x in enumerate(r["samples"]) if "Organ" in x["name"])]; x, loop = reader.playback(c, s)
    e = Engine(48000); e.set_zones([(0, 127, 1, 127, Sound.make(x[:, None], R, s.pitch, "forward", *loop))]); e.on(60); y = np.concatenate([e.render(512) for _ in range(600)])
    assert abs(1200 * np.log2(pitch(y[200000:], 48000)["f0"] / hz(60))) < 3


def test_velocity_layers_become_waves(proj):
    a, b = get(proj, "Organ").id, get(proj, "Pad").id; z = [Zone(a, 0, 127, 1, 80), Zone(b, 0, 127, 81, 127)]; assert [(x, y) for x, y, _ in velocity_layers(z)] == [(1, 80), (81, 127)]
    I = Instrument("v", "Velo", z); r, c = build(proj, instruments=[I]); assert [w.name for w in c.waves] == ["Velo v1", "Velo v2"] and r["waves"][1]["velocity"] == [81, 127]


@pytest.mark.parametrize("change,text", [
    (lambda p: p.instruments["k"].zones.append(Zone(get(p, "Pad").id, 0, 127)), "overlap"),
    (lambda p: setattr(p.instruments["d"], "zones", [Zone(get(p, "Kick").id, k, k) for k in range(40, 57)]), "16"),
    (lambda p: [setattr(i, "on_card", False) for i in p.instruments.values()], "ticked"),
    (lambda p: p.instruments["k"].zones.clear(), "no zones")])
def test_problems_block_the_file(proj, tmp_path, change, text):
    change(proj); (tmp_path / "x.bin").write_bytes(b"old")
    with pytest.raises(CardError, match=text): build(proj, tmp_path / "x.bin")
    assert (tmp_path / "x.bin").read_bytes() == b"old" and not list(tmp_path.glob("*.part"))


def test_capacity_and_size_limits(tmp_path):
    p = Project.create(tmp_path / "Big.holley"); rng = np.random.default_rng(3); z = []
    for i in range(9): write_wav(tmp_path / f"b{i}.wav", rng.normal(0, .1, 700000 if i else 1100000).clip(-1, 1), R, 16); a = p.import_wav(tmp_path / f"b{i}.wav"); z.append(Zone(a.id, i * 10, i * 10 + 9))
    p.instruments["i"] = Instrument("i", "Big", z)
    with pytest.raises(CardError, match="992 KB"): build(p)
    p.instruments["i"].zones = z[1:]; r, _ = build(p); assert 0 < r["free_bytes"] < r["usable_bytes"] and r["largest_free_block"] < 350000
    write_wav(tmp_path / "c.wav", rng.normal(0, .1, 400000).clip(-1, 1), R, 16); p.instruments["i"].zones.append(Zone(p.import_wav(tmp_path / "c.wav").id, 100, 109))
    with pytest.raises(CardError, match="full"): build(p)                   # free space exists, but not in one piece


def test_exactly_992_kb_fits():
    a, f = image.allocate([image.PAYLOAD] * 7, 7, 1); assert None not in a and f[:7].count(0) == 7
    a, f = image.allocate([image.PAYLOAD] * 8, 8, 1); assert a.count(None) == 1            # the tables need room in the last block
    a, f = image.allocate([image.PAYLOAD - 224], 8, 1); assert f[-1] in (0, image.PAYLOAD - 224) or a[0] is not None


def test_same_audio_is_stored_once(proj):
    k = get(proj, "Kick").id; I = Instrument("i", "Two", [Zone(k, 36, 36), Zone(k, 40, 40)], True); r, c = build(proj, instruments=[I])
    assert len(c.samples) == 2 and c.samples[0].start == c.samples[1].start and [s.root for s in c.samples] == [36, 40]


def test_every_loop_style_and_rate_change(proj):
    a = get(proj, "Organ"); a.recipe.rate = 0; L = proj.find_loops(a)[0]; I = Instrument("i", "One", [Zone(a.id, 0, 127)])
    for st in ("forward", "pingpong", "reverse", "reverse_pingpong", "crossfade", "sustain_release", "oneshot", "reverse_oneshot"):
        a.recipe.loop_style, a.recipe.loop_start, a.recipe.loop_end, a.recipe.crossfade_ms = st, L.start, L.end, 20 if st == "crossfade" else 0
        r, c = build(proj, instruments=[I]); assert c.samples[0].mode == (2 if "oneshot" in st else 0)
    a.recipe = Recipe(loop_style="forward", loop_start=0, loop_end=337, root=48, trim_start=20000); r, c = build(proj, instruments=[I]); assert c.samples[0].loop > c.samples[0].start    # loop from the very first frame


def test_tuning_and_brighten(proj):
    a = get(proj, "Organ"); I = Instrument("i", "One", [Zone(a.id, 0, 127)])
    for cents in (-99, -12.5, 40, 100): a.recipe.cents = cents; _, c = build(proj, instruments=[I]); assert c.samples[0].pitch == pytest.approx(48 + cents / 100, abs=.001)
    a.recipe.cents = 0; x0 = reader.playback(build(proj, instruments=[I])[1], c.samples[0], False)[0]; r, c = build(proj, opt=Options(brighten=True), instruments=[I]); y = reader.playback(c, c.samples[0])[0]
    k = (x0 @ y) / (y @ y); assert np.sqrt(((x0 - k * y)[100:-400] ** 2).mean() / (x0 ** 2).mean()) < .01           # brighten + synth filter = original


def test_wav_only_effects_never_reach_a_card(proj):
    a = get(proj, "Pad"); r = card_recipe(a); assert r.rate == R and r.channels == "average" and set(WAV_ONLY) == {"chorus", "reverb", "delay"}
    Wet = make_dataclass("Wet", [(k, float, 0.0) for k in WAV_ONLY], bases=(Recipe,))      # a recipe that really has wet settings
    a.recipe = Wet(**a.recipe.to_dict(), chorus=.5, reverb=.7, delay=.9, )
    q = card_recipe(a); assert [getattr(q, k) for k in WAV_ONLY] == [0, 0, 0] and [getattr(a.recipe, k) for k in WAV_ONLY] == [.5, .7, .9]


def test_reader_rejects_damage(proj):
    from holley.card.reader import read, CardReadError
    with pytest.raises(CardReadError): read(b"x" * 100)
    with pytest.raises(CardReadError): read(b"\0" * (8 << 20))
    d = plan(proj); _, c = build(proj); p = bytearray(c.plain); t = int.from_bytes(p[0x80:0x84], "big")
    p[t + 7:t + 10] = b"\0\0\0"
    with pytest.raises(CardReadError): read(image.scramble(bytes(p)))


def test_corrupted_audio_is_caught(proj, monkeypatch, tmp_path):
    real = image.assemble
    def bad(samples, waves, date, *k): b = bytearray(real(samples, waves, date, *k)); s = next(s for s in samples if s.loop); b[s.address + s.loop[0] + 40] ^= 4; return bytes(b)
    monkeypatch.setattr(image, "assemble", bad)
    with pytest.raises(CardError, match="Verification failed"): build(proj, tmp_path / "x.bin")
    assert not (tmp_path / "x.bin").exists()


def test_identical_sounds_share_storage_and_swapped_keys_are_caught(proj, tmp_path, monkeypatch):
    x = tones.demo()["Demo Kick"][0]; write_wav(tmp_path / "copy.wav", x, 44100, 24); b = proj.import_wav(tmp_path / "copy.wav"); b.recipe.rate = R; k = get(proj, "Kick").id
    pair = [Instrument("i", "Pair", [Zone(k, 36, 36), Zone(b.id, 40, 40)], True)]; r, c = build(proj, instruments=pair); assert c.samples[0].start == c.samples[1].start
    real = image.assemble
    def swapped(samples, waves, date, *k): waves[0].zones[0], waves[0].zones[1] = (waves[0].zones[0][0], waves[0].zones[1][1]), (waves[0].zones[1][0], waves[0].zones[0][1]); return real(samples, waves, date, *k)
    monkeypatch.setattr(image, "assemble", swapped)
    with pytest.raises(CardError, match="wrong sound"): build(proj, instruments=[proj.instruments["k"]])
