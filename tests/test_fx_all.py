"""Apply effects to all: one rack for every sound of an instrument, in one undo step, down to the exported files."""
import json
import numpy as np
from holley import fx
from holley.project import Project
from holley.recipe import render
from holley.card import plan
from holley.wavio import read_wav
from tests.test_ui import ui, pick      # noqa: F401  (fixture)

heard = lambda p, k: fx.sounding(p.assets[k].recipe.fx)


def linked(ui, find=True):
    """The four pitched demo sounds as one instrument, with the effects page open."""
    ui.lib.t.selectAll()
    if find: ui.lib.batch_loops(); ui.wait(lambda: not ui.busy)
    ui.goto(ui.map); ui.map.new(False); ui.wait(); I = ui.ins; ids = list(dict.fromkeys(z.asset for z in I.zones)); ui.select(ids[0]); ui.goto(ui.fxp); ui.wait(); return I, ids


def settle(ui): ui.wait(lambda: not ui.fxp.t.isActive() and not ui.fxp.check and not ui.busy, 60)


def test_every_sound_gets_the_rack_in_one_undo(ui):
    I, ids = linked(ui); P = ui.fxp; other = [k for k in ui.p.assets if k not in ids]; assert P.all.isChecked() and len(ids) > 2
    P.add("jddist"); P.knobs["drive"].b.setValue(70); settle(ui)
    assert all(heard(ui.p, k) == heard(ui.p, ids[0]) != {} for k in ids) and not any(heard(ui.p, k) for k in other) and not ui.p.odd_effects(I)
    for k in ids:
        a = ui.p.assets[k]
        if a.loop_state in ("passed", "review"): assert (a.loop_state == "passed") == ui.p.check_loop(a).passed
    ui.undo(); ui.wait(); assert not any(heard(ui.p, k) for k in ids); ui.redo(); ui.wait(); assert all(heard(ui.p, k) for k in ids)


def test_off_keeps_changes_on_one_sound(ui):
    I, ids = linked(ui, False); P = ui.fxp; P.all.click(); P.add("tube"); settle(ui); assert heard(ui.p, ids[0]) and not any(heard(ui.p, k) for k in ids[1:]) and ui.p.odd_effects(I) == [ids[0]] and "different effects" in P.who.text()
    ui.goto(ui.map); ui.wait(); assert "different effects" in ui.map.msg.text(); ui.goto(ui.fxp); ui.save(); assert Project.open(ui.p.folder).settings["fx_all"] is False
    P.b_same.click(); settle(ui); assert not ui.p.odd_effects(I) and P.b_same.isHidden()


def test_pitch_and_roots_move_together(ui):
    I, ids = linked(ui, False); P = ui.fxp; f = {k: ui.p.assets[k].recipe.f0 for k in ids}; root = {k: ui.p.assets[k].recipe.root for k in ids}; P.add("shifter"); P.knobs["semi"].b.setValue(3); settle(ui); ui.wait(lambda: not P.b_root.isHidden()); P.b_root.click(); settle(ui)
    for k in ids: r = ui.p.assets[k].recipe; assert r.root == root[k] + 3 and abs(r.f0 / f[k] / 2 ** .25 - 1) < 1e-3 and abs(fx.offset(r.fx)) < 1e-9


def test_locked_loop_stops_a_length_change_for_all(ui):
    I, ids = linked(ui); b = next(ui.p.assets[k] for k in ids[1:] if ui.p.assets[k].recipe.looped); b.loop_state = "locked"; P = ui.fxp
    P.d["slots"].append(fx.new_slot("shifter", semi=5.0, length="tape")); P._changed_list(); settle(ui); assert not any(heard(ui.p, k) for k in ids) and b.name in ui.l_status.text()


def test_quick_changes_end_on_the_last_one(ui):
    I, ids = linked(ui); P = ui.fxp; P.add("jdspec")
    for v in (3, 6, 9): P.knobs["b3"].b.setValue(v); P.commit()
    settle(ui); assert {ui.p.assets[k].recipe.fx["slots"][0]["p"]["b3"] for k in ids} == {9.0}


def test_exports_hold_the_same_effect(ui, tmp_path):
    I, ids = linked(ui); P = ui.fxp; P.add("jddist"); settle(ui); d = ui.p.export_sfz(I, tmp_path, bits=32); m = json.loads(next(d.glob("*.manifest.json")).read_text("utf-8")); racks = [fx.sounding(f["recipe"]["fx"]) for f in m["files"]]; assert len(racks) == len(ids) and all(q == racks[0] != {} for q in racks)
    for f in m["files"]:
        a = next(a for a in ui.p.assets.values() if a.name == f["name"]); y = read_wav(d / f["file"]).samples; dry = render(ui.p.original(a), a.rate, type(a.recipe).from_dict({**a.recipe.to_dict(), "fx": {}})); n = min(len(y), len(dry), 20000); assert np.abs(y[:n] - dry[:n]).max() > 1e-3


def test_card_warns_about_a_mix(ui):
    I, ids = linked(ui, False); warned = lambda: any(q.level == "warning" and "different effects" in q.text for q in plan(ui.p)["issues"])
    assert not warned(); ui.p.assets[ids[0]].recipe.fx = fx.rack(fx.new_slot("tube")); assert warned()


def test_older_project_with_different_racks_starts_unlinked(ui):
    I, ids = linked(ui, False); f = ui.p.folder / "project.json"
    def reopen(): ui.save(); d = json.loads(f.read_text("utf-8")); d["settings"].pop("fx_all"); f.write_text(json.dumps(d), "utf-8"); return Project.open(ui.p.folder).settings["fx_all"]
    assert reopen() is True; ui.p.assets[ids[0]].recipe.fx = fx.rack(fx.new_slot("tube")); assert reopen() is False
