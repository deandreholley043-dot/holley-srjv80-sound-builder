"""Dry effects: an equalizer and up to eight ordered effects for one sound, with measured graphs and a fair A/B."""
from __future__ import annotations
import copy, json, math
import numpy as np
from dataclasses import replace
from PySide6.QtCore import Qt, QTimer, QPointF, QRectF, Signal
from PySide6.QtGui import QPainter, QPen, QPolygonF, QAction
from PySide6.QtWidgets import *
from .. import fx
from ..fx import color, jd
from ..fx.filters import limit
from ..loopstyles import ONESHOT
from ..recipe import carry_loop, out_rate
from .theme import *
from .widgets import SpectrumView, _small, C

BLUE = "#7FB4CC"
BAND = {"bell": "Bell", "low": "Low shelf", "high": "High shelf", "lp": "Low-pass", "hp": "High-pass", "notch": "Notch"}


class Overlay(QWidget):
    """Before and after on one time line."""
    def __init__(self): super().__init__(); self.d = []; self.setMinimumHeight(84); self.setAccessibleName("Waveform before and after")
    def set(self, d): self.d = d; self.update()              # [(label, colour, samples, seconds)]
    def paintEvent(self, _):
        p = QPainter(self); w, h = self.width(), self.height(); p.fillRect(self.rect(), C(DEEP)); _small(p); p.setPen(C(PANEL)); p.drawLine(0, h // 2, w, h // 2)
        if not self.d: return
        T = max(d[3] for d in self.d); right = w - 8
        for label, col, x, sec in self.d:
            n = max(1, int(w * sec / T)); e = np.linspace(0, len(x), n + 1).astype(int)[:-1]; lo, hi = np.minimum.reduceat(x, e), np.maximum.reduceat(x, e); c = C(col); c.setAlpha(255 if col == BLUE else 190); p.setPen(c)
            for i in range(n): p.drawLine(QPointF(i, h / 2 - hi[i] * h * .46), QPointF(i, h / 2 - lo[i] * h * .46 + .5))
        for label, col, *_ in reversed(self.d): p.setPen(C(col)); p.drawText(QRectF(0, 2, right, 16), Qt.AlignRight, label); right -= p.fontMetrics().horizontalAdvance(label) + 14


class Graph(QWidget):
    """What the chosen effect does: response, bend, or level change over time. Everything drawn here is measured or computed by the renderer itself."""
    def __init__(self): super().__init__(); self.k = None; self.c = []; self.msg = ""; self.setMinimumHeight(130); self.setAccessibleName("Effect graph")
    def set(self, kind, curves=(), msg=""): self.k, self.c, self.msg = kind, list(curves), msg; self.update()
    def paintEvent(self, _):
        p = QPainter(self); w, h = self.width(), self.height(); p.fillRect(self.rect(), C(DEEP)); _small(p); p.setRenderHint(QPainter.Antialiasing)
        if not self.c: p.setPen(C(MUTED)); p.drawText(self.rect().adjusted(16, 0, -16, 0), Qt.AlignCenter | Qt.TextWordWrap, self.msg); return
        L, B = 34, 17; W, H = w - L - 8, h - B - 8
        if self.k == "response":
            hi = max(12, 6 * math.ceil(max(np.max(y[(x > 20) & (x < 20000)]) for _, _, x, y in self.c) / 6)); lo = hi - 60; X = lambda f: L + np.log(np.maximum(f, 1) / 20) / math.log(1000) * W; Y = lambda d: 8 + (hi - np.clip(d, lo, hi)) / (hi - lo) * H
            xs, ys, clip = [(f, f"{f // 1000}k" if f >= 1000 else str(f)) for f in (50, 100, 200, 500, 1000, 2000, 5000, 10000)], [(d, f"{d:+d}" if d else "0 dB") for d in range(-60, 61, 12) if lo <= d <= hi], (20, 20000)
        elif self.k == "bend": X = lambda v: L + (v + 1) / 2 * W; Y = lambda v: 8 + (1 - np.clip(v, -1, 1)) / 2 * H; xs, ys, clip = [(-.5, ""), (0, "In"), (.5, "")], [(-.5, ""), (0, "Out"), (.5, "")], (-1, 1)
        else:
            T = max(x[-1] for *_, x, _ in self.c) or 1; m = max(6, 6 * math.ceil(max(np.abs(y).max() for *_, y in self.c) / 6)); X = lambda t: L + t / T * W; Y = lambda d: 8 + (m - np.clip(d, -m, m)) / (2 * m) * H
            xs, ys, clip = [(T * i / 4, f"{T * i / 4:.2f} s") for i in (1, 2, 3)], [(-m, f"-{m}"), (0, "0 dB"), (m, f"+{m}")], (0, T)
        for v, t in xs: q = float(X(np.array(float(v)))); p.setPen(C(PANEL)); p.drawLine(QPointF(q, 8), QPointF(q, 8 + H)); p.setPen(C(MUTED)); p.drawText(QRectF(q - 30, h - B, 60, B), Qt.AlignCenter, t)
        for v, t in ys: q = float(Y(np.array(float(v)))); p.setPen(C(LINE if not v else PANEL)); p.drawLine(QPointF(L, q), QPointF(L + W, q)); p.setPen(C(MUTED)); p.drawText(QRectF(0, q - 8, L - 4, 16), Qt.AlignRight | Qt.AlignVCenter, t)
        right = w - 10; p.setClipRect(QRectF(L, 6, W, H + 4))
        for label, col, x, y in reversed(self.c): k = (x >= clip[0]) & (x <= clip[1]); p.setPen(QPen(C(col), 1.8)); p.drawPolyline(QPolygonF([QPointF(a, b) for a, b in zip(X(x[k]), Y(y[k]))]))
        for label, col, *_ in reversed(self.c): p.setPen(C(col)); p.drawText(QRectF(0, 8, right, 16), Qt.AlignRight, label); right -= p.fontMetrics().horizontalAdvance(label) + 14


class Knob(QWidget):
    """Slider plus number for one control."""
    moved = Signal(float)
    def __init__(self, c, v):
        super().__init__(); self.c = c; H = QHBoxLayout(self); H.setContentsMargins(0, 0, 0, 0); H.setSpacing(7); self.lo = max(c.lo, 1.0) if c.log is False and c.unit == " Hz" and c.lo == 0 else c.lo
        self.s = QSlider(Qt.Horizontal, minimum=0, maximum=1000); self.b = QDoubleSpinBox(minimum=c.lo, maximum=c.hi, decimals=c.dec, suffix=c.unit, keyboardTracking=False); self.b.setGroupSeparatorShown(True); self.b.setFixedWidth(104)
        self.b.setSingleStep(max(10 ** -c.dec, (c.hi - c.lo) / 100 if not c.log else 10 ** -c.dec)); self.b.setStepType(QAbstractSpinBox.AdaptiveDecimalStepType if c.log else QAbstractSpinBox.DefaultStepType)
        if c.zero: self.b.setSpecialValueText(c.zero)
        for w in (self.s, self.b): w.setAccessibleName(c.label); w.setToolTip(c.tip)
        H.addWidget(self.s, 1); H.addWidget(self.b); self.b.setValue(v); self._slide(v); self.b.valueChanged.connect(self._typed); self.s.valueChanged.connect(self._dragged)
    def _slide(self, v): c = self.c; t = math.log(max(v, c.lo) / c.lo) / math.log(c.hi / c.lo) if c.log else (v - c.lo) / (c.hi - c.lo); self.s.blockSignals(True); self.s.setValue(round(1000 * t)); self.s.blockSignals(False)
    def _typed(self, v): self._slide(v); self.moved.emit(v)
    def _dragged(self, k): c = self.c; v = c.lo * (c.hi / c.lo) ** (k / 1000) if c.log else c.lo + (c.hi - c.lo) * k / 1000; self.b.blockSignals(True); self.b.setValue(v); self.b.blockSignals(False); self.moved.emit(self.b.value())


class FxPage(QWidget):
    def __init__(self, m):
        from .main import button, card, label, row
        super().__init__(); self.m = m; self.d = fx.rack(); self.sel = 0; self.quiet = False; self.n = 0; self.without = False; self.aid = None; self.dirty = False
        V = QVBoxLayout(self); V.setContentsMargins(0, 0, 0, 0); V.setSpacing(8); self.name = label("No sound selected", "name"); self.on = QCheckBox("Effects on"); self.on.setToolTip("Off gives back exactly the sound without effects"); self.on.clicked.connect(self._power)
        self.pre = QComboBox(); self.pre.setAccessibleName("Preset"); self.pre.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon); self.pre.setMinimumContentsLength(15); self.pre.activated.connect(self._preset); self.b_save = button("Save preset…", self._save); self.b_del = button("Delete preset", self._drop); self.b_all = QPushButton("Apply to…"); self.b_all.setToolTip("Copy this rack to other sounds"); self.menu = QMenu(self.b_all); self.b_all.setMenu(self.menu); self.menu.aboutToShow.connect(self._targets)
        h = row(self.name, QWidget(), self.on, label("Preset", "muted"), self.pre, self.b_save, self.b_del, self.b_all, stretch=False); h.setStretch(1, 1); V.addLayout(h); H = QHBoxLayout(); H.setSpacing(10); V.addLayout(H, 1)
        self.l = QListWidget(); self.l.setAccessibleName("Rack, in order"); self.l.setStyleSheet(f"QListWidget{{background:{BG};border:1px solid {LINE};border-radius:6px;outline:0}} QListWidget::item{{padding:7px 6px;border-bottom:1px solid {DEEP}}} QListWidget::item:selected{{background:{SEL}}}"); self.l.setTextElideMode(Qt.ElideRight); self.l.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.l.currentRowChanged.connect(self._pick); self.l.itemChanged.connect(self._tick)
        self.b_add = QPushButton("Add effect"); self.b_add.setObjectName("primary"); M = QMenu(self.b_add); self.b_add.setMenu(M)
        for g, t in fx.GROUPS.items():
            q = M.addMenu(t)
            for f in fx.LIST:
                if f.group == g: a = QAction(f.name, self); a.triggered.connect(lambda *_, k=f.key: self.add(k)); q.addAction(a); a.setToolTip(f.about)
        self.b_up = button("▲", lambda: self.shift(-1), tip="Earlier"); self.b_dn = button("▼", lambda: self.shift(1), tip="Later"); self.b_rm = button("Remove", self.remove); [b.setAccessibleName(t) for b, t in ((self.b_up, "Move earlier"), (self.b_dn, "Move later"))]; [b.setFixedWidth(38) or b.setStyleSheet("padding:6px 0") for b in (self.b_up, self.b_dn)]
        self.count = label("", "muted", True); self.all = QCheckBox("Apply effects to all"); self.all.setToolTip("Every sound in the same instrument gets the same effects at the same settings"); self.all.clicked.connect(self._link); self.who = label("", "muted", True); self.b_same = button("Make them the same", lambda: self.spread(self.m.p.mates(self.m.cur.id))); self.b_same.hide(); self.check = None
        f = card(label("Rack", "h"), self.l, row(self.b_add, self.b_up, self.b_dn, self.b_rm, space=5), self.count, self.all, self.who, self.b_same); f.setFixedWidth(282); f.layout().setStretch(1, 1); H.addWidget(f)
        self.sc = QScrollArea(); self.sc.setWidgetResizable(True); self.sc.setFixedWidth(364); self.sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); H.addWidget(self.sc)
        R = QVBoxLayout(); R.setSpacing(6); H.addLayout(R, 1); self.g, self.ov, self.sp = Graph(), Overlay(), SpectrumView(); self.read = label("", "muted", True); R.addWidget(self.g, 5); R.addWidget(self.read); R.addWidget(self.ov, 3); R.addWidget(self.sp, 4)
        self.ab = QButtonGroup(self); q = []
        for i, t in enumerate(("With effects", "Without")): b = QPushButton(t); b.setCheckable(True); self.ab.addButton(b, i); q.append(b)
        self.ab.button(0).setChecked(True); self.ab.idClicked.connect(self._ab); self.match = QCheckBox("Same loudness"); self.match.setToolTip("Plays both at the same loudness, so louder does not just seem better. Only for listening here; exports keep their real level."); self.match.setChecked(True); self.match.clicked.connect(lambda _: m.audition())
        self.stat = label("", "muted", True); self.b_root = button("Move the root too", self._root); self.b_root.hide(); self.b_fit = button("Fit sweep and loop", self._fit, tip="Finds the longest sweep that still leaves a clean loop after it"); self.b_fit.hide(); R.addLayout(row(label("Hear", "muted"), *q, self.match)); self.b_turn = button("Match speed to loop", self._turn, tip="Sets the nearest speed that makes whole turns in one loop, so nothing jumps"); self.b_turn.hide(); R.addLayout(row(self.b_root, self.b_fit, self.b_turn)); R.addWidget(self.stat); self.label, self.row, self.card = label, row, card
        self.t = QTimer(self, singleShot=True, interval=220, timeout=self.commit); self._fill_presets(); self._list(); self._editor()

    # ---------------------------------------------------------------- state
    def enable(self, b):
        a = bool(self.m.cur); s = 0 < self._slot() + 1; n = len(self.d["slots"])
        for w in (self.on, self.pre, self.b_save, self.l, self.sc): w.setEnabled(a)
        self._who(b)
        self.b_add.setEnabled(a and n < fx.MAX_SLOTS); self.b_rm.setEnabled(a and s); self.b_up.setEnabled(a and s and self._slot() > 0); self.b_dn.setEnabled(a and s and self._slot() < n - 1); self.b_fit.setEnabled(b); self.b_turn.setEnabled(b); self.b_all.setEnabled(a and b and bool(fx.sounding(self.d))); self.b_del.setVisible(self.pre.currentData() in self._mine())
    def refill(self):
        """Called after every project change. Only rebuilds when the rack really differs from what is on screen."""
        a = self.m.cur; aid = a.id if a else None; new = (a.recipe.fx if a else None) or fx.rack()
        if aid != self.aid or not self.dirty and new != self.d:
            self.t.stop(); self.dirty = False; same = aid == self.aid; self.aid = aid; self.d = copy.deepcopy(new); self.sel = min(self.sel, len(self.d["slots"])) if same else min(1, len(self.d["slots"])); self.name.setText(a.name if a else "No sound selected"); self._list(); self._editor()
        elif a: self.name.setText(a.name)
        self.enable(self.m.busy is None)
        if self.m.stack.currentWidget() is self: self.draw()
    def shown(self): self.refill()

    # ---------------------------------------------------------------- the same effects on the whole instrument
    def linked(self): return bool(self.m.p.settings.get("fx_all", True))
    def _who(self, b):
        P, a = self.m.p, self.m.cur; M = P.mates(a.id) if a else []; I = [i.name for i in P.instruments.values() if a and any(z.asset == a.id for z in i.zones)]; mine = fx.sounding(a.recipe.fx) if a else {}; odd = sum(fx.sounding(P.assets[i].recipe.fx) != mine for i in M)
        self.all.setChecked(self.linked()); self.all.setEnabled(b); name = I[0] if len(I) == 1 else f"{len(I)} instruments"
        t = "" if not a else "This sound is not in an instrument yet, so changes stay on it alone." if not M else f"{odd} of the {len(M)} other sounds in {name} {'have' if odd != 1 else 'has'} different effects." if odd else f"All {len(M) + 1} sounds in {name} have the same effects."
        if odd and self.linked(): t += " Your next change here copies this rack to them."
        self.who.setText(t); self.who.setStyleSheet(f"color:{WARN if odd else MUTED}"); self.b_same.setVisible(bool(odd)); self.b_same.setEnabled(b)
    def _link(self, v):
        self.m.p.settings["fx_all"] = bool(v); self.m.t_save.start(); self._who(self.m.busy is None); self.m.say("Changes here now go to every sound in the instrument" if v else "Changes here now stay on the selected sound")
    def _same(self, d, root=False):
        """Recipes that give the rest of the instrument rack d -> {id: recipe}, or None when a locked loop would have to move."""
        P = self.m.p; out = {}
        if not self.linked(): return out
        for i in P.mates(self.m.cur.id):
            b = P.assets[i]; n = fx.moved_to(d, b.recipe.fx)
            if b.loop_state == "locked" and fx.frames(n, 1000) != fx.frames(b.recipe.fx, 1000): self.m.say(f"The loop of {b.name} is locked. Unlock it in the analyzer, or untick Apply effects to all.", WARN); return None
            r = carry_loop(b.recipe, replace(b.recipe, fx=n), b.frames, b.rate); r = self._rooted(r) if root and r.pitched else r
            if r != b.recipe: out[i] = r
        return out
    def _rooted(self, r):
        v = r.root + r.cents / 100 + fx.offset(r.fx); k = int(np.clip(round(v), 0, 127)); return replace(r, fx={**r.fx, "rooted": fx.moved(r.fx)} if r.fx else r.fx, root=k, cents=round(float(np.clip((v - k) * 100, -100, 100)), 1))
    def _recheck(self, ids):
        """Check the loops of the other sounds in the background. A newer change replaces an unfinished check."""
        P = self.m.p; L = {i: P.assets[i].recipe for i in ids if P.assets[i].loop_state in ("passed", "review") and P.assets[i].recipe.looped}; todo = set(ids)
        if self.check: self.check[0].cancel = True; L = {**{i: P.assets[i].recipe for i in self.check[1] if i in P.assets and P.assets[i].recipe.looped}, **L}
        self.check = None
        if not L: self.m.say(f"Same effects on {len(todo) + 1} sounds"); return
        def work(j):
            out = {}
            for i, r in L.items():
                if j.cancel: break
                out[i] = P.check_loop(P.assets[i], r)
            return out
        def done(out):
            if job.cancel: return
            self.check = None; bad = 0
            for i, c in out.items():
                a = P.assets.get(i)
                if a and c and a.recipe == L[i] and a.loop_state in ("passed", "review"): a.loop_state = "passed" if c.passed else "review"; bad += not c.passed
            self.m.t_save.start(); self.m.lib.refill(); self.m.say(f"Same effects on {len(todo) + 1} sounds" + (f"; {bad} loop{'s need' if bad != 1 else ' needs'} another look" if bad else ", loops still pass"), WARN if bad else MINT)
        def fail(e): self.check = None; self.m.error("The effects do not work on every sound", e)
        job = self.m.run(work, done, fail=fail); self.check = (job, list(L))
    def _post(self): return self.d["eq"]["post"]
    def _slot(self): """Index into slots for the chosen row, -1 for the equalizer"""; n = len(self.d["slots"]); return (-1 if self.sel == n else self.sel) if self._post() else self.sel - 1
    def _row(self, slot): return (len(self.d["slots"]) if slot < 0 else slot) if self._post() else slot + 1
    def touch(self): """Something changed on this page"""; self.dirty = True; self.t.start()
    def commit(self):
        self.t.stop(); a = self.m.cur
        if not a or not self.dirty or a.id != self.aid: return
        self.dirty = False; d = fx.clean(self.d); d = {} if not fx.sounding(d) and not d["slots"] and d["eq"] == fx.new_eq() and not d["rooted"] else d
        if a.loop_state == "locked" and fx.frames(d, 1000) != fx.frames(a.recipe.fx, 1000): self.m.say("The loop is locked. Unlock it in the analyzer before changing the length.", WARN); self.refill(); return
        if d != a.recipe.fx:
            also = self._same(d)
            if also is None: self.refill(); return
            self.m.edit(a, also=also, fx=d)
            if also: self._recheck(also)
        else: self.draw()
        self.enable(self.m.busy is None)

    # ---------------------------------------------------------------- list
    def _list(self):
        self.quiet = True; self.l.clear(); self.on.setChecked(self.d["on"]); S = self.d["slots"]
        def item(t, on): i = QListWidgetItem(t); i.setFlags(i.flags() | Qt.ItemIsUserCheckable); i.setCheckState(Qt.Checked if on else Qt.Unchecked); i.setToolTip(t); return i
        eq = item("Equalizer", self.d["eq"]["on"] and self.d["eq"]["mode"] != "off"); L = [item(f"{n + 1}  {fx.ALL[s['fx']].name}", s["on"]) for n, s in enumerate(S)]
        for i in (L + [eq] if self._post() else [eq] + L): self.l.addItem(i)
        self.l.setCurrentRow(self.sel); self.count.setText(f"{len(S)} of {fx.MAX_SLOTS} effects. Runs from top to bottom." if S else "Add an effect, or choose a preset above."); self.quiet = False
    def _pick(self, i):
        if self.quiet or i < 0: return
        self.sel = i; self._editor(); self.enable(self.m.busy is None); self.draw()
    def _tick(self, it):
        if self.quiet: return
        r = self.l.row(it); on = it.checkState() == Qt.Checked; k = self.sel; self.sel = r; s = self._slot(); self.sel = k
        if s < 0:
            self.d["eq"]["on"] = on
            if on and self.d["eq"]["mode"] == "off": self.d["eq"]["mode"] = "three"
        else: self.d["slots"][s]["on"] = on
        self.sel = r; QTimer.singleShot(0, lambda: (self._list(), self._editor())); self.touch()
    def _power(self, v): self.d["on"] = v; self.touch()
    def add(self, k):
        if len(self.d["slots"]) >= fx.MAX_SLOTS or not self.m.cur: return
        i = self._slot() + 1 if self._slot() >= 0 else len(self.d["slots"]); self.d["slots"].insert(i, fx.new_slot(k)); self.d["name"] = ""; self.sel = self._row(i); self._changed_list()
        a = self.m.cur
        if fx.ALL[k].group == "stereo" and (a.channels == 1 or a.recipe.channels != "keep"): self.m.say("This sound is mono, so a stereo effect changes nothing", WARN)
    def remove(self):
        i = self._slot()
        if i >= 0: self.d["slots"].pop(i); self.sel = self._row(min(i, len(self.d["slots"]) - 1)); self._changed_list()
    def shift(self, by):
        S, i = self.d["slots"], self._slot(); j = i + by
        if i >= 0 and 0 <= j < len(S): S[i], S[j] = S[j], S[i]; self.sel = self._row(j); self._changed_list()
    def _changed_list(self): self._list(); self._editor(); self.touch(); self.enable(self.m.busy is None)

    # ---------------------------------------------------------------- editor
    def _editor(self):
        w = QWidget(); L = QVBoxLayout(w); L.setContentsMargins(0, 0, 6, 0); s = self._slot(); L.addWidget(self._eq() if s < 0 else self._effect(s)); L.addStretch(1); old = self.sc.takeWidget(); self.sc.setWidget(w)
        if old: old.deleteLater()
    def _effect(self, i):
        s = self.d["slots"][i]; f = fx.ALL[s["fx"]]; g = QGridLayout(); g.setVerticalSpacing(8); g.setColumnStretch(1, 1); self.knobs = {}; n = 0
        def put(c, v, fn):
            nonlocal n
            if c.choices: q = QComboBox(); [q.addItem(t, k) for k, t in c.choices]; q.setCurrentIndex(q.findData(v)); q.activated.connect(lambda _: fn(q.currentData())); q.setToolTip(c.tip); q.setAccessibleName(c.label)
            else: q = Knob(c, v); q.moved.connect(fn)
            l = self.label(c.label, "muted"); l.setToolTip(c.tip); g.addWidget(l, n, 0); g.addWidget(q, n, 1); self.knobs[c.key] = q; q.lab = l; n += 1
        def setp(k): return lambda v: (s["p"].__setitem__(k, v), self._relevant(s), self.touch())
        for c in f.params: put(c, s["p"][c.key], setp(c.key))
        put(fx.catalog.P("_mix", "Mix", 100, 0, 100, " %", 0, tip="0 % is the sound without this effect"), s["mix"], lambda v: (s.__setitem__("mix", v), self.touch())); put(fx.catalog.P("_gain", "Output", 0, -24, 12, " dB"), s["gain"], lambda v: (s.__setitem__("gain", v), self.touch()))
        self._relevant(s); return self.card(self.label(f.name, "h", True), *([self.label(f.about, "muted", True)] if f.about else []), g)
    def _relevant(self, s):
        """Hide controls that do nothing with the present choices."""
        p, k = s["p"], self.knobs; show = {}
        if "sound" in p: hot = p["sound"] == "driven"; show |= dict(drive=hot, os=hot, osc=hot)
        if "mod" in p: mv = p["mod"]; show |= dict(depth=mv != "off", up_ms=mv == "sweep", down_ms=mv == "sweep", rate=mv == "lfo", phase=mv == "lfo")
        if "mode2" in p: two = p["mode2"] != "off"; show |= dict(cutoff2=two, q2=two, route=two)
        if s["fx"] == "shifter": show["material"] = p["length"] == "keep"
        for key, v in show.items():
            if key in k: k[key].setVisible(v); k[key].lab.setVisible(v)
    def _eq(self):
        e = self.d["eq"]; P = fx.catalog.P; rate = self._rate(); top = limit(rate); lab = self.label; m = QComboBox(); [m.addItem(t, k) for k, t in (("off", "Off"), ("three", "Bass, mid, treble"), ("graphic", "10-band graphic"), ("para", "8-band parametric"))]; m.setCurrentIndex(m.findData(e["mode"])); m.setAccessibleName("Equalizer type"); self.eq_mode = m
        def mode(_): e["mode"] = m.currentData(); e["on"] = True; self._list(); self._editor(); self.touch()
        m.activated.connect(mode); pos = QComboBox(); pos.addItem("Before the effects", False); pos.addItem("After the effects", True); pos.setCurrentIndex(int(e["post"])); pos.setAccessibleName("Equalizer position")
        def place(_): s = self._slot(); e["post"] = pos.currentData(); self.sel = self._row(s); self._changed_list()
        pos.activated.connect(place); g = QGridLayout(); g.setVerticalSpacing(8); g.setColumnStretch(1, 1); self.bands = []
        def line(n, t, v, fn, c=None, ok=True): q = Knob(c or P("g", t, 0, -18, 18, " dB"), v); q.moved.connect(lambda x: (fn(x), self.touch())); q.setEnabled(ok); g.addWidget(lab(t, "muted"), n, 0); g.addWidget(q, n, 1); self.bands.append(q)
        put = lambda L, i: (lambda x: L.__setitem__(i, x)); n = 0
        if e["mode"] == "three":
            for i, t in enumerate(("Bass", "Mid", "Treble")): line(i, t, e["three"][i], put(e["three"], i))
        elif e["mode"] == "graphic":
            for i, f in enumerate(fx.GRAPHIC): line(i, f"{f:g} Hz" if f < 1000 else f"{f / 1000:g} kHz", e["graphic"][i], put(e["graphic"], i), ok=f <= top)
        elif e["mode"] == "para":
            g.setHorizontalSpacing(4)
            for i, b in enumerate(e["para"]):
                c = QCheckBox(str(i + 1)); c.setChecked(b["on"]); c.setAccessibleName(f"Band {i + 1}"); c.clicked.connect(lambda v, b=b: (b.__setitem__("on", v), self.touch())); y = QComboBox(); [y.addItem(t, k) for k, t in BAND.items()]; y.setCurrentIndex(y.findData(b["type"])); y.activated.connect(lambda _, b=b, y=y: (b.__setitem__("type", y.currentData()), self.touch())); y.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon); y.setMinimumContentsLength(4); y.setFixedWidth(98); Q = []
                for k, lo, hi, d, suf in (("f", 20, 20000, 0, ""), ("g", -18, 18, 1, ""), ("q", .1, 10, 2, "")): s = QDoubleSpinBox(minimum=lo, maximum=hi, decimals=d, suffix=suf, value=b[k], keyboardTracking=False); s.setButtonSymbols(QAbstractSpinBox.NoButtons); s.setFixedWidth(60 if k == "f" else 52); s.setStyleSheet("padding:5px 1px 5px 4px"); s.setStepType(QAbstractSpinBox.AdaptiveDecimalStepType if k != "g" else QAbstractSpinBox.DefaultStepType); s.setAccessibleName(f"Band {i + 1} " + {"f": "frequency", "g": "gain", "q": "Q"}[k]); s.valueChanged.connect(lambda v, b=b, k=k: (b.__setitem__(k, v), self.touch())); Q.append(s)
                for j, z in enumerate((c, y, *Q)): g.addWidget(z, i + 1, j)
                self.bands.append(Q)
            for j, t in enumerate(("", "Type", "Hz", "dB", "Q")): g.addWidget(lab(t, "muted"), 0, j)
            [g.setColumnStretch(j, v) for j, v in enumerate((0, 3, 3, 2, 2))]
        G = QGridLayout(); G.setColumnStretch(1, 1); G.setVerticalSpacing(8); t = Knob(P("trim", "Output", 0, -24, 12, " dB"), e["trim"]); t.moved.connect(lambda v: (e.__setitem__("trim", v), self.touch())); G.addWidget(lab("Position", "muted"), 0, 0); G.addWidget(pos, 0, 1); G.addWidget(lab("Output", "muted"), 1, 0); G.addWidget(t, 1, 1); off = e["mode"] == "off"
        note = "Bands above this sound's limit are switched off." if e["mode"] == "graphic" and fx.GRAPHIC[-1] > top else ""
        return self.card(lab("Equalizer", "h"), m, *([] if off else [g, G]), *([lab(note, "muted", True)] if note else []), *([lab("The three types keep their own settings, so you can switch between them.", "muted", True)]))
    def _rate(self): a = self.m.cur; return out_rate(a.recipe, a.rate) if a else 32000

    # ---------------------------------------------------------------- presets and batch
    def _mine(self):
        try: return {k: fx.clean(v) for k, v in json.loads(self.m.st.value("fx_presets", "{}")).items()}
        except (ValueError, TypeError, AttributeError): return {}
    def _fill_presets(self, now=None):
        self.pre.clear(); self.pre.addItem("Choose…", ""); [self.pre.addItem(k, k) for k in fx.presets()]; M = self._mine()
        if M: self.pre.insertSeparator(self.pre.count()); [self.pre.addItem(k, k) for k in sorted(M)]
        self.pre.setCurrentIndex(max(0, self.pre.findData(now or "")))
    def _preset(self, _):
        k = self.pre.currentData(); p = {**fx.presets(), **self._mine()}.get(k)
        if not p or not self.m.cur: return
        self.d = fx.moved_to(p, self.d); self.sel = self._row(0 if self.d["slots"] else -1); self._changed_list(); self.commit(); self.m.say(f"Preset {k} loaded. Undo brings the old rack back.")
    def _save(self):
        k, ok = QInputDialog.getText(self, "Save preset", "Preset name", text=self.d["name"])
        if ok and k.strip(): self.store(k.strip()[:60])
    def store(self, k):
        if k in fx.presets(): self.m.say("That name belongs to a built-in preset. Choose another.", WARN); return
        M = self._mine(); self.d["name"] = k; M[k] = fx.clean(self.d); self.m.st.setValue("fx_presets", json.dumps(M)); self._fill_presets(k); self.enable(self.m.busy is None); self.m.say(f"Preset {k} saved")
    def _drop(self): k = self.pre.currentData(); M = self._mine(); M.pop(k, None); self.m.st.setValue("fx_presets", json.dumps(M)); self._fill_presets(); self.enable(self.m.busy is None); self.m.say(f"Preset {k} deleted. Sounds that use it keep their settings.")
    def _targets(self):
        self.menu.clear(); P = self.m.p; cur = self.m.cur.id; ids = [i for i in self.m.lib.ids() if i != cur]; I = self.m.ins; z = list(dict.fromkeys(q.asset for q in I.zones if q.asset != cur)) if I else []; A = [i for i in P.assets if i != cur]
        for t, k in ((f"Sounds selected in the library ({len(ids)})", ids), (f"All sounds in {I.name} ({len(z)})" if I else "All sounds in the instrument (0)", z), (f"Every sound in the project ({len(A)})", A)): a = self.menu.addAction(t); a.setEnabled(bool(k)); a.triggered.connect(lambda *_, k=k: self.spread(k))
    def spread(self, ids):
        """Copy this rack to other sounds, then recheck every loop with the effects in place."""
        self.commit(); P = self.m.p; d = self.m.cur.recipe.fx; ids = [i for i in ids if i in P.assets]; lock = [i for i in ids if P.assets[i].loop_state == "locked" and fx.frames(d, 1000) != fx.frames(P.assets[i].recipe.fx, 1000)]; ids = [i for i in ids if i not in lock]
        if not ids or self.m.busy: return
        new = {i: carry_loop(P.assets[i].recipe, replace(P.assets[i].recipe, fx=fx.moved_to(d, P.assets[i].recipe.fx)), P.assets[i].frames, P.assets[i].rate) for i in ids}
        def work(j):
            out = {}
            for n, i in enumerate(ids):
                if not j.progress(n, len(ids)): raise InterruptedError("Cancelled")
                P.processed(P.assets[i], new[i]); out[i] = P.check_loop(P.assets[i], new[i])
            return out
        def done(out):
            self.m.checkpoint(); bad = 0
            for i, c in out.items():
                a = P.assets.get(i)
                if not a: continue
                r = new[i]; a.recipe = r
                if r.loop_style not in ONESHOT and not r.looped: r.loop_style = "oneshot"; a.loop_state = "none"
                elif c and a.loop_state in ("passed", "review"): a.loop_state = "passed" if c.passed else "review"; bad += not c.passed
            self.m.changed(); self.m.wave.reload(True); self.m.say(f"Rack copied to {len(out)} sounds" + (f"; {bad} loops need another look" if bad else ", loops still pass" if any(out.values()) else "") + (f"; {len(lock)} with locked loops skipped" if lock else ""), WARN if bad else MINT)
        self.m.run(work, done, "Applying the effects", fail=lambda e: self.m.say("Cancelled. Nothing was changed.", WARN) if isinstance(e, InterruptedError) else self.m.error("The effects could not be applied", e), exclusive=True)

    # ---------------------------------------------------------------- listening
    def _ab(self, i): self.without = bool(i); self.m.audition()
    def heard(self, r, a):
        """Recipe to play: the current one, or the same without effects."""
        if not self.without: return r
        v = r.root + r.cents / 100 - (r.fx or {}).get("rooted", 0.0); k = int(np.clip(round(v), 0, 127)); return carry_loop(r, replace(r, fx={}, root=k, cents=(v - k) * 100), a.frames, a.rate)
    def _root(self):
        self.commit(); a = self.m.cur; also = self._same(a.recipe.fx, True)
        if also is None: return
        n = self._rooted(a.recipe); self.d["rooted"] = n.fx["rooted"]; self.m.edit(a, also=also, fx=n.fx, root=n.root, cents=n.cents); self.m.say("Root moved to follow the pitch" + (f" on {len(also) + 1} sounds" if also else ""))

    def _turn(self):
        self.commit(); a = self.m.cur; r = a.recipe; sec = (r.loop_end - r.loop_start) / out_rate(r, a.rate); self.d = fx.fit_turns(self.d, sec); self._editor(); self.touch(); self.commit(); self.m.say(f"Speed matched to the {sec:.2f} s loop. A longer loop allows slower movement.")
    def _fit(self):
        from .main import apply_loop
        self.commit(); a = self.m.cur; r = replace(a.recipe); P = self.m.p; t0 = fx.sweep_time(r.fx)
        def done(v):
            if a.recipe != r: return
            if not v: self.m.say("No clean loop fits after this sweep. Hold the note longer when sampling, or sweep with the synth's filter in the four-tone patch editor.", WARN); return
            d, l = v; n = replace(r); apply_loop(n, l, out_rate(r, a.rate)); also = self._same(d)
            if also is None: return
            self.m.edit(a, "passed", also=also, fx=d, loop_start=n.loop_start, loop_end=n.loop_end, loop_style=n.loop_style, crossfade_ms=n.crossfade_ms); self.m.say(f"The sweep now takes {fx.sweep_time(d):.2f} s" + (f" instead of {t0:.2f} s" if fx.sweep_time(d) < t0 - .005 else "") + ", and the loop starts after it. For longer sweeps, use the filter in the four-tone patch editor.")
            if also: self._recheck(also)
        self.m.run(lambda j: P.fit_sweep(a, r, j.progress), done, "Fitting the sweep and the loop", fail=lambda e: self.m.say("Cancelled", WARN) if isinstance(e, InterruptedError) else self.m.error("The sweep could not be fitted", e), exclusive=True)

    # ---------------------------------------------------------------- graphs
    def draw(self):
        a = self.m.cur; self.n += 1; n = self.n
        if not a: self.g.set(None, msg="Select a sound in the library"); self.ov.set([]); self.sp.set([]); self.read.setText(""); self.stat.setText(""); return
        P = self.m.p; r = replace(a.recipe); i = self._slot(); d = copy.deepcopy(self.d); rate = out_rate(r, a.rate)
        def work(_):
            from ..analysis import levels, spectrum
            r0 = carry_loop(r, replace(r, fx={}), a.frames, a.rate); x, y = P.processed(a, r0), P.processed(a, r); g = self._graph(d, i, rate, x); s = {"b": spectrum(x, rate), "a": spectrum(y, rate)}; return g, x.mean(1), y.mean(1), s, levels(x, rate), levels(y, rate), P.check_loop(a, r) if r.looped else None
        def done(v):
            if n != self.n: return
            (kind, curves, msg, read), x, y, s, l0, l1, chk = v; self.g.set(kind, curves, msg); self.read.setText(read); self.ov.set([("Before", BLUE, x, len(x) / rate), ("After", MINT, y, len(y) / rate)]); self.sp.set([("After", MINT, *s["a"]), ("Before", BLUE, *s["b"])])
            t = [f"Peak {round(l0['peak_db'], 1) + 0.0:.1f} → {round(l1['peak_db'], 1) + 0.0:.1f} dB", f"average {l0['rms_db']:.1f} → {l1['rms_db']:.1f} dB"]; warn = l1["true_peak_db"] > -.1
            if warn: t.append("too loud, lower an Output")
            if "stereo_correlation" in l1: t.append(f"left/right match {l1['stereo_correlation']:+.2f}" + (", will thin out in mono" if l1["stereo_correlation"] < 0 else "")); warn |= l1["stereo_correlation"] < 0
            if chk:
                t.append("loop still passes" if chk.passed else "loop needs another look: " + chk.failures[-1 if "still moving" in chk.failures[-1] else 0]); warn |= not chk.passed
                if a.recipe == r and a.loop_state in ("passed", "review") and (a.loop_state == "passed") != chk.passed and fx.sounding(r.fx): a.loop_state = "passed" if chk.passed else "review"; self.m.t_save.start(); self.m.lib.refill()
            self.b_fit.setVisible(bool(chk and any('still moving' in f for f in chk.failures) and any(s['p'].get('mod') == 'sweep' for s in fx.sounding(r.fx).get('slots', []))))
            self.b_turn.setVisible(bool(chk and any('still moving' in f for f in chk.failures) and fx.turns(r.fx) and self.b_fit.isHidden()))
            s_ = fx.offset(r.fx); s_ = 0 if abs(s_) < .005 else s_; self.b_root.setVisible(bool(s_) and r.pitched)
            if s_ and self.b_root.isVisible(): t.append(f"plays {s_:+.2f} semitones from its key")
            self.stat.setText(", ".join(t) + "."); self.stat.setStyleSheet(f"color:{WARN if warn else MUTED}")
        def fail(e):
            if n == self.n: self.g.set(None, msg=str(e)); self.ov.set([]); self.sp.set([]); self.read.setText(""); self.stat.setText(str(e)); self.stat.setStyleSheet(f"color:{ERR}")
        self.m.run(work, done, fail=fail)

    @staticmethod
    def _graph(d, i, rate, x):
        """-> (kind, curves, message, text). Uses the renderer's own code."""
        eq = d["eq"] if d["eq"]["mode"] != "off" else None
        if i < 0: return ("response", [("Equalizer", MINT, *fx.response([], eq, rate))], "", "") if eq else (None, [], "The equalizer is off. Choose a type to switch it on.", "")
        s = copy.deepcopy(d["slots"][i]); f = fx.ALL[s["fx"]]; p = s["p"]
        if f.group in ("curtis", "filter", "clean") or s["fx"] in ("jdspec", "jdphase"):
            s["on"] = True; q, y = fx.response([s], None, rate); c = [("Response", MINT, q, y)]; k = (q > 20) & (q < limit(rate)); j = int(np.argmax(np.where(k, y, -999))); read = ""
            if p.get("mod", "off") != "off" and p["depth"]:
                e = copy.deepcopy(s); e["p"]["cutoff"] = float(np.clip(p["cutoff"] * 2 ** p["depth"], 20, 14000)); e["p"].update({"cutoff2": float(np.clip(p["cutoff2"] * 2 ** p["depth"], 20, 14000))} if "cutoff2" in p else {}); c[0] = ("Start", MINT, q, y); c.append(("Furthest point", WARN, *fx.response([e], None, rate)))
            if s["fx"] == "jdphase" and p["depth"]:
                e = copy.deepcopy(s); e["p"]["manual"] = float(np.clip(p["manual"] * 2 ** (jd.PHASE_OCT * p["depth"] / 100), 50, 15000)); c[0] = ("Start", MINT, q, y); c.append(("Furthest point", WARN, *fx.response([e], None, rate)))
            if f.group == "curtis": lo = y[1 if p.get("mode", "lp") == "lp" else -8]; read = f"Measured: highest point {y[j]:+.1f} dB at {q[j]:,.0f} Hz" + (f", low end {y[2]:+.1f} dB" if p.get("mode", "lp") == "lp" else "")
            return "response", c, "", read
        v = np.linspace(-1, 1, 1601)
        if s["fx"] == "jddist": y = jd.curve(p)(v); return "bend", [("Bend", MINT, v, y / np.abs(y).max())], "", "How the level going in becomes the level coming out"
        if f.group == "analog":
            fn = color.curve(s["fx"], p); y = fn(v * color.gain(p.get("drive", 0))); return "bend", [("Bend", MINT, v, y / np.abs(y).max())], "", "How the level going in becomes the level coming out"
        if s["fx"] in ("bit8", "bit12", "crusher", "digsat"):
            g = color.gain(p["drive"]); z = min(1.0, 8 / 2 ** (int(p["bits"]) - 1) / g) if s["fx"] != "digsat" else 1.0; v = v * z; y = np.clip(v * g, -1, 1) if s["fx"] == "digsat" else np.tanh(v * g) if p.get("clip") == "on" else v * g; y = color.quantize(y, p["bits"]); y = y / np.abs(y).max() if s["fx"] == "digsat" else y / g; return "bend", [("Steps", MINT, v / z, y / z)], "", f"{2 ** int(p['bits']):,} levels" + (", zoomed in on the 16 around silence" if z < 1 else "")
        if f.group == "dynamics":
            y = x
            for q in d["slots"][:i]: y = fx.run_slot(y, rate, q) if q["on"] and not fx.tape(q) else y
            s["mix"], s["gain"] = 100.0, 0.0; z = fx.run_slot(y, rate, s); n = max(64, len(y) // 400); m = max(1, len(y) // n); e = lambda u: 10 * np.log10((u[:m * n] ** 2).mean(axis=1).reshape(m, n).mean(axis=1) + 1e-12)
            if len(y) < n: return None, [], "The sound is too short to graph", ""
            a, b = e(y), e(z); k = np.where(a > a.max() - 90, b - a, 0); return "level", [("Level change", MINT, np.arange(m) * n / rate, k)], "", f"Measured on this sound: {k.min():+.1f} to {k.max():+.1f} dB"
        return None, [], "Compare Before and After below", ""
