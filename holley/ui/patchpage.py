"""XP-30 patches: generate from card instruments, edit every parameter, export SYX and the full package."""
from __future__ import annotations
import copy, uuid
from pathlib import Path
from PySide6.QtCore import Qt, QPointF, QSignalBlocker, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import *
from ..card import CardError
from ..card.build import velocity_layers, options, card_name
from ..package import export_package, finished_patches, plan_use, write_bank, write_single
from ..patch import efx, syx
from ..patch.model import BUILT_IN, OFFICIAL, Patch, from_instrument
from ..patch.params import COMMON, TONE, C, T, get, put
from ..project import safe_name
from .theme import DEEP, ERR, LINE, MINT, MUTED, TEXT, WARN
from .widgets import _small

GROUPS = list(dict.fromkeys(p.group for p in TONE)); ENV = {"Pitch": "penv", "Filter (TVF)": "fenv", "Level (TVA)": "aenv"}


class EnvView(QWidget):
    """The four-stage envelope as the numbers describe it; the time axis is only proportional."""
    def __init__(self): super().__init__(); self.v = None; self.setFixedHeight(84); self.setAccessibleName("Envelope shape")
    def set(self, times, levels, lo, hi, start): self.v = (times, levels, lo, hi, start); self.update()
    def paintEvent(self, _):
        p = QPainter(self); w, h = self.width(), self.height(); p.fillRect(self.rect(), QColor(DEEP)); _small(p)
        if not self.v: return
        T_, L, lo, hi, s = self.v; x = 0; pts = [(0, s)]; hold = 60; tot = sum(T_) + hold + 8
        for i in range(4):
            if i == 3: pts.append((x + hold, pts[-1][1])); x += hold
            x += T_[i] + 2; pts.append((x, L[i]))
        Y = lambda v: 8 + (h - 26) * (1 - (v - lo) / (hi - lo)); X = lambda t: 6 + t / tot * (w - 12); p.setPen(QColor(LINE)); z = Y(0 if lo < 0 else lo); p.drawLine(QPointF(0, z), QPointF(w, z))
        off = X(pts[4][0]); p.setPen(QPen(QColor(MUTED), 1, Qt.DashLine)); p.drawLine(QPointF(off, 4), QPointF(off, h - 16)); p.drawText(QPointF(off + 4, h - 4), "Key released")
        p.setRenderHint(QPainter.Antialiasing); p.setPen(QPen(QColor(MINT), 1.8)); p.drawPolyline(QPolygonF([QPointF(X(a), Y(b)) for a, b in pts]))


class ParamSpin(QSpinBox):
    def __init__(self, p): super().__init__(); self.p = p; self.setRange(p.lo, p.hi); self.setKeyboardTracking(False); self.setAccessibleName(p.label)
    def textFromValue(self, v): return self.p.text(v)
    def valueFromText(self, t):
        from ..sfz import parse_key
        try: return parse_key(t) if self.p.note else round(float(t) / self.p.scale) - self.p.offset
        except ValueError: return self.value()
    def validate(self, t, pos):
        from PySide6.QtGui import QValidator
        try:
            from ..sfz import parse_key
            v = parse_key(t) if self.p.note else round(float(t) / self.p.scale) - self.p.offset; return (QValidator.Acceptable if self.p.lo <= v <= self.p.hi else QValidator.Intermediate, t, pos)
        except ValueError: return (QValidator.Intermediate if len(t) < 5 else QValidator.Invalid, t, pos)


class PatchPage(QWidget):
    def __init__(self, m):
        from .main import button, card, label, row, table
        super().__init__(); self.m = m; self.cur = None; self.view = "Patch"; self.group = GROUPS[0]; self.key = None; self.w = {}; self.quiet = False; V = QVBoxLayout(self); V.setContentsMargins(0, 0, 0, 0); V.setSpacing(8)
        self.b_pkg = button("Export package…", self.package, True, "BIN, SYX, dry WAV, SFZ, CSV map, editable project and report in one folder"); self.b_gen = button("Make from instruments", self.generate, tip="One patch for each instrument that is ticked for the card and has no patch yet"); self.b_new = button("New", self.new); self.b_dup = button("Duplicate", self.duplicate); self.b_del = button("Delete", self.delete)
        self.b_imp = button("Import SYX…", self.import_syx, tip="Bring in XP-30 or JV-1080 patches, or check the board number from a dump"); self.b_one = button("Export patch…", self.export_one, tip="For the temporary area: hear it without saving anything on the synth"); self.b_bank = button("Export bank…", self.export_bank, tip="For USER memory: overwrites the USER patches you choose")
        V.addLayout(row(self.b_gen, self.b_new, self.b_dup, self.b_del, QWidget(), self.b_imp, self.b_one, self.b_bank, self.b_pkg, stretch=False, space=7)); V.itemAt(0).layout().setStretch(4, 1)
        self.num = QSpinBox(minimum=1, maximum=127, keyboardTracking=False); self.num.setAccessibleName("Board number"); self.num.setToolTip("Patches find a card by this number, not by its slot. The BIN and the SYX must use the same one."); self.num.valueChanged.connect(lambda v: self._setting("card_number", v))
        self.slot = QComboBox(); self.slot.addItem("EXP-D", "D"); self.slot.addItem("EXP-E", "E"); self.slot.setToolTip("Used in the installation report. The patches work in either slot."); self.slot.activated.connect(lambda _: self._setting("card_slot", self.slot.currentData())); self.dev = QSpinBox(minimum=1, maximum=32, keyboardTracking=False); self.dev.setAccessibleName("Device ID"); self.dev.setToolTip("Must match SYSTEM/MIDI Device ID on the XP-30. 17 is the factory setting."); self.dev.valueChanged.connect(lambda v: self._setting("device_id", v)); self.l_num = label("", "muted")
        V.addWidget(card(row(label("Board number", "muted"), self.num, label("Slot", "muted"), self.slot, label("Device ID", "muted"), self.dev, self.l_num)))
        H = QHBoxLayout(); H.setSpacing(12); V.addLayout(H, 1); self.t = table(["No.", "Patch", "Tones"], 1); self.t.setSelectionMode(QAbstractItemView.SingleSelection); self.t.setFixedWidth(270); self.t.setAccessibleName("Patches"); self.t.itemSelectionChanged.connect(self._sel); H.addWidget(self.t)
        R = QVBoxLayout(); R.setSpacing(8); H.addLayout(R, 1); self.name = QLineEdit(); self.name.setMaxLength(12); self.name.setFixedWidth(150); self.name.setAccessibleName("Patch name"); self.name.editingFinished.connect(self._rename); self.g = QButtonGroup(self); b = []
        for i, t in enumerate(("Patch", "Effects", "Tone 1", "Tone 2", "Tone 3", "Tone 4")): q = QPushButton(t); q.setCheckable(True); self.g.addButton(q, i); b.append(q)
        self.g.button(0).setChecked(True); self.g.idClicked.connect(self._view); self.bar = QWidget(); a = QVBoxLayout(self.bar); a.setContentsMargins(0, 0, 0, 0); a.addLayout(row(self.name, *b, space=6)); R.addWidget(self.bar)
        self.gg = QButtonGroup(self); b = []
        for i, t in enumerate(GROUPS): q = QPushButton(t); q.setCheckable(True); self.gg.addButton(q, i); b.append(q)
        self.gg.button(0).setChecked(True); self.gg.idClicked.connect(self._group); self.gbar = QWidget(); a = QVBoxLayout(self.gbar); a.setContentsMargins(0, 0, 0, 0); a.addLayout(row(*b, space=6)); R.addWidget(self.gbar)
        self.env = EnvView(); R.addWidget(self.env); self.sc = QScrollArea(); self.sc.setWidgetResizable(True); R.addWidget(self.sc, 1)
        self.help = label("", "muted", True); V.addWidget(self.help)

    # ---- state
    def enable(self, b):
        P = self.m.p; h = bool(self.cur); on = [i for i in P.instruments.values() if i.on_card and i.zones]
        for w, v in ((self.b_gen, bool(on)), (self.b_new, len(P.patches) < 128), (self.b_dup, h and len(P.patches) < 128), (self.b_del, h), (self.b_imp, True), (self.b_one, h), (self.b_bank, bool(P.patches)), (self.b_pkg, bool(on)), (self.num, True), (self.slot, True), (self.dev, True), (self.sc, h), (self.bar, h), (self.gbar, h)): w.setEnabled(b and v)
    def _setting(self, k, v):
        if self.quiet or self.m.p.settings[k] == v: return
        self.m.checkpoint(); self.m.p.settings[k] = v; self.m.changed(False)
    def refill(self):
        P = self.m.p; L = list(P.patches.values()); s = P.settings; self.cur = P.patches.get(self.cur.id) if self.cur else None; self.cur = self.cur or (L[0] if L else None); self.quiet = True; self.num.setValue(s["card_number"]); self.slot.setCurrentIndex(self.slot.findData(s["card_slot"])); self.dev.setValue(s["device_id"]); n = s["card_number"]
        t, c = (f"{n} is {BUILT_IN[n]}. Choose another number.", ERR) if n in BUILT_IN else (f"{n} belongs to a Roland board. Fine unless you own it.", WARN) if n in OFFICIAL else ("Confirm this number once on your XP-30 (see the report)", MUTED); self.l_num.setText(t); self.l_num.setStyleSheet(f"color:{c}")
        self.t.setRowCount(len(L)); from .main import cell
        for r, q in enumerate(L):
            k = sum(x[0] for x in q.tones)
            for i, x in enumerate((cell(f"{r + 1:03d}", MUTED), cell(q.name, data=q.id), cell(f"{k} on" if k else "None", MUTED if k else WARN))): self.t.setItem(r, i, x)
            if q is self.cur: self.t.selectRow(r)
        self.quiet = False
        self.help.setText("Tick instruments on the ROM build page, then choose Make from instruments." if not L else "Card preview plays the raw waves. The filter, envelopes and effects you set here are only heard on the synth."); self.form(); self.enable(self.m.busy is None)
    def _sel(self):
        if self.quiet or self.t.currentRow() < 0: return
        self.cur = self.m.p.patches[self.t.item(self.t.currentRow(), 1).data(Qt.UserRole)]; self.form(); self.enable(self.m.busy is None)
    def _view(self, i): self.view = self.g.button(i).text(); self.form()
    def _group(self, i): self.group = GROUPS[i]; self.form()
    @property
    def tone(self): return int(self.view[-1]) - 1 if self.view.startswith("Tone") else None

    # ---- the form
    def form(self):
        q, t = self.cur, self.tone; self.gbar.setVisible(t is not None); self.name.setText(q.name if q else ""); key = (q.id, self.view, self.group if t is not None else "", q.c("efx_type") if self.view == "Effects" else 0, t is not None and bool(q.links[t]), self._cols()) if q else None; self.env.setVisible(bool(q) and t is not None and self.group in ENV)
        if key != self.key: self.key = key; self._make()
        if q: self._values()
    def _cols(self): return max(2, min(3, self.sc.width() // 270))
    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.key and self.key[-1] != self._cols(): self.form()
    def _make(self):
        from .main import label
        self.w = {}; f = QWidget(); f.setObjectName("page"); G = QGridLayout(f); G.setContentsMargins(0, 0, 8, 0); G.setHorizontalSpacing(8); G.setVerticalSpacing(8); q, t = self.cur, self.tone; cols = self._cols(); items = []
        if q:
            if t is None: items = [(p.key, p.label, p) for p in COMMON if p.group == self.view]
            else: items = [(p.key, p.label, p) for p in TONE if p.group == self.group and not (q.links[t] and p.key in ("group", "group_id", "wave"))]      # filled in from the card at export
            if t is not None and self.group == "Wave": items.insert(1, ("_link", "Card wave", None)); 
            if self.view == "Effects": k = next(i for i, x in enumerate(items) if x[0] == "efx_type") + 1; items[k:k] = [(f"_e{i}", x["name"], x) for i, x in enumerate(efx.TYPES[q.c("efx_type")][1])]
        for n, (k, text, p) in enumerate(items):
            if k == "_link": w = QComboBox(); w.activated.connect(lambda _: self._link())
            elif k[0] == "_":
                i = int(k[2:])
                if p["words"]: w = QComboBox(); w.addItems(p["words"]); w.activated.connect(lambda v, i=i: self._efx(i, v))
                else: w = QSpinBox(); w.setRange(p["offset"], p["hi"] + p["offset"]); w.setKeyboardTracking(False); w.valueChanged.connect(lambda v, i=i, o=p["offset"]: self._efx(i, v - o))
            elif p.words: w = QComboBox(); w.addItems(p.words); w.activated.connect(lambda v, p=p: self._set(p, v + p.lo))
            else: w = ParamSpin(p); w.valueChanged.connect(lambda v, p=p: self._set(p, v))
            if isinstance(w, QComboBox): w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon); w.setMinimumContentsLength(8)
            w.setAccessibleName(text); w.setMinimumWidth(92); self.w[k] = w; r, c = divmod(n, cols); l = label(text, "muted"); l.setBuddy(w); G.addWidget(l, r, 2 * c); G.addWidget(w, r, 2 * c + 1); G.setColumnStretch(2 * c + 1, 1)
        G.setRowStretch(G.rowCount(), 1); self.sc.setWidget(f)
    def _links(self): return [([i.id, n], card_name(i, f" v{n + 1}" if len(L) > 1 else "") + (f"  (velocity {a}-{b})" if len(L) > 1 else "")) for i in self.m.p.instruments.values() if i.on_card and i.zones for L in [velocity_layers(i.zones)] for n, (a, b, _) in enumerate(L)]
    def _values(self):
        q, t = self.cur, self.tone; self.quiet = True; D = q.common if t is None else q.tones[t]; K = C if t is None else T
        for k, w in self.w.items():
            if k == "_link":
                w.clear(); w.addItem("Other wave (use the numbers)", None); [w.addItem(x, l) for l, x in self._links()]; l = q.links[t]; i = next((n for n in range(w.count()) if w.itemData(n) == l), None)
                if i is None: w.addItem("Missing from the card", l); i = w.count() - 1
                w.setCurrentIndex(i)
            elif k[0] == "_":
                p = efx.TYPES[q.c("efx_type")][1][int(k[2:])]; v = q.common[0x0D + int(k[2:])]
                w.setCurrentIndex(v) if p["words"] else w.setValue(v + p["offset"])
            else: v = get(D, K[k]); w.setCurrentIndex(v - K[k].lo) if K[k].words else w.setValue(v)
        if t is not None and self.group in ENV: e = ENV[self.group]; g = lambda s, n: [q.t(t, f"{e}_{s}{i + 1}") for i in range(n)]; L = g("l", 4) if e != "aenv" else g("l", 3) + [0]; L = [x - 63 for x in L] if e == "penv" else L; self.env.set(g("t", 4), L, -63 if e == "penv" else 0, 63 if e == "penv" else 127, 0)
        self.quiet = False
    def _change(self, f):
        if self.quiet or not self.cur: return
        self.m.checkpoint(); f(self.cur); self.m.changed(False)
    def _set(self, p, v):
        t = self.tone
        def f(q):
            if t is None: q.set(**{p.key: v}); return
            q.tone(t, **{p.key: v}); pair = {"vel_lo": ("vel_hi", max), "vel_hi": ("vel_lo", min), "key_lo": ("key_hi", max), "key_hi": ("key_lo", min)}.get(p.key)
            if pair: q.tone(t, **{pair[0]: pair[1](q.t(t, pair[0]), v)})      # keep low at or below high, as the synth requires
        if not self.quiet and self.cur and get(self.cur.common if t is None else self.cur.tones[t], p) != v: self._change(f)
    def _efx(self, i, v):
        if not self.quiet and self.cur.common[0x0D + i] != v: self._change(lambda q: q.common.__setitem__(0x0D + i, v))
    def _link(self):
        t, l = self.tone, self.w["_link"].currentData()
        if not self.quiet and self.cur.links[t] != l:
            def f(q): q.links[t] = l; q.tone(t, on=1 if l else q.t(t, "on"))
            self._change(f)
    def _rename(self):
        t = self.name.text().strip()
        if self.cur and t and t != self.cur.name: self._change(lambda q: setattr(q, "name", t))

    # ---- actions
    def _add(self, L):
        self.m.checkpoint()
        for q in L: self.m.p.patches[q.id] = q
        self.cur = L[0]; self.m.changed(False)
    def generate(self):
        P = self.m.p; have = {l[0] for q in P.patches.values() for l in q.links if l}; new, extra = [], []
        for i in P.instruments.values():
            if i.on_card and i.zones and i.id not in have and len(P.patches) + len(new) < 128: q, n = from_instrument(P, i, P.settings["card_number"]); new.append(q); extra += [i.name] * (n > 4)
        if not new: self.m.say("Every instrument on the card already has a patch", WARN); return
        self._add(new); self.m.say(f"Made {len(new)} patch{'es' * (len(new) != 1)}" + (f". Only the first 4 velocity layers fit for {', '.join(extra)}" if extra else ". Shape them here, then export."), WARN if extra else MINT)
    def new(self): q = Patch.new(); q.tone(0, on=1); l = self._links(); q.links[0] = l[0][0] if l else None; self._add([q])
    def duplicate(self): q = copy.deepcopy(self.cur); q.id = uuid.uuid4().hex[:12]; self._add([q])
    def delete(self): self.m.checkpoint(); self.m.p.patches.pop(self.cur.id); self.cur = None; self.m.changed(False); self.m.say("Patch deleted. Undo brings it back.")
    def import_syx(self):
        f, _ = QFileDialog.getOpenFileName(self, "Import patches", self.m.st.value("card_dir", str(Path.home())), "SysEx (*.syx *.SYX)")
        if f: self.import_file(f)
    def import_file(self, f):
        try: D = syx.read(Path(f).read_bytes())
        except (OSError, ValueError) as e: self.m.error("That SYX file could not be imported", e); return
        from ..patch.params import problems
        new = []; bad = 0; ids = []
        for _, (c, t) in sorted(D.items()):
            if problems(c, t): bad += 1; continue
            q = Patch(uuid.uuid4().hex[:12], c, t); new.append(q); ids += [x[2] for x in t if x[0] and x[1] == 2 and x[2] not in BUILT_IN]
        room = 128 - len(self.m.p.patches); over = max(0, len(new) - room); new = new[:room]
        if not new: self.m.error("No patches were imported", "The project already has 128 patches." if over else f"{bad} patches contain values the XP-30 does not document."); return
        self._add(new); cur = self.m.p.settings["card_number"]; ids = list(dict.fromkeys(ids)); self.m.say(f"Imported {len(new)} patches" + (f"; skipped {bad} with invalid values" if bad else "") + (f"; {over} did not fit" if over else ""), WARN if bad or over else MINT)
        if len(ids) == 1 and ids[0] != cur: self.ask_number(ids[0])
        elif ids == [cur]: self.m.say(f"Imported {len(new)} patches. They use board number {cur}, the same as this card.")
    def ask_number(self, n):
        b = QMessageBox(QMessageBox.Question, "Board number", f"These patches use a wave from board number {n}. Is that your custom card?", QMessageBox.Yes | QMessageBox.No, self); b.setInformativeText(f"Choose Yes only if you made this patch with a wave from the custom card. The card and its patches will then use {n} instead of {self.m.p.settings['card_number']}, and both need exporting again."); b.setAttribute(Qt.WA_DeleteOnClose); b.accepted.connect(lambda: None); b.buttonClicked.connect(lambda x: b.standardButton(x) == QMessageBox.Yes and self._setting("card_number", n)); b.open()

    def _run(self, work, done, title):
        def fail(e):
            if isinstance(e, InterruptedError): self.m.say("Cancelled. Nothing was written.", WARN)
            else: self.m.error("The export stopped and nothing was written", "\n".join(f"{i.where}: {i.text}" for i in e.issues if i.level == "error") if isinstance(e, CardError) else e)
        self.m.run(work, done, title, fail=fail, exclusive=True)
    def _ready(self): P = self.m.p; o = options(P); return finished_patches(P, plan_use(P, o), o.number)
    def export_one(self):
        f, _ = QFileDialog.getSaveFileName(self, "Export this patch", str(Path(self.m.st.value("card_dir", str(Path.home()))) / f"{safe_name(self.cur.name)}.syx"), "SysEx (*.syx)")
        if f: self.export_one_to(f)
    def export_one_to(self, f):
        k = self.cur.id; dev = self.m.p.settings["device_id"]
        def work(j):
            q, c, t = next(x for x in self._ready() if x[0].id == k); write_single(f, c, t, dev)
        self._run(work, lambda _: self.m.say(f"Saved {Path(f).name}. Sending it plays the patch without storing it."), "Exporting the patch")
    def export_bank(self):
        n = len(self.m.p.patches); d = FirstDialog(self, n)
        if d.exec() != QDialog.Accepted: return
        a = d.s.value(); f, _ = QFileDialog.getSaveFileName(self, "Export the bank", str(Path(self.m.st.value("card_dir", str(Path.home()))) / f"{safe_name(self.m.p.name)} bank - overwrites USER {a:03d}-{a + n - 1:03d}.syx"), "SysEx (*.syx)")
        if f: self.export_bank_to(f, a)
    def export_bank_to(self, f, a): dev = self.m.p.settings["device_id"]; self._run(lambda j: write_bank(f, [(c, t) for _, c, t in self._ready()], a, dev), lambda _: self.m.say(f"Saved {Path(f).name}. Sending it overwrites USER {a:03d}-{a + len(self.m.p.patches) - 1:03d}.", WARN), "Exporting the bank")
    def package(self):
        n = len(self.m.p.patches); a = 1
        if n:
            d = FirstDialog(self, n)
            if d.exec() != QDialog.Accepted: return
            a = d.s.value()
        f = QFileDialog.getExistingDirectory(self, "Create the package folder in", self.m.st.value("card_dir", str(Path.home())))
        if f: self.package_to(f, a)
    def package_to(self, f, a=1):
        self.m.st.setValue("card_dir", f); P = self.m.p; P.save()
        def done(r):
            out, rep, card, n = r; self.m.rom._done(rep, card); self.m.say(f"Exported '{out.name}' with {n} patches. All software checks passed; hardware is still untested."); self.last = out
        self._run(lambda j: export_package(P, f, a, j.progress), done, "Exporting the package")


class FirstDialog(QDialog):
    def __init__(self, parent, n):
        from .main import button, label, row
        super().__init__(parent); self.setWindowTitle("Where should the bank go?"); V = QVBoxLayout(self); V.setSpacing(10); self.s = QSpinBox(minimum=1, maximum=129 - n, value=1); self.s.setPrefix("USER "); self.l = label("", None, True); self.s.valueChanged.connect(lambda v: self.l.setText(f"Sending this bank to the XP-30 will overwrite USER {v:03d} to {v + n - 1:03d}. Back those up first.")); self.s.valueChanged.emit(1); self.l.setStyleSheet(f"color:{WARN}")
        V.addLayout(row(label("First patch"), self.s)); V.addWidget(self.l); ok = button("Continue", self.accept, True); ok.setDefault(True); V.addLayout(row(ok, button("Cancel", self.reject))); self.setMinimumWidth(420)
