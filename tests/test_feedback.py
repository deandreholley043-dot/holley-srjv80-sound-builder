"""The report for Claude: what is in it, that it can be run again, and the rating controls."""
import json, zipfile
from pathlib import Path
import pytest
from PySide6.QtWidgets import QFileDialog
from holley import feedback
from holley.project import Project, ProjectError
from tests.test_ui import ui, pick      # noqa: F401  (fixture)


def loops(ui): ui.lib.t.selectAll(); ui.lib.batch_loops(); ui.wait(lambda: not ui.busy)
def first(ui, name): return next(a for a in ui.p.assets.values() if name in a.name)


def test_report_holds_decisions_changes_and_ratings(ui, tmp_path):
    loops(ui); a = pick(ui, "Organ"); ui.edit(a, "manual", loop_start=a.recipe.loop_start + 3000, root=a.recipe.root + 1); a.rating, a.note = "loop", "too early"; ui.wait()
    f, = feedback.write(ui.p, list(ui.p.assets), tmp_path, "pads loop early"); d = feedback.read(f); S = {s["name"]: s for s in d["sounds"]}; assert len(S) == 7 and d["comment"] == "pads loop early" and d["sounds_total"] == 7
    s = S[a.name]; assert s["rating"] == "loop" and s["note"] == "too early" and {"loop moved", "root or tuning"} <= set(s["changed"]) and s["app_chose"]["root"] == a.recipe.root - 1 and s["user_has"]["recipe"]["loop_start"] == a.recipe.loop_start
    assert S["Demo Bass E1"]["changed"] == [] and S["Demo Bass E1"]["user_has"]["loop_check"]["passed"]
    with zipfile.ZipFile(f) as z: text = z.read("report.json").decode(); assert all(z.read(q["file"]) == ui.p.path(first(ui, q["name"])).read_bytes() for q in d["sounds"])
    assert str(Path.home()) not in text and str(ui.p.folder) not in text and "holley-demo-" not in text and not list(tmp_path.glob("*.part"))


def test_report_runs_again_and_shows_differences(ui, tmp_path, monkeypatch, capsys):
    loops(ui); first(ui, "Pad").rating = "loop"; f, = feedback.write(ui.p, list(ui.p.assets), tmp_path); p, pairs = feedback.load([f], tmp_path / "again.holley")
    assert len(pairs) == 7 and all(a.recipe.to_dict() == first(ui, a.name).recipe.to_dict() and a.rating == first(ui, a.name).rating for a, _ in pairs) and not any(w for *_, w in feedback.compare(p, pairs))
    monkeypatch.setattr(Project, "find_loops", lambda *a, **k: []); rows = {n: w for n, _, w in feedback.compare(p, pairs)}; assert "-> none" in rows["Demo Organ C3"][0]
    assert feedback.main([str(f)]) == 0 and "of 7 sounds changed" in capsys.readouterr().out


def test_large_reports_split_and_cancel_cleanly(ui, tmp_path, monkeypatch):
    monkeypatch.setattr(feedback, "PART", 600_000); ids = list(ui.p.assets); L = feedback.write(ui.p, ids, tmp_path); assert len(L) > 1
    got = [s for f in L for s in feedback.read(f)["sounds"]]; assert [s["number"] for s in got] == list(range(1, 8)) and feedback.load(L, tmp_path / "x.holley")[0].name
    d = tmp_path / "c"; d.mkdir()
    with pytest.raises(InterruptedError): feedback.write(ui.p, ids, d, progress=lambda i, n: i < 3)
    assert not list(d.iterdir())


def test_without_recordings_and_damage(ui, tmp_path):
    f, = feedback.write(ui.p, list(ui.p.assets)[:2], tmp_path, audio=False); assert zipfile.ZipFile(f).namelist() == ["report.json", "READ ME.txt"]
    with pytest.raises(ProjectError): feedback.load([f], tmp_path / "x.holley")
    with pytest.raises(ProjectError): feedback.write(ui.p, [], tmp_path)
    d = feedback.read(f); d["format"] = 99
    with zipfile.ZipFile(tmp_path / "new.zip", "w") as z: z.writestr("report.json", json.dumps(d))
    with pytest.raises(ProjectError): feedback.read(tmp_path / "new.zip")


def test_rating_controls_and_dialog(ui, tmp_path, monkeypatch):
    L = ui.lib; L.t.selectAll(); L.rate.setCurrentIndex(L.rate.findData("clicks")); L.rate.activated.emit(0); ui.wait(); assert all(a.rating == "clicks" for a in ui.p.assets.values()); ui.undo(); ui.wait(); assert not any(a.rating for a in ui.p.assets.values()); ui.redo(); ui.wait()
    a = pick(ui, "Pad"); L.note.setText("thin"); L.note.editingFinished.emit(); ui.wait(); assert a.note == "thin"; ui.save(); b = Project.open(ui.p.folder).assets[a.id]; assert (b.rating, b.note) == ("clicks", "thin")
    L.t.clearSelection(); L.t.selectRow(0); ui.wait(); monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(tmp_path)); L.report(); D = L.dlg; assert D.n.value() == 7 and D.which.count() == 1; D.n.setValue(3); assert D.info.text().startswith("3 sounds, 3 rated"); D._save(); ui.wait(lambda: not ui.busy)
    f, = tmp_path.glob("Holley report*.zip"); assert len(feedback.read(f)["sounds"]) == 3 and "Attach it" in ui.l_status.text()
    L.f.setCurrentIndex(L.f.findData("unrated")); assert L.t.rowCount() == 0; L.f.setCurrentIndex(L.f.findData("bad")); assert L.t.rowCount() == 7


def test_older_projects_open_unrated(ui):
    ui.save(); f = ui.p.folder / "project.json"; d = json.loads(f.read_text("utf-8")); [(q.pop("rating"), q.pop("note")) for q in d["assets"]]; f.write_text(json.dumps(d), "utf-8"); assert all(a.rating == a.note == "" for a in Project.open(ui.p.folder).assets.values())
