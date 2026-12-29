import numpy as np, pytest
from holley.midi.link import Link, LinkError
from holley.midi.sim import pair, SimXP30
from holley.patch import syx
from holley.patch.params import *
from holley.patch.profiles import PROFILES, identify
from holley.package import write_single, write_bank
from .test_patch import rnd


def cut(p, n): return list(p[0][:n]), [list(t) for t in p[1]]


def test_identity_from_the_manuals():
    r = bytes.fromhex("f07e10060241" + "6a000400" + "00010000" + "f7"); p, dev, name = identify(r); assert p[0].key == "xp30" and dev == 17
    assert identify(bytes.fromhex("f07e10060241" + "6a000500" + "00000000" + "f7"))[0][0].key == "jv1010" and identify(bytes.fromhex("f07e10060241" + "10010000" + "00000000" + "f7"))[0][0].key == "xv"
    assert identify(b"\xf0\x7e\x10\x06\x01\xf7") is None and identify(bytes.fromhex("f07e10060242" + "6a000500" + "00000000" + "f7"))[0] == []
    l, s, _ = pair(); assert l.identify()[2] == "Roland XP-30"; s.dead = True
    with pytest.raises(LinkError, match="cables"): l.identify()


def test_request_matches_roland_example():
    assert syx.rq1((0x10, 2, 0x12, 0), 0x19).hex(" ") == "f0 41 10 6a 11 10 02 12 00 00 00 00 19 43 f7"      # printed in the XP-30 manual


@pytest.mark.parametrize("split", [True, False])
@pytest.mark.parametrize("n", [74, 73, 72])
def test_send_and_read_back(split, n):
    l, s, c = pair(split=split, common=n); p = rnd(n); l.send_temp(*p); assert cut(s.patch(syx.TEMP), n) == cut(p, n) and s.errors == []
    got = l.read_patch(); assert cut(got, n) == cut(p, n) and len(got[0]) == 74 and s.errors == [] and s.patch(syx.user(0))[0][:7] == list(b"Factory")


def test_live_edits_send_only_changes():
    l, s, _ = pair(); c, t = blank_common("Live"), [blank_tone() for _ in range(4)]; l.live(c, t); l.flush(); s.log.clear(); t[2][T["cutoff"].at] = 33; l.live(c, t); l.flush()
    assert [m.hex(" ") for m in s.log] == [syx.dt1((3, 0, 0x14, 0x51), [33]).hex(" ")]; s.log.clear(); put(t[0], T["wave"], 200); l.live(c, t); l.flush(); assert len(s.log) == 1 and s.log[0][9:-2] == bytes([12, 8])
    s.log.clear(); c[0x0C] = 5; l.live(c, t); l.flush(); assert s.log[0][5:9] == bytes([3, 0, 0, 0x0C]) and len(s.log[0][9:-2]) == 13      # effect type travels with its values
    s.log.clear(); l.live(c, t); l.flush(); assert s.log == []; rng = np.random.default_rng(5)
    for i in range(60): c, t = rnd(int(rng.integers(1000))); l.live(c, t); l.flush(); assert s.patch(syx.TEMP) == (c, t)
    assert s.errors == []


def test_background_sender_ends_on_the_newest_state():
    import time
    s = SimXP30(); l = Link(s.receive, sleep=lambda x: time.sleep(min(x, .0005))); c, t = blank_common("Fast"), [blank_tone() for _ in range(4)]
    for v in range(128): t[1][0x51] = v; l.live(c, t); time.sleep(.0005)
    for _ in range(400):
        if s.patch(syx.TEMP) == (c, t): break
        time.sleep(.005)
    assert s.patch(syx.TEMP) == (c, t) and s.errors == []


def test_user_memory_needs_confirmation_and_backup(tmp_path):
    l, s, _ = pair(); before = dict(s.mem); items = [rnd(1), rnd(2)]; f = tmp_path / "old.syx"
    with pytest.raises(LinkError, match="confirmation"): l.write_user(items, 5, f)
    assert s.mem == before and not f.exists() and s.log == []
    (tmp_path / "taken.syx").write_bytes(b"x")
    with pytest.raises(LinkError, match="never replaced"): l.write_user(items, 5, tmp_path / "taken.syx", True)
    assert s.mem == before and (tmp_path / "taken.syx").read_bytes() == b"x"
    l.write_user(items, 5, f, True); assert [s.patch(syx.user(4 + i)) for i in (0, 1)] == [(c, t) for c, t in items] and s.errors == []
    old = syx.read(f.read_bytes()); assert sorted(old) == [(17, 4), (17, 5)] and bytes(old[17, 4][0][:11]) == b"Factory 005"; assert bytes(s.patch(syx.user(3))[0][:11]) == b"Factory 004" and bytes(s.patch(syx.user(6))[0][:11]) == b"Factory 007"
    l.write_user([old[17, 4], old[17, 5]], 5, tmp_path / "undo.syx", True); assert s.mem == before      # the backup really restores
    for a in ((items, 128), ([], 1), (items, 0)):
        with pytest.raises(LinkError): l.write_user(*a, tmp_path / "z.syx", True)


def test_no_backup_means_no_write(tmp_path):
    l, s, _ = pair(); before = dict(s.mem); s.rx_exc_off = True
    with pytest.raises(LinkError, match="Rx.Exc"): l.write_user([rnd(1)], 1, tmp_path / "a.syx", True)
    s.rx_exc_off = False
    with pytest.raises(InterruptedError): l.write_user([rnd(1), rnd(2)], 1, tmp_path / "a.syx", True, lambda i, n: i < 1)
    assert s.mem == before and not list(tmp_path.iterdir()) and not any(m[4] == 0x12 for m in s.log)


def test_protected_memory_is_reported(tmp_path):
    l, s, _ = pair(); s.exclusive_protect = True
    with pytest.raises(LinkError, match="Exclusive Protect"): l.write_user([rnd(1)], 1, tmp_path / "a.syx", True)
    assert (tmp_path / "a.syx").exists(); l.send_temp(*rnd(3)); assert s.patch(syx.TEMP) == rnd(3)


def test_damaged_replies_are_retried_then_reported():
    l, s, _ = pair(); s.corrupt = 1; assert bytes(l.read_patch()[0][:4]) == b"Temp"; s.corrupt = 99
    with pytest.raises(LinkError): l.read_patch()


def test_full_bank_backup(tmp_path):
    l, s, c = pair(); t0 = c.t; w = l.backup(tmp_path / "all.syx"); assert len(w) == 128 == len(syx.read((tmp_path / "all.syx").read_bytes())) and s.errors == []; print("simulated seconds", round(c.t - t0))


def test_wrong_device_id_and_unsupported_models(tmp_path):
    l, s, _ = pair(); l.set("xp30", 18)
    with pytest.raises(LinkError, match="device ID"): l.read_patch()
    for k, p in PROFILES.items():
        l.set(k, 17); s.log.clear()
        if not p.editable:
            for f in (l.read_patch, lambda: l.send_temp(*rnd(1)), lambda: l.live(*rnd(1)), lambda: l.write_user([rnd(1)], 1, tmp_path / "q", True), lambda: l.backup(tmp_path / "q")):
                with pytest.raises(LinkError, match="different patch format"): f()
            assert s.log == []


def test_files_for_shorter_formats(tmp_path):
    c, t = rnd(9)
    for n in (72, 73, 74): write_single(tmp_path / f"{n}.syx", c, t, 17, n); g = syx.read((tmp_path / f"{n}.syx").read_bytes())[3, 0]; assert g[0][:n] == c[:n] and set(g[0][n:]) <= {0} and g[1] == t
    write_bank(tmp_path / "b.syx", [(c, t)], 3, 17, 72)


def test_notes_and_silence():
    l, s, _ = pair(); l.note(60, 100, 2); l.note(60, 0, 2); l.silence(2); assert [m.hex() for m in s.notes] == ["913c64", "813c40", "b14000", "b17b00", "b17800"]
