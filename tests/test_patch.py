import csv, json, shutil
import numpy as np, pytest
from holley.card import build, reader, image, CardError, Options
from holley.card.build import options
from holley.patch import syx, efx, cardtable
from holley.patch.params import *
from holley.patch.model import Patch, TEMPLATES, from_instrument, resolve
from holley.package import export_package, write_bank, write_single
from holley.project import Project, ProjectError, Instrument, Zone, sha256
from .test_card import proj, get as asset          # noqa: F401


def test_roland_documented_examples():
    # printed in Roland's XP-30 and JV-1080 manuals: address, data and checksum must match exactly
    assert syx.dt1((0x01, 0, 0, 0x28), [6]).hex(" ") == "f0 41 10 6a 12 01 00 00 28 06 51 f7"
    assert syx.dt1((0x03, 0, 0x14, 0x51), [0x64]).hex(" ") == "f0 41 10 6a 12 03 00 14 51 64 34 f7"
    assert syx.dt1((0x11, 0x2F, 0, 0x44), [2]).hex(" ") == "f0 41 10 6a 12 11 2f 00 44 02 7a f7"
    assert T["cutoff"].at == 0x51 and C["struct12"].at == 0x44


def rnd(seed):
    r = np.random.default_rng(seed); c, ts = blank_common("Rand"), [blank_tone() for _ in range(4)]
    for d, ps in [(c, COMMON)] + [(t, TONE) for t in ts]:
        for p in ps: put(d, p, int(r.integers(p.lo, p.hi + 1)))
    c[0x0D:0x19] = [int(r.integers(0, f["hi"] + 1)) for f in efx.TYPES[c[0x0C]][1]] + [0] * (12 - len(efx.TYPES[c[0x0C]][1]))
    for t in ts:
        for a in (0x0C, 0x0E): t[a:a + 2] = sorted(t[a:a + 2])
    return c, ts


@pytest.mark.parametrize("seed", range(25))
def test_sysex_and_card_record_roundtrip(seed):
    c, t = rnd(seed); assert problems(c, t) == []
    b = syx.patch_messages(c, t, syx.user(127)); assert len(b) == 645 + 4 * 11 and max(len(m) for m in b.split(b"\xf0")[1:]) - 10 <= 128 and syx.read(b) == {(0x11, 127): (c, t)}
    r = cardtable.pack(c, t); assert len(r) == 401 and reader._unpack(r) == (c, t)


def test_every_parameter_has_its_own_byte_and_fits():
    for ps, n, skip in ((COMMON, N_COMMON, set(range(12)) | set(range(0x0D, 0x19))), (TONE, N_TONE, set())):
        at = [a for p in ps for a in ((p.at, p.at + 1) if p.two else (p.at,))]; assert len(at) == len(set(at)) and set(at) | skip == set(range(n))
        for p in ps:
            d = [0] * n; [(put(d, p, v), p.text(v)) for v in range(p.lo, p.hi + 1)]; put(d, p, p.hi); assert get(d, p) == p.hi and max(d) < 128
    assert len(efx.TYPES) == 40 and all(len(f) <= 12 for _, f in efx.TYPES)
    for i in range(40): c = blank_common(); c[0x0C] = i; c[0x0D:0x19] = efx.defaults(i); assert problems(c, [blank_tone()] * 4) == []


def test_damaged_sysex_is_rejected():
    b = bytearray(syx.patch_messages(*rnd(1)))
    for i in (12, 200, 680):
        x = bytearray(b); x[i] ^= 1
        with pytest.raises(syx.SyxError): syx.read(bytes(x))
    for x in (b[:-1], b"", b[:85], b"junk"):
        with pytest.raises(syx.SyxError): syx.read(bytes(x))
    assert syx.read(b"\xf0\x7e\x10\x06\x01\xf7" + bytes(b))


def test_bank_limits(tmp_path):
    items = [rnd(i) for i in range(3)]; write_bank(tmp_path / "b.syx", items, 126); assert sorted(syx.read((tmp_path / "b.syx").read_bytes())) == [(17, 125), (17, 126), (17, 127)]
    for a in ((items, 127), ([], 1), (items, 0)):
        with pytest.raises(ProjectError): write_bank(tmp_path / "c.syx", *a)
    write_bank(tmp_path / "full.syx", [rnd(i) for i in range(128)], 1); assert len((tmp_path / "full.syx").read_bytes()) == 128 * 689


@pytest.fixture
def full(proj):
    p = proj; p.instruments["v"] = Instrument("v", "Velo Stack", [Zone(asset(p, "Organ").id, 0, 127, 1, 70), Zone(asset(p, "Pad").id, 0, 127, 71, 127)])
    for i in p.instruments.values(): q, n = from_instrument(p, i, 100); p.patches[q.id] = q
    return p


def test_generated_patches_point_at_the_right_waves(full):
    r, c = build(full, opt=options(full)); from holley.package import plan_use, finished_patches
    P = finished_patches(full, plan_use(full, options(full)), 100); assert [q.name for q, _, _ in P] == ["Demo Keyboar", "Demo Drums", "Velo Stack"]
    _, _, t = P[2]; assert [x[0] for x in t] == [1, 1, 0, 0] and [(x[0x0C], x[0x0D]) for x in t[:2]] == [(1, 70), (71, 127)]
    names = [w.name for w in c.waves]; assert [names[get(x, T["wave"])] for x in t[:2]] == ["Velo Stac v1", "Velo Stac v2"] and all(x[1:3] == [2, 100] for x in t[:2])


def test_all_templates_valid():
    assert set(TEMPLATES) == set(__import__("holley.analysis", fromlist=["KINDS"]).KINDS)
    for c, t in TEMPLATES.values():
        q = Patch.new("x"); q.set(**c); q.tone(0, on=1, **t); assert problems(q.common, q.tones) == [] and all(q.c(k) == v for k, v in c.items()) and all(q.t(0, k) == v for k, v in t.items())


def test_wave_numbers_follow_the_card(full):
    q = list(full.patches.values())[2]; full.instruments["k"].on_card = False; from holley.package import plan_use
    _, t, bad = resolve(q, plan_use(full, Options()), 100); assert not bad and get(t[0], T["wave"]) == 1      # was 2 with the first instrument present
    full.instruments["v"].on_card = False; _, _, bad = resolve(q, plan_use(full, Options()), 100); assert "no longer on the card" in bad[0]


def test_native_card_patches(full):
    full.settings.update(card_patches=True, card_number=77); r, c = build(full, opt=options(full)); assert c.number == 77 and len(c.patches) == 3 and r["card_patches"] == 3
    com, ton = c.patches[2]; assert bytes(com[:10]) == b"Velo Stack" and ton[0][:3] == [1, 2, 77] and get(ton[1], T["wave"]) == 3
    assert any("experimental" in m["text"] for m in r["messages"]); r2, c2 = build(full); assert c2.patches == [] and r["free_bytes"] <= r2["free_bytes"]
    p = c.plain; assert p[(2 << 20) + 0x53] == 5 and p[0x66:0x68] == b"\0\0" and p[(1 << 20) + 0x66:(1 << 20) + 0x68] == b"\0\0"      # only the XP header lists patches


def test_board_number_rules(full):
    with pytest.raises(CardError, match="built into"): build(full, opt=Options(number=11))
    r, _ = build(full, opt=Options(number=98)); assert any("belongs to a Roland" in m["text"] for m in r["messages"])


def test_loop_stepping_catches_mismatched_exponents(proj):
    r, c = build(proj); s = next(s for s in c.samples if s.mode == 0); n = s.frames + 3 * (s.end - s.loop + 1); good = c.play_steps(s, n); v = c.decode(s); assert np.array_equal(good[:len(v)], v) and good[-1] == v[-1]
    b = bytearray(c.plain); a = (s.end & ~0xFFFFF) + ((s.end & 0xFFFFF) >> 5); b[a] ^= 0x11; c.plain = bytes(b); assert c.play_steps(s, n)[-1] != c.decode(s)[-1] or c.exponent(s.loop) != c.exponent(s.end)


def test_report_lists_every_check(proj, tmp_path):
    r, _ = build(proj, tmp_path / "x.bin"); assert [c["name"] for c in r["checks"]] == ["Compression", "Loop points", "Addresses", "Lengths", "Root and tuning", "Key and velocity map", "Capacity", "Card patches"]
    t = (tmp_path / "x.report.txt").read_text(); assert "ADDRESSES" in t and "Board number   100" in t and all(s["start"] in t for s in r["samples"])


def test_export_package_complete_and_reopens(full, tmp_path):
    full.name = "My: Card"; out, rep, card, n = export_package(full, tmp_path, 5); assert out.name == "My_ Card XP-30 package" and n == 3
    f = {x.relative_to(out).as_posix() for x in out.rglob("*") if x.is_file()}; assert {"Card/My_ Card.bin", "Patches/My_ Card bank - overwrites USER 005-007.syx", "My_ Card map.csv", "My_ Card report.txt", "project.json"} <= f
    assert len([x for x in f if x.startswith("Patches/Single/")]) == 3 and len([x for x in f if x.startswith("Original WAV/")]) == 7 and len([x for x in f if x.endswith(".sfz")]) == 3
    for a in full.assets.values(): assert sha256(out / "Original WAV" / f"{a.name}.wav") == a.sha256
    rows = list(csv.DictReader(open(out / "My_ Card map.csv", encoding="utf-8-sig"))); assert len(rows) == sum(len(w["zones"]) for w in rep["waves"]) and "003 Velo Stack tone 2 (vel 71-127" in rows[-1]["Used by patches"]
    t = (out / "My_ Card report.txt").read_text(); assert "EXPERIMENTAL" in t and "OVERWRITES USER 005 to 007" in t and "PASS  Loop points" in t
    moved = tmp_path / "moved"; shutil.move(out, moved); q = Project.open(moved); assert q.verify() == [] and q.name == "My: Card"; r2, _ = build(q, opt=Options(date=rep["date"])); assert r2["bin_sha256"] == rep["bin_sha256"]
    shutil.move(moved, out)
    with pytest.raises(ProjectError, match="already exists"): export_package(full, tmp_path)
    assert not list(tmp_path.glob(".holley-*"))


def test_failed_package_leaves_nothing(full, tmp_path):
    list(full.patches.values())[0].links[0] = ["gone", 0]
    with pytest.raises(CardError, match="no longer on the card"): export_package(full, tmp_path)
    assert not list(tmp_path.glob(".holley-*")) and not list(tmp_path.glob("*package*"))


def test_project_keeps_patches_and_rejects_bad_ones(full):
    full.save(); q = Project.open(full.folder); assert q.patches == full.patches
    f = full.folder / "project.json"; d = json.loads(f.read_text()); d["patches"][0]["tones"][0][0x50] = 9; f.write_text(json.dumps(d))
    with pytest.raises(ProjectError, match="filter type"): Project.open(full.folder)
    d["patches"] = []; d["wav_files"] = {"a" * 64: "../../etc/passwd"}; f.write_text(json.dumps(d)); assert Project.open(full.folder).wav_files == {}
