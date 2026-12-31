import os, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np, pytest
from PySide6.QtCore import Qt, QPoint, QPointF
from PySide6.QtTest import QTest
from holley.ui.main import start, KEYS
from holley.project import Project
from holley.recipe import Recipe, out_rate


@pytest.fixture
def ui(tmp_path):
    app, w = start(["t"], tmp_path / "u.holley", audio=False); w.show(); w.activateWindow()
    errs = []; w.error = lambda t, e: errs.append((t, str(e))); w.errs = errs
    def wait(cond=lambda: True, secs=30):
        t = time.time(); app.processEvents(); time.sleep(.12)
        while time.time() - t < secs:
            app.processEvents(); time.sleep(.004)
            if not w.jobs and not w.t_aud.isActive() and cond(): app.processEvents(); return
        raise AssertionError("timed out")
    w.wait = wait; w.lib.demo(); wait(lambda: len(w.p.assets) == 7); yield w
    w.close(); assert not errs, errs


def pick(w, name):
    a = next(a for a in w.p.assets.values() if name in a.name); w.select(a.id); w.wait(); return a


def test_find_edit_undo_redo(ui):
    a = pick(ui, "Organ"); ui.nav.setCurrentRow(1); ui.wave.find(); ui.wait(lambda: a.loop_state == "passed"); s = a.recipe.loop_start
    ui.wave.gain.setValue(-3); ui.wait(); assert a.recipe.gain_db == -3 and a.loop_state == "passed"
    ui.wave.rate.setCurrentIndex(ui.wave.rate.findData(32000)); ui.wave.rate.activated.emit(0); ui.wait(); assert a.recipe.rate == 32000 and abs(a.recipe.loop_start - s * 32000 / 44100) <= 1
    ui.undo(); ui.undo(); ui.wait(); assert a.recipe.rate == 0 and a.recipe.gain_db == 0 and a.recipe.loop_start == s
    ui.redo(); ui.wait(); assert a.recipe.gain_db == -3
    ui.save(); assert Project.open(ui.p.folder).assets[a.id].recipe == a.recipe


def test_drag_loop_marker_and_trim(ui):
    a = pick(ui, "Organ"); ui.nav.setCurrentRow(1); ui.wave.find(); ui.wait(lambda: a.loop_state == "passed"); v = ui.wave.w; e = a.recipe.loop_end
    p = QPoint(int(v._px(v.b)), 60); QTest.mousePress(v, Qt.LeftButton, pos=p); QTest.mouseMove(v, p - QPoint(40, 0)); QTest.mouseRelease(v, Qt.LeftButton, pos=p - QPoint(40, 0)); ui.wait()
    assert a.recipe.loop_end < e and a.loop_state == "manual" and ui.wave.le.value() == a.recipe.loop_end
    ui.wave.g.button(0).click(); ui.wait(); assert v.mode == "trim" and len(v.x) == a.frames; ui.wave._marked(5000, a.frames); ui.wait(); assert a.recipe.trim_start == 5000 and a.recipe.trim_end == 0


def test_keyboard_toggle_releases_notes(ui):
    pick(ui, "Organ"); e = ui.engine; r = ui.piano.rect_of(60).center().toPoint() + QPoint(0, 40); QTest.mousePress(ui.piano, Qt.LeftButton, pos=r); e.render(64); assert e.active == 1 and e.voices[0].note == 60
    e.on(50, 100, "midi"); ui.b_keys.click(); [e.render(512) for _ in range(20)]; assert e.active == 1 and e.voices[0].note == 50 and ui.dock.isHidden() and "OFF" in ui.b_keys.text()
    e.panic(); e.render(512); ui.lib.t.setFocus(); QTest.keyPress(ui.lib.t, Qt.Key_Z); e.render(64); assert e.active == 0
    ui.save(); assert Project.open(ui.p.folder).settings["keyboard"] is False; ui.b_keys.click(); assert ui.dock.isVisible()


def test_computer_keys(ui):
    pick(ui, "Organ"); e = ui.engine; ui.lib.t.setFocus(); QTest.keyPress(ui.lib.t, Qt.Key_Q); e.render(64); assert e.active == 1 and e.voices[0].note == 60
    QTest.keyRelease(ui.lib.t, Qt.Key_Q); [e.render(512) for _ in range(20)]; assert e.active == 0
    ui.lib.q.setFocus(); QTest.keyClick(ui.lib.q, Qt.Key_Q); e.render(64); assert e.active == 0 and ui.lib.q.text() == "q"; ui.lib.q.clear()
    ui.piano.setFocus(); QTest.keyPress(ui.piano, Qt.Key_Space); e.render(64); assert e.active == 1; QTest.keyRelease(ui.piano, Qt.Key_Space)


def test_batch_map_delete(ui):
    ui.lib.t.selectAll(); ui.lib.prep(); ui.wait(); ui.lib.batch_loops(); ui.wait(lambda: not ui.busy); st = {a.name: a.loop_state for a in ui.p.assets.values()}
    assert st["Demo Organ C3"] == "passed" and st["Demo Kick"] == "none" and st["Demo Bass E1"] == "passed"
    ui.goto(ui.map); ui.map.new(False); ui.wait(); assert len(ui.ins.zones) == 4; ui.engine.on(60); ui.engine.render(64); assert ui.engine.active == 1
    ui.map.new(True); ui.wait(); assert len(ui.ins.zones) == 7
    ui.map.t.selectRow(0); ui.map.hi.setValue(50); ui.wait(); assert ui.ins.zones[0].hi == 50 and "overlap" in ui.map.msg.text()
    ui.map.delete(); ui.wait(); assert len(ui.p.instruments) == 1; ui.undo(); ui.wait(); assert len(ui.p.instruments) == 2


def test_every_style_and_field(ui):
    a = pick(ui, "Pad"); ui.nav.setCurrentRow(1)
    for i in range(ui.wave.style_.count()):
        ui.wave.style_.setCurrentIndex(i); ui.wave._style(i); ui.wait(); assert a.recipe.loop_style == ui.wave.style_.itemData(i)
        for t in range(4): ui.targets.button(t).click(); ui.wait()
    ui.wave._reset(); ui.wait(); assert a.recipe == Recipe(root=60, cents=a.recipe.cents)


def test_buttons_ready_when_a_sound_is_preselected(ui):
    assert ui.lib.ids() and ui.lib.b_loop.isEnabled() and ui.lib.b_exp.isEnabled() and ui.map.b_new.isEnabled()
    ui.lib.q.setText("nothing matches"); assert not ui.lib.ids() and not ui.lib.b_loop.isEnabled()


def test_import_errors_are_reported(ui, tmp_path):
    (tmp_path / "bad.wav").write_bytes(b"RIFFxxxxWAVEjunk"); ui.lib.import_paths([str(tmp_path / "bad.wav")]); ui.wait(lambda: not ui.busy); assert "bad.wav" in ui.errs.pop()[1] and len(ui.p.assets) == 7


def test_card_page(ui, tmp_path):
    ui.lib.t.selectAll(); ui.lib.prep(); ui.wait(); ui.lib.batch_loops(); ui.wait(lambda: not ui.busy); ui.map.new(False); ui.wait(); ui.map.new(True); ui.wait()
    r = ui.rom; ui.goto(ui.rom); ui.wait(lambda: r.free is not None); assert "KB used" in r.l_cap.text() and not ui.targets.button(4).isEnabled()
    r.t.item(0, 2).setText("Keys Set One Two"); ui.wait(); assert ui.p.instruments[r.t.item(0, 0).data(Qt.UserRole)].card_name == "Keys Set One"
    r.build_to(str(tmp_path / "c.bin")); ui.wait(lambda: not ui.busy and r.card is not None); assert (tmp_path / "c.bin").stat().st_size == 8 << 20 and (tmp_path / "c.report.txt").exists() and r.card.waves[0].name == "Keys Set One"
    assert ui.target() == "card"; ui.engine.on(60); ui.engine.render(64); assert ui.engine.active == 1; ui.engine.panic()
    r.w.selectRow(1); ui.wait(); ui.engine.on(36); [ui.engine.render(512) for _ in range(4)]; assert ui.engine.active == 1
    r.t.item(0, 0).setCheckState(Qt.Unchecked); ui.wait(); assert r.stale and "changed" in r.l_w2.text()
    r.open_file(str(tmp_path / "c.bin")); ui.wait(lambda: not ui.busy); assert r.w.rowCount() == 2
    (tmp_path / "junk.bin").write_bytes(b"x" * 100); r.open_file(str(tmp_path / "junk.bin")); ui.wait(lambda: not ui.busy); assert ui.errs.pop()
    ui.map.new(False); ui.p.instruments[ui.ins.id].zones.clear(); r.preview(); ui.wait(lambda: not ui.busy); assert r.i.item(0, 0).text() == "Fix"
    ui.save(); assert len(Project.open(ui.p.folder).instruments) == 3


@pytest.fixture
def pat(ui):
    ui.lib.t.selectAll(); ui.lib.prep(); ui.wait(); ui.map.new(False); ui.wait(); ui.map.new(True); ui.wait(); ui.goto(ui.pat); ui.wait(); ui.pat.generate(); ui.wait(); return ui.pat


@pytest.fixture
def synth(pat):
    """The real window wired to the simulated XP-30."""
    from holley.midi.sim import SimXP30
    m = pat.m; s = SimXP30(); m.link.sleep = lambda x: None; m.link.timeout = .4; s.reply = m.link.feed; m.out.port = m.midi.port = type("Port", (), {k: (lambda self, *a: None) for k in ("close_port", "delete", "cancel_callback")})(); m.out.send = s.receive; m.link._send = s.receive; m.out.name = m.midi.name = "Sim"; m._enable(); return s


def settle(ui, f, n=400):
    for _ in range(n):
        if f(): return
        ui.wait(); time.sleep(.005)
    raise AssertionError("did not settle")


def test_patch_library_and_files(pat, tmp_path):
    from holley.patch import syx
    w, ui = pat, pat.m; assert len(ui.p.patches) == 2; w.generate(); assert len(ui.p.patches) == 2; before = [list(x) for x in w.cur.tones], list(w.cur.common)
    w.open = set(__import__("holley.ui.patchpage", fromlist=["SECTIONS"]).SECTIONS); w.more = set(w.open)
    for v in range(4): w.g.button(v).click(); ui.wait()
    w.g.button(0).click(); assert len([k for k in w.w if k[1] != "_wave"]) == 4 * (len(__import__("holley.patch.params", fromlist=["TONE"]).TONE) - 4) and (([list(x) for x in w.cur.tones], list(w.cur.common)) == before)      # every setting is on the page, and showing it changes nothing
    w.name.setText("Hello XP"); w._rename(); ui.wait(); w.export_one_to(str(tmp_path / "a.syx")); ui.wait(lambda: not ui.busy); (k, (com, ton)), = syx.read((tmp_path / "a.syx").read_bytes()).items(); assert k == (3, 0) and bytes(com[:8]) == b"Hello XP"
    w.export_bank_to(str(tmp_path / "b.syx"), 10); ui.wait(lambda: not ui.busy); assert sorted(syx.read((tmp_path / "b.syx").read_bytes())) == [(17, 9), (17, 10)]
    w.num.setValue(77); ui.wait(); w.import_file(str(tmp_path / "a.syx")); ui.wait(); assert len(ui.p.patches) == 3; from PySide6.QtWidgets import QMessageBox; box = ui.findChild(QMessageBox); assert "100" in box.text(); box.button(QMessageBox.Yes).click(); ui.wait(); assert ui.p.settings["card_number"] == 100
    w.package_to(str(tmp_path)); ui.wait(lambda: not ui.busy, 60); assert (w.last / "project.json").exists() and ui.target() == "card"
    (tmp_path / "bad.syx").write_bytes(b"zzz"); w.import_file(str(tmp_path / "bad.syx")); assert ui.errs.pop()
    w.new(); w.duplicate(); w.delete(); ui.wait(); assert len(ui.p.patches) == 4; ui.save(); assert Project.open(ui.p.folder).patches == ui.p.patches


def test_tones_edit_alone_and_together(pat):
    w, ui = pat, pat.m; q = lambda t, k: w.cur.t(t, k); base = [list(x) for x in w.cur.tones]
    for t in range(4): w.w[t, "cutoff"].setValue(20 + t); ui.wait()
    assert [q(t, "cutoff") for t in range(4)] == [20, 21, 22, 23] and all(x[:0x51] + x[0x52:] == y[:0x51] + y[0x52:] for x, y in zip(w.cur.tones, base))
    [w.head[t]["sel"].click() for t in (1, 3)]; w.c_link.click(); w.w[3, "reso"].setValue(55); ui.wait(); assert [q(t, "reso") for t in range(4)][1::2] == [55, 55] and q(0, "reso") != 55 and q(2, "reso") != 55
    w.w[0, "reso"].setValue(9); ui.wait(); assert [q(t, "reso") for t in (0, 1, 3)] == [9, 55, 55]; ui.undo(); ui.undo(); ui.wait(); assert q(1, "reso") != 55 != q(3, "reso"); ui.redo(); ui.wait(); assert q(1, "reso") == 55
    w._toggle(w.open, "Keys and velocity"); w.c_link.click(); w.w[0, "vel_lo"].setValue(90); w.w[0, "vel_hi"].setValue(40); ui.wait(); assert (q(0, "vel_lo"), q(0, "vel_hi")) == (40, 40)


def test_envelope_dragging_and_tone_tools(pat):
    w, ui = pat, pat.m; e = w.env[1, "Filter (TVF)"]; n = len(ui.undo_); p = e._pts()[2].toPoint(); QTest.mousePress(e, Qt.LeftButton, pos=p)
    for d in range(1, 9): QTest.mouseMove(e, p + QPoint(-d, 2 * d))
    QTest.mouseRelease(e, Qt.LeftButton, pos=p + QPoint(-8, 16)); ui.wait(); q = w.cur; assert q.t(1, "fenv_t2") < 40 and q.t(1, "fenv_l2") < 100 and q.t(0, "fenv_t2") == 40 and len(ui.undo_) == n + 1; ui.undo(); ui.wait(); assert w.cur.t(1, "fenv_t2") == 40
    a = w.env[0, "Level (TVA)"]; rel = w.cur.t(0, "aenv_t4"); p = a._pts()[5].toPoint(); QTest.mousePress(a, Qt.LeftButton, pos=p); QTest.mouseMove(a, p + QPoint(-10, -30)); QTest.mouseRelease(a, Qt.LeftButton, pos=p); ui.wait(); assert w.cur.t(0, "aenv_t4") != rel
    w.w[0, "cutoff"].setValue(33); w.copy(0); w.paste(2); ui.wait(); assert w.cur.tones[2] == w.cur.tones[0] and w.cur.links[2] == w.cur.links[0]; w.cur.tone(0, reso=77, cutoff=11); w.copy_section(0, "Level (TVA)"); assert w.cur.t(3, "reso") != 77; w.copy_section(0, "Filter (TVF)"); ui.wait(); assert [w.cur.t(t, "reso") for t in range(4)] == [77] * 4 and w.cur.links[1] is None
    w.init(2); ui.wait(); from holley.patch.params import blank_tone; assert w.cur.tones[2] == blank_tone() and w.cur.links[2] is None


def test_mute_and_solo_change_the_sound_not_the_patch(pat):
    w = pat; w.cur.tones[1][0] = w.cur.tones[2][0] = 1; s = [list(x) for x in w.cur.tones]; on = lambda: [t[0] for t in w.sounding()[1]]; assert on() == [1, 1, 1, 0]; w.head[1]["mute"].click(); assert on() == [1, 0, 1, 0]; w.head[2]["solo"].click(); assert on() == [0, 0, 1, 0]; w.head[3]["solo"].click(); assert on() == [0, 0, 1, 0] and w.cur.tones == s
    w.head[2]["solo"].click(); w.head[3]["solo"].click(); w.head[1]["mute"].click(); assert on() == [1, 1, 1, 0]


def test_wave_browser(pat, tmp_path):
    from holley.ui.patchpage import WaveBrowser
    w, ui = pat, pat.m; b = WaveBrowser(w, 1); assert b.tb.rowCount() == 2; b.tb.selectRow(1); b.use(); ui.wait(); assert w.cur.links[1][0] == list(ui.p.instruments)[1] and w.cur.tones[1][0] == 1 and "Card:" in w.w[1, "_wave"].text() and w.sounding()[1][1][1:5] == [2, 100, 0, 1]
    old = dict(ui.wave_names); b = WaveBrowser(w, 2); b.src.setCurrentIndex(2); assert b.tb.rowCount() == 193; (tmp_path / "n.csv").write_text("1,First\n150,My Wave\n"); b.load_file(str(tmp_path / "n.csv")); b.q.setText("my w"); assert b.tb.rowCount() == 1; b.use(); ui.wait(); assert w.cur.tones[2][:5] == [1, 0, 2, 9, 5] and w.cur.links[2] is None and "My Wave" in w.w[2, "_wave"].text(); ui.wave_names = old
    b = WaveBrowser(w, 3); n = [b.src.itemText(i) for i in range(b.src.count())]; assert "Session board (built in)" in n; b.src.setCurrentIndex(b.src.count() - 1); b.board.setValue(7); b.tb.selectRow(4); b.use(); ui.wait(); assert w.cur.tones[3][1:5] == [2, 7, 0, 4]


def test_models_switch_off_what_they_lack(pat, tmp_path):
    w, ui = pat, pat.m
    def model(k): w.model.setCurrentIndex(w.model.findData(k)); w.model.activated.emit(0); ui.wait()
    model("jv1080"); w.g.button(1).click(); assert not w.w[None, "category"].isEnabled() and not w.w[None, "clock"].isEnabled() and w.w[None, "level"].isEnabled(); from holley.patch import syx; w.export_one_to(str(tmp_path / "j.syx")); ui.wait(lambda: not ui.busy); assert b"\xf7" in (tmp_path / "j.syx").read_bytes() and len((tmp_path / "j.syx").read_bytes()) == 689 - 2
    model("xp5080"); w.g.button(1).click(); assert not w.w[None, "category"].isEnabled() and w.w[None, "clock"].isEnabled()
    for k in ("jv80", "jd990", "xv", "fa76"): model(k); assert not w.stack.isEnabled() and not w.a_one.isEnabled() and not w.a_bank.isEnabled() and "different patch format" in w.l_syn.text(); w.export_one_to(str(tmp_path / "no.syx")) if False else None
    model("xp30"); assert w.stack.isEnabled()


def test_synth_identify_fetch_live_and_protected_write(pat, synth, tmp_path):
    from holley.patch import syx
    from holley.patch.params import blank_common, blank_tone
    from holley.ui.patchpage import WriteDialog
    w, ui, s = pat, pat.m, synth; user = {a: b for a, b in s.mem.items() if a >= syx.linear((0x11, 0, 0, 0))}; same = lambda: all(s.mem[a] == b for a, b in user.items())
    assert w.c_live.isEnabled(); w.identify(); ui.wait(lambda: not ui.busy); assert "XP-30" in ui.l_status.text(); w.c_live.click(); settle(ui, lambda: s.patch(syx.TEMP) == w.sounding()); w.w[0, "cutoff"].setValue(17); settle(ui, lambda: s.patch(syx.TEMP)[1][0][0x51] == 17)
    w.head[0]["mute"].click(); settle(ui, lambda: s.patch(syx.TEMP)[1][0][0] == 0); w.head[0]["mute"].click(); ui.undo(); settle(ui, lambda: s.patch(syx.TEMP) == w.sounding()); assert same() and s.errors == []; w.c_live.click()
    ui.wait(); n = len(ui.p.patches); w.fetch_range(3, 5); ui.wait(lambda: not ui.busy); assert len(ui.p.patches) == n + 3 and w.cur.name == "Factory 003"; w.fetch_current(); ui.wait(lambda: not ui.busy); assert len(ui.p.patches) == n + 4 and same()
    w.backup_to(str(tmp_path / "bk.syx"), 1, 4); ui.wait(lambda: not ui.busy); assert len(syx.read((tmp_path / "bk.syx").read_bytes())) == 4 and same()
    d = WriteDialog(w, 2); assert not d.go.isEnabled(); d.c.setChecked(True); assert d.go.isEnabled(); d.s.setValue(7); assert not d.go.isEnabled() and "USER 007" in d.c.text(); d.all.setChecked(True); assert "USER 007 to 008" in d.l.text() and same()
    w._choose(list(ui.p.patches)[0]); s.exclusive_protect = True; w.write_confirmed(7, False); ui.wait(lambda: not ui.busy); assert "Exclusive Protect" in ui.errs.pop()[1] and same(); s.exclusive_protect = False
    w.write_confirmed(7, False); ui.wait(lambda: not ui.busy); assert bytes(s.patch(syx.user(6))[0][:12]).decode().rstrip() == w.cur.name and bytes(s.patch(syx.user(5))[0][:11]) == b"Factory 006" and list((ui.p.folder / "synth backups").glob("*.syx")) and s.errors == []


def test_keys_play_the_synth(pat, synth):
    w, ui, s = pat, pat.m, synth; w.c_keys.click(); s.notes.clear(); ui.play(60, "ui"); ui.note_off(60, "ui"); ui.engine.render(64); assert [m.hex() for m in s.notes] == ["903c64", "803c40"] and ui.engine.active == 0; s.notes.clear(); ui.b_keys.click(); assert any(m[1] == 123 for m in s.notes); ui.b_keys.click(); w.c_keys.click(); ui.wait(); z = w.audio_zones(); ui.play(z[0][0], "ui"); ui.engine.render(64); assert ui.engine.active == 1


def test_keyboard_plays_the_patch_waves(pat):
    w, ui = pat, pat.m; ui.wait(); z = w.audio_zones(); assert z and {k[4] for k in z} == {k.asset for k in ui.p.instruments[w.cur.links[0][0]].zones} and not ui.targets.button(1).isEnabled()
    n = z[0][0]; go = lambda: (ui.engine.panic(), ui.engine.render(4096), ui.engine.on(n), ui.engine.render(64), ui.engine.active)[-1]; assert go() == 1; w.head[0]["mute"].click(); ui.wait(); assert go() == 0 and w.audio_zones() == []; w.head[0]["mute"].click(); ui.wait(); assert go() == 1
    w.browse(1); d = w.dlg; assert not d.isModal(); d.src.setCurrentIndex(0); d.tb.selectRow(1); d.hear(); ui.wait(); assert {k[4] for k in w.audio_zones()} == {k.asset for k in list(ui.p.instruments.values())[1].zones}; d.close(); ui.wait(); assert w.audio_zones() == z and w.dlg is None; ui.goto(ui.lib); ui.wait(); assert ui.targets.button(1).isEnabled()


def test_combine_two_sounds(ui):
    a, b = (next(x.id for x in ui.p.assets.values() if n in x.name) for n in ("Organ", "Pad")); y = ui.lay; ui.goto(y)
    for k, i in (("a", a), ("b", b)): c = y.w[k]["asset"]; c.setCurrentIndex(c.findData(i))
    y._changed(); ui.wait(lambda: not y.t.isActive() and y.audio is not None); y.w["b"]["gain_db"].setValue(-6); ui.wait(lambda: not y.t.isActive()); ui.wait(); ui.engine.on(60); ui.engine.render(64); assert ui.engine.active == 1; ui.engine.panic()
    y.name.setText("Layered"); y.make(); ui.wait(lambda: not ui.busy); assert ui.cur.name == "Layered" and len(ui.p.assets) == 8 and ui.cur.layer["b"]["gain_db"] == -6; ui.undo(); ui.wait(); assert len(ui.p.assets) == 7


def test_new_piano_button_and_undo(ui):
    from PySide6.QtCore import QItemSelectionModel
    i = next(a.id for a in ui.p.assets.values() if "Keys" in a.name); r = next(r for r in range(ui.lib.t.rowCount()) if ui.lib.t.item(r, 1).data(Qt.UserRole) == i); ui.lib.t.clearSelection(); ui.lib.t.selectRow(r); before = ui.p.assets[i].recipe
    ui.goto(ui.map); ui.map.b_pno.click(); ui.wait(lambda: not ui.busy, 60); a = ui.p.assets[i]; assert a.recipe.loop_style == "piano" and a.loop_state == "passed" and [(z.lo, z.hi, z.lovel, z.hivel) for z in ui.ins.zones] == [(0, 127, 1, 127)]
    q = list(ui.p.patches.values())[-1]; assert [q.t(t, "on") for t in range(4)] == [1, 1, 1, 0] and "3 velocity" in ui.l_status.text(); ui.wait(); ui.engine.on(64); ui.engine.render(480); assert ui.engine.active == 1
    ui.goto(ui.pat); ui.wait(); ui.pat.layers(0, 4); assert [ui.pat.cur.t(t, "on") for t in range(4)] == [1] * 4; ui.undo(); ui.undo(); ui.wait(); assert not ui.p.patches and ui.p.assets[i].recipe == before


def test_drum_kit_button_channel_ten_and_synth(ui):
    from holley.midi.sim import SimXP30
    from holley.patch import rhythm
    from holley.ui.patchpage import KitDialog
    ui.lib.t.clearSelection(); from PySide6.QtCore import QItemSelectionModel as M
    for r in range(ui.lib.t.rowCount()):
        if any(k in ui.lib.t.item(r, 1).text() for k in ("Kick", "Snare", "Hat")): ui.lib.t.selectionModel().select(ui.lib.t.model().index(r, 0), M.Select | M.Rows)
    ui.goto(ui.map); ui.map.b_drum.click(); ui.wait(); assert [z.lo for z in ui.ins.zones] == [36, 38, 42] and ui.map.kd.isVisibleTo(ui.map) and not ui.map.hi.isVisibleTo(ui.map); ui.map.t.selectRow(2); ui.map.d_key.setCurrentIndex(ui.map.d_key.findData(46)); ui.map.d_key.activated.emit(0); ui.wait(); assert sorted(z.lo for z in ui.ins.zones) == [36, 38, 46]
    ui.map.c_br.click(); ui.wait(); assert ui.ins.bright is False; ui.undo(); ui.wait(); assert ui.ins.bright and ui.map.c_br.isChecked(); ui.map.t.selectRow(0); ui.map.dz["pan"].setValue(-30); ui.wait(); assert ui.ins.zones[0].pan == -30; ui.goto(ui.lib); ui.wait(); ui.engine.render(64); assert len(ui.engine.kit) == 3 and len(ui.engine.zones) <= 1; ui.midi.handle([0x99, 36, 100]); ui.engine.render(64); assert ui.engine.active == 1
    m, s = ui, SimXP30(); m.link.sleep = lambda x: None; m.link.timeout = .4; s.reply = m.link.feed; m.out.port = m.midi.port = type("Port", (), {k: (lambda self, *a: None) for k in ("close_port", "delete", "cancel_callback")})(); m.link._send = m.out.send = s.receive; m._enable()
    ui.goto(ui.pat); ui.wait(); ui.pat.send_kit(); ui.wait(lambda: not ui.busy); assert s.rhythm(rhythm.TEMP)[1][46][0] == 1; d = KitDialog(ui.pat, "x"); assert not d.go.isEnabled(); d.c.setChecked(True); d.s.setValue(2); assert not d.go.isEnabled()
    ui.pat.write_kit_confirmed(2); ui.wait(lambda: not ui.busy); assert s.rhythm(rhythm.user(2))[1][36][0] == 1 and s.errors == [] and not s.rhythm(rhythm.user(1))[1][36][0]


def test_even_out_window(ui, tmp_path):
    from .test_piano import strike, R
    from holley.wavio import write_wav
    ids = []
    for m in range(40, 90, 7): f = tmp_path / "x.wav"; write_wav(f, strike(m, 2, .7) * (.7 if m == 61 else .2), R, 24, root=m); ids.append(ui.p.import_wav(f, f"N{m}").id)
    from holley.project import Instrument, Zone
    ui.p.instruments["e"] = I = Instrument("e", "E", [Zone(k, m - 3, m + 3) for k, m in zip(ids, range(40, 90, 7))]); ui.ins = I; ui.changed(); ui.goto(ui.map); ui.wait(); before = [ui.p.assets[k].recipe for k in ids]
    ui.map.b_even.click(); ui.wait(lambda: not ui.busy, 60); ui.wait(); d = ui.map.dlg; assert d.t.rowCount() == 8 and d.b_ok.isEnabled() and not d.b_off.isEnabled() and "Wide key gaps" in d.warn.text(); d.b_ok.click(); ui.wait(); assert ui.p.assets[ids[3]].recipe.even_db < -4
    ui.map.even(.5); ui.wait(lambda: not ui.busy, 60); ui.wait(); d = ui.map.dlg; assert d.b_off.isEnabled(); d.b_off.click(); ui.wait(); assert all(not ui.p.assets[k].recipe.even_db and not ui.p.assets[k].recipe.even_tone for k in ids); ui.undo(); ui.undo(); ui.wait(); assert [ui.p.assets[k].recipe for k in ids] == before


def test_stereo_on_mapping_card_and_patch_pages(ui, tmp_path):
    import sys; sys.path.insert(0, os.path.dirname(__file__)); from test_stereo import tone
    from holley.wavio import write_wav
    ids = []
    for n, f in (("Wide C3", 130.81), ("Wide C4", 261.63)): write_wav(tmp_path / f"{n}.wav", tone(f, 3), 32000, 24); ids.append(ui.p.import_wav(tmp_path / f"{n}.wav").id)
    for k in ids: a = ui.p.assets[k]; a.kind = "strings"; a.recipe.channels = "average"
    from holley.project import Instrument
    ui.p.instruments["w"] = I = Instrument("w", "Wide", ui.p.auto_map(ids)); ui.ins = I; ui.changed(); ui.wait(); ui.pat.generate(); ui.wait(); q = next(iter(ui.p.patches.values())); assert sum(q.t(k, "on") for k in range(4)) == 1
    ui.nav.setCurrentRow(ui.stack.indexOf(ui.map)); ui.wait(); assert ui.map.c_st.isVisible() and "recommended" in ui.map.c_st.text(); ui.map.c_st.click(); ui.wait(lambda: ui.p.instruments["w"].stereo and not ui.busy); q = next(iter(ui.p.patches.values()))
    assert [q.t(k, "tone_pan") for k in (0, 1)] == [0, 127] and sum(q.t(k, "on") for k in range(4)) == 2 and all(ui.p.assets[k].recipe.channels == "keep" for k in ids) and ui.map.c_st.isChecked()
    ui.goto(ui.pat); ui.pat.cur = q; ui.pat.audio_changed(); ui.wait(); ui.engine.render(64); assert len(ui.engine.zones) == 4; e = ui.engine; e.on(60, 100, "t"); y = np.concatenate([e.render(512) for _ in range(20)]); e.panic(); assert e.active in (0, 2) and abs(np.corrcoef(y[2000:].T)[0, 1]) < .99      # both sides sound, apart
    ui.undo(); ui.wait(); q = next(iter(ui.p.patches.values())); assert not ui.p.instruments["w"].stereo and q.t(0, "tone_pan") == 64 and ui.p.assets[ids[0]].recipe.channels == "average"
    ui.goto(ui.rom); ui.wait(); ui.rom.b_st.click(); ui.wait(lambda: ui.p.instruments["w"].stereo and not ui.busy); assert ui.rom.t.item(0, 4).text() == "Stereo"; ui.rom.preview(); ui.wait(lambda: ui.rom.card is not None and not ui.busy); assert ui.rom.w.rowCount() == 2
    ui.goto(ui.map); ui.wait(); ui.map.c_st.click(); ui.wait(lambda: not ui.p.instruments["w"].stereo and not ui.busy); assert not ui.map.c_st.isChecked()


def test_save_space_dialog(ui, tmp_path):
    import sys; sys.path.insert(0, os.path.dirname(__file__)); from test_stereo import tone
    from holley.wavio import write_wav
    from holley.project import Instrument, Zone
    write_wav(tmp_path / "Dark.wav", tone(130.81, 2)[:, :1], 32000, 24); write_wav(tmp_path / "Air.wav", np.random.default_rng(1).normal(0, .1, (40000, 1)), 32000, 24); d, b = (ui.p.import_wav(tmp_path / f"{n}.wav").id for n in ("Dark", "Air"))
    ui.p.instruments["x"] = Instrument("x", "X", [Zone(d, 0, 60), Zone(b, 61, 127)]); ui.changed(); ui.goto(ui.rom); ui.wait(); ui.rom.b_sm.click(); ui.wait(lambda: hasattr(ui.rom, "dlg")); D = ui.rom.dlg
    assert [r["id"] for r in D.rows] == [d, b] and not D.t.item(1, 0).flags() & Qt.ItemIsUserCheckable and D.t.item(1, 0).data(Qt.CheckStateRole) is None; D.b_half.click(); ui.engine.render(64); assert ui.engine.active == 1; D.b_full.click(); ui.engine.render(64)
    D.t.selectRow(1); assert not D.b_half.isEnabled() and D.b_full.isEnabled(); D.b_all.click(); assert D.ids() == [d] and "saving" in D.sum.text(); D.b_ok.click(); ui.wait(); assert ui.p.assets[d].half_rate and not ui.p.assets[b].half_rate
    ui.undo(); ui.wait(); assert not ui.p.assets[d].half_rate
