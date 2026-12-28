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
    assert st["Demo Organ C3"] == "passed" and st["Demo Kick"] == "none" and st["Demo Bass E1"] == "review"
    ui.nav.setCurrentRow(2); ui.map.new(False); ui.wait(); assert len(ui.ins.zones) == 4; ui.engine.on(60); ui.engine.render(64); assert ui.engine.active == 1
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
    r = ui.rom; ui.nav.setCurrentRow(3); ui.wait(lambda: r.free is not None); assert "KB used" in r.l_cap.text() and not ui.targets.button(4).isEnabled()
    r.t.item(0, 2).setText("Keys Set One Two"); ui.wait(); assert ui.p.instruments[r.t.item(0, 0).data(Qt.UserRole)].card_name == "Keys Set One"
    r.build_to(str(tmp_path / "c.bin")); ui.wait(lambda: not ui.busy and r.card is not None); assert (tmp_path / "c.bin").stat().st_size == 8 << 20 and (tmp_path / "c.report.txt").exists() and r.card.waves[0].name == "Keys Set One"
    assert ui.target() == "card"; ui.engine.on(60); ui.engine.render(64); assert ui.engine.active == 1; ui.engine.panic()
    r.w.selectRow(1); ui.wait(); ui.engine.on(36); [ui.engine.render(512) for _ in range(4)]; assert ui.engine.active == 1
    r.t.item(0, 0).setCheckState(Qt.Unchecked); ui.wait(); assert r.stale and "changed" in r.l_w2.text()
    r.open_file(str(tmp_path / "c.bin")); ui.wait(lambda: not ui.busy); assert r.w.rowCount() == 2
    (tmp_path / "junk.bin").write_bytes(b"x" * 100); r.open_file(str(tmp_path / "junk.bin")); ui.wait(lambda: not ui.busy); assert ui.errs.pop()
    ui.map.new(False); ui.p.instruments[ui.ins.id].zones.clear(); r.preview(); ui.wait(lambda: not ui.busy); assert r.i.item(0, 0).text() == "Fix"
    ui.save(); assert len(Project.open(ui.p.folder).instruments) == 3


def test_patch_page(ui, tmp_path):
    from holley.patch import syx
    ui.lib.t.selectAll(); ui.lib.prep(); ui.wait(); ui.map.new(False); ui.wait(); ui.map.new(True); ui.wait(); w = ui.pat; ui.nav.setCurrentRow(4); ui.wait(); w.generate(); ui.wait()
    assert w.t.rowCount() == 2 and len(ui.p.patches) == 2; w.generate(); assert len(ui.p.patches) == 2; q = w.cur
    for v in range(6):                                  # every form builds and shows the stored values
        w.g.button(v).click()
        for g in range(w.gg.buttons().__len__()): w.gg.button(g).click(); assert w.w
    before = [list(x) for x in q.tones]; ui.wait(); assert w.cur.tones == before
    w.g.button(2).click(); w.gg.button(2).click(); w.w["cutoff"].setValue(64); ui.wait(); assert w.cur.t(0, "cutoff") == 64; ui.undo(); ui.wait(); assert w.cur.t(0, "cutoff") != 64; ui.redo(); ui.wait(); assert w.cur.t(0, "cutoff") == 64
    w.gg.button(0).click(); w.w["vel_lo"].setValue(90); w.w["vel_hi"].setValue(40); ui.wait(); assert (w.cur.t(0, "vel_lo"), w.cur.t(0, "vel_hi")) == (40, 40)
    w.g.button(1).click(); c = w.w["efx_type"]; c.setCurrentIndex(23); c.activated.emit(23); ui.wait(); assert w.cur.c("efx_type") == 23 and "_e7" in w.w and "_e8" not in w.w
    w.name.setText("Hello XP"); w._rename(); ui.wait(); assert w.cur.name == "Hello XP"
    w.export_one_to(str(tmp_path / "a.syx")); ui.wait(lambda: not ui.busy); (k, (com, ton)), = syx.read((tmp_path / "a.syx").read_bytes()).items(); assert k == (3, 0) and bytes(com[:8]) == b"Hello XP" and ton[0][0x51] == 64
    w.export_bank_to(str(tmp_path / "b.syx"), 10); ui.wait(lambda: not ui.busy); assert sorted(syx.read((tmp_path / "b.syx").read_bytes())) == [(17, 9), (17, 10)]
    w.num.setValue(77); ui.wait(); w.import_file(str(tmp_path / "a.syx")); ui.wait(); assert len(ui.p.patches) == 3; box = ui.findChild(type(__import__("PySide6.QtWidgets", fromlist=["QMessageBox"]).QMessageBox())); assert "100" in box.text(); box.button(box.StandardButton.Yes).click(); ui.wait(); assert ui.p.settings["card_number"] == 100
    w.package_to(str(tmp_path)); ui.wait(lambda: not ui.busy, 60); assert (w.last / "project.json").exists() and ui.target() == "card"
    (tmp_path / "bad.syx").write_bytes(b"zzz"); w.import_file(str(tmp_path / "bad.syx")); assert ui.errs.pop()
    w.new(); w.duplicate(); w.delete(); ui.wait(); assert len(ui.p.patches) == 4; ui.save(); assert Project.open(ui.p.folder).patches == ui.p.patches
