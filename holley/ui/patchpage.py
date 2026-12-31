"""Four-tone patch editor and librarian: four panels side by side, graphical envelopes, SYX files and live MIDI."""
from __future__ import annotations
import copy, json, uuid
from datetime import datetime
from pathlib import Path
from PySide6.QtCore import Qt, QPointF, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import *
from ..analysis import note_name
from ..card import CardError
from ..card.build import card_waves, options, wave_name
from ..package import export_package, finished_kits, finished_patches, plan_use, write_bank, write_single
from ..patch import efx, syx
from ..stereo import RIGHT
from ..patch.model import BUILT_IN, OFFICIAL, Patch, from_instrument, make_layers, partner, resolve
from ..patch.params import COMMON, TONE, C, T, get, put, blank_tone, problems
from ..patch.profiles import BUILT, PROFILES
from ..project import safe_name
from .theme import DEEP, ERR, LINE, MINT, MUTED, PRIMARY, TEXT, WARN
from .widgets import _small

ENV = {"Pitch": "penv", "Filter (TVF)": "fenv", "Level (TVA)": "aenv"}
_G = lambda g: [p.key for p in TONE if p.group == g]
def _split(keys, basic): return basic, [k for k in keys if k not in basic]
_LF = lambda n: _split([k for k in _G("LFO") if k.startswith(f"lfo{n}")], [f"lfo{n}_{k}" for k in ("wave", "rate", "delay", "time", "pitch", "filter", "amp")])
_OUT = _G("Output and control")
SECTIONS = {
    "Wave": (["_wave", "gain"], ["fxm", "fxm_color", "fxm_depth", "delay_mode", "delay_time"]),
    "Keys and velocity": (["key_lo", "key_hi", "vel_lo", "vel_hi"], ["vel_fade"]),
    "Pitch": _split(_G("Pitch"), ["coarse", "fine", "random", "penv_depth"]),
    "Filter (TVF)": _split(_G("Filter (TVF)"), ["filter", "cutoff", "reso", "cutoff_kf", "fenv_depth"]),
    "Level (TVA)": _split(_G("Level (TVA)"), ["tone_level", "tone_pan", "aenv_vel"]),
    "LFO 1": _LF(1), "LFO 2": _LF(2),
    "Output": (["out", "out_level", "cho_send", "rev_send"], ["redamper", "vol_sw", "hold_sw", "bend_sw", "pan_sw"]),
    "Controllers": ([k for k in _OUT if k[0] == "c" and k[2] in "da" and k[3] in "12" and k[1] == "1"], [k for k in _OUT if k[0] == "c" and len(k) == 4 and k[2] in "da" and not (k[1] == "1" and k[3] in "12")]),
}
STRUCT = ["Independent: each tone has its own filter and level.", "Both filters in series for a steeper sound.", "Filters in series, then booster distortion.", "Tones mixed, then booster distortion.", "Filters in series with ring modulation.",
          "Ring modulation, mixed with the second tone, through both filters.", "First tone filtered, then ring modulated with the second.", "Like 7, but mixed with the second tone and filtered.", "Both tones filtered, then ring modulated.", "Like 9, but mixed with the second tone."]
WAVES = {(0, 1): ("Internal A", 255), (0, 2): ("Internal B", 193)}


class EnvEdit(QWidget):
    """Draggable envelope. Times are shown in proportion, not in seconds."""
    moved = Signal(int, int, int, bool)      # stage 0-3, time, level (-999 = unchanged), first move of a drag
    done = Signal()

    def __init__(self, name): super().__init__(); self.v = None; self.i = None; self.fresh = False; self.setFixedHeight(92); self.setMouseTracking(True); self.setAccessibleName(f"{name} envelope. The same values are under More."); self.setToolTip("Drag a point: sideways for time, up and down for level")
    def set(self, times, levels, lo, hi, start, fixed_last): self.v = (list(times), list(levels), lo, hi, start, fixed_last); self.update()
    HOLD = 45
    def _pts(self):
        T_, L, lo, hi, s, _ = self.v; w, h = self.width() - 12, self.height(); k = (w - self.HOLD) / 4; Y = lambda v: 8 + (h - 26) * (1 - (v - lo) / (hi - lo)); x = 6.0; pts = [QPointF(x, Y(s))]
        for i in range(4):
            if i == 3: x += self.HOLD; pts.append(QPointF(x, pts[-1].y()))
            x += 3 + (k - 3) * T_[i] / 127; pts.append(QPointF(x, Y(L[i])))
        return pts                            # start, 1, 2, 3, release, 4
    def paintEvent(self, _):
        p = QPainter(self); w, h = self.width(), self.height(); p.fillRect(self.rect(), QColor("#1A2028"))
        if not self.v: return
        _small(p, 10); pts = self._pts(); lo, hi = self.v[2:4]; z = 8 + (h - 26) * (1 - (0 - lo) / (hi - lo)); p.setPen(QColor(LINE)); p.drawLine(QPointF(0, z), QPointF(w, z)); p.setPen(QPen(QColor(MUTED), 1, Qt.DashLine)); p.drawLine(QPointF(pts[4].x(), 4), QPointF(pts[4].x(), h - 15)); p.drawText(QPointF(min(pts[4].x() + 3, w - 42), h - 4), "Release")
        p.setRenderHint(QPainter.Antialiasing); c = QColor(MINT if self.isEnabled() else MUTED); p.setPen(QPen(c, 1.7)); p.drawPolyline(QPolygonF(pts)); p.setBrush(c)
        for i, j in enumerate((1, 2, 3, 5)): p.drawEllipse(pts[j], 5 if i == self.i else 3.6, 5 if i == self.i else 3.6)
    def _near(self, q): P = self._pts(); d = [((P[j] - q).manhattanLength(), i) for i, j in enumerate((1, 2, 3, 5))]; m = min(d); return m[1] if m[0] < 16 else None
    def mousePressEvent(self, e):
        if self.v and e.button() == Qt.LeftButton: self.i = self._near(e.position()); self.fresh = True; self.update()
    def mouseMoveEvent(self, e):
        if not self.v: return
        if self.i is None: self.setCursor(Qt.SizeAllCursor if self._near(e.position()) is not None else Qt.ArrowCursor); return
        T_, L, lo, hi, _, fixed = self.v; P = self._pts(); i = self.i; k = (self.width() - 12 - self.HOLD) / 4; x0 = P[(0, 1, 2, 4)[i]].x(); t = round(min(1, max(0, (e.position().x() - x0 - 3) / (k - 3))) * 127); l = round(lo + (hi - lo) * (1 - min(1, max(0, (e.position().y() - 8) / (self.height() - 26)))))
        if fixed and i == 3: l = L[3]
        if (t, l) != (T_[i], L[i]): T_[i], L[i] = t, l; self.moved.emit(i, t, -999 if fixed and i == 3 else l, self.fresh); self.fresh = False; self.update()
    def mouseReleaseEvent(self, _):
        if self.i is not None: self.i = None; self.update(); (None if self.fresh else self.done.emit())


class ParamSpin(QSpinBox):
    def __init__(self, p): super().__init__(); self.p = p; self.setRange(p.lo, p.hi); self.setKeyboardTracking(False); self.setAccessibleName(p.label)
    def textFromValue(self, v): return self.p.text(v)
    def _parse(self, t):
        from ..sfz import parse_key
        return parse_key(t) if self.p.note else round(float(t) / self.p.scale) - self.p.offset
    def valueFromText(self, t):
        try: return self._parse(t)
        except ValueError: return self.value()
    def validate(self, t, pos):
        from PySide6.QtGui import QValidator
        try: return (QValidator.Acceptable if self.p.lo <= self._parse(t) <= self.p.hi else QValidator.Intermediate, t, pos)
        except ValueError: return (QValidator.Intermediate if len(t) < 5 else QValidator.Invalid, t, pos)


def _combo(words, wide=5): w = QComboBox(); w.addItems([str(x) for x in words]); w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon); w.setMinimumContentsLength(wide); return w


class PatchPage(QWidget):
    def __init__(self, m):
        from .main import button, card, label, row
        super().__init__(); self.m = m; self.cur = None; self.w = {}; self.env = {}; self.quiet = False; self.open = {"Wave", "Filter (TVF)", "Level (TVA)"}; self.more = set(); self.sel = set(); self.mute = set(); self.solo = set(); self.clip = None; self.key = None; self._sig = None; self.hear = None; self.dlg = None
        V = QVBoxLayout(self); V.setContentsMargins(0, 0, 0, 0); V.setSpacing(8)
        # patches and files
        self.pick = _combo([], 16); self.pick.activated.connect(lambda i: self._choose(self.pick.itemData(i))); self.pick.setAccessibleName("Patch"); self.name = QLineEdit(); self.name.setMaxLength(12); self.name.setFixedWidth(128); self.name.setAccessibleName("Patch name"); self.name.editingFinished.connect(self._rename)
        self.b_gen = button("Make from instruments", self.generate, tip="One patch for each instrument on the card that has none yet"); self.b_pat, mp = self._menu("Patch"); self.b_file, mf = self._menu("Files"); self.b_syn, ms = self._menu("Synth"); self.b_pkg = button("Export package…", self.package, True, "BIN, SYX, dry WAV, SFZ, CSV map, editable project and report in one folder")
        self.a_new = mp("New patch", self.new); self.a_dup = mp("Duplicate", self.duplicate); self.a_del = mp("Delete", self.delete)
        mf("Import SYX…", self.import_syx); self.a_one = mf("Export this patch…", self.export_one); self.a_bank = mf("Export bank…", self.export_bank)
        self.syn_acts = [ms("Identify", self.identify), ms("Get the current patch", self.fetch_current), ms("Get USER patches…", self.fetch_user), ms("Back up USER patches…", self.backup), ms("Hear this patch now", self.send_now), ms("Write to USER memory…", self.write_user), ms("Hear the drum kit now (channel 10)", self.send_kit), ms("Write the drum kit to USER rhythm set…", self.write_kit)]; ms("MIDI settings", lambda: self.m.goto(self.m.sett))
        h = row(self.pick, self.name, self.b_gen, self.b_pat, self.b_file, QWidget(), self.b_syn, self.b_pkg, stretch=False, space=7); h.setStretch(5, 1); V.addLayout(h)
        # synth strip
        self.model = _combo([]); [self.model.addItem(p.name + ("" if p.editable else " (not supported yet)"), k) for k, p in PROFILES.items()]; self.model.setMinimumContentsLength(18); self.model.setAccessibleName("Synthesizer"); self.model.activated.connect(lambda _: self._model()); self.c_live = QCheckBox("Live edit"); self.c_live.setToolTip("Sends each change to the synth's temporary area. Nothing is stored there."); self.c_live.clicked.connect(self._live_on)
        self.c_keys = QCheckBox("Keys play the synth"); self.c_keys.setToolTip("The keyboard below sends notes over MIDI instead of playing samples"); self.c_keys.clicked.connect(lambda _: self.m.synth_keys(self.c_keys.isChecked())); self.l_syn = label("", "muted"); self.l_syn.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred); h = row(self.model, self.c_live, self.c_keys, self.l_syn, stretch=False, space=10); h.setStretch(3, 1); V.addLayout(h)
        # views
        self.g = QButtonGroup(self); b = []
        for i, t in enumerate(("Four tones", "Common", "Effects", "Card link")): q = QPushButton(t); q.setCheckable(True); self.g.addButton(q, i); b.append(q)
        self.g.button(0).setChecked(True); self.g.idClicked.connect(self._view); self.c_link = QCheckBox("Edit selected tones together"); self.c_link.setToolTip("Click tone names to select them. A change in one selected tone is then made in all of them."); self.c_link.clicked.connect(self._together); self.l_view = label("", "muted"); V.addLayout(row(*b, self.c_link, self.l_view, space=7))
        self.stack = QStackedWidget(); V.addWidget(self.stack, 1); self.stack.addWidget(self._tones_page()); self.sc = {}
        for k in ("Common", "Effects"): s = QScrollArea(); s.setWidgetResizable(True); self.sc[k] = s; self.stack.addWidget(s)
        self.stack.addWidget(self._card_page()); self.empty = label("", "muted", True); self.empty.setAlignment(Qt.AlignCenter); self.stack.addWidget(self.empty)

    def _menu(self, t):
        b = QPushButton(t); m = QMenu(b); b.setMenu(m)
        def add(text, f): a = m.addAction(text); a.triggered.connect(lambda *_: f()); return a
        return b, add
    def _tones_page(self):
        w = QWidget(); V = QVBoxLayout(w); V.setContentsMargins(0, 0, 0, 0); V.setSpacing(6); H = QHBoxLayout(); H.setSpacing(8); H.setContentsMargins(0, 0, 15, 0); self.head = []
        for t in range(4):
            f = QFrame(); f.setObjectName("card"); r = QHBoxLayout(f); r.setContentsMargins(7, 6, 7, 6); r.setSpacing(4); d = {}
            for k, text, tip, fn in (("sel", f"Tone {t + 1}", "Select this tone", self._select), ("on", "On", "Tone switch, saved in the patch", self._on), ("mute", "M", "Mute while editing. Not saved.", self._mute), ("solo", "S", "Solo while editing. Not saved.", self._solo)):
                b = QPushButton(text); b.setCheckable(True); b.setToolTip(tip); b.setAccessibleName(f"Tone {t + 1} {dict(sel='select', on='switch', mute='mute', solo='solo')[k]}"); b.setStyleSheet("padding:4px 7px"); b.clicked.connect(lambda _, t=t, fn=fn: fn(t)); d[k] = b; r.addWidget(b)
            r.addStretch(1); b = QPushButton("⋯"); b.setAccessibleName(f"Tone {t + 1} actions"); b.setStyleSheet("padding:4px 8px; font-weight:600"); m = QMenu(b); b.clicked.connect(lambda _, b=b, m=m, t=t: self._tone_menu(b, m, t)); d["menu"] = b; r.addWidget(b); self.head.append(d); H.addWidget(f, 1)
        V.addLayout(H); self.ts = QScrollArea(); self.ts.setWidgetResizable(True); self.ts.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn); self.ts.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); V.addWidget(self.ts, 1); return w
    def _card_page(self):
        from .main import card, label, row
        w = QWidget(); V = QVBoxLayout(w); V.setContentsMargins(0, 0, 0, 0); self.num = QSpinBox(minimum=1, maximum=127, keyboardTracking=False); self.num.setAccessibleName("Board number"); self.num.valueChanged.connect(lambda v: self._setting("card_number", v)); self.slot = _combo([]); self.slot.setAccessibleName("Slot"); self.slot.activated.connect(lambda _: self._setting("card_slot", self.slot.currentData())); self.dev = QSpinBox(minimum=1, maximum=32, keyboardTracking=False); self.dev.setAccessibleName("Device ID"); self.dev.valueChanged.connect(lambda v: self._setting("device_id", v)); self.l_num = label("", None, True); self.l_prof = label("", "muted", True)
        V.addWidget(card(label("How patches find your card", "h"), row(label("Board number", "muted"), self.num, label("Slot", "muted"), self.slot), self.l_num, label("Patches look for the card by its board number, in any slot. The BIN and the patches must use the same number. The slot only changes the installation steps in the report.", "muted", True)))
        V.addWidget(card(label("Synthesizer", "h"), row(label("Device ID", "muted"), self.dev), self.l_prof)); V.addStretch(1); return w

    # ---- state
    @property
    def prof(self): return PROFILES[self.m.p.settings["profile"]]
    @property
    def device(self): return self.prof.device or self.m.p.settings["device_id"]
    def enable(self, b):
        P = self.m.p; h = bool(self.cur); ed = self.prof.editable; on = any(i.on_card and i.zones for i in P.instruments.values()); io = self.m.midi_ready()
        for w, v in ((self.b_gen, on and ed), (self.a_new, len(P.patches) < 128), (self.a_dup, h and len(P.patches) < 128), (self.a_del, h), (self.a_one, h and ed), (self.a_bank, bool(P.patches) and ed), (self.b_pkg, on), (self.b_file, True), (self.b_pat, True), (self.name, h), (self.pick, h), (self.c_link, h and ed), (self.model, True), (self.num, True), (self.slot, True), (self.dev, not self.prof.device), (self.c_live, self.m.out_ready() and h and ed), (self.c_keys, self.m.out_ready())): w.setEnabled(b and v)
        k = self.m.kit(); kit = bool(k and k.on_card and ed and self.prof.rhythm)
        for a, v in zip(self.syn_acts, (io, io and ed, io and ed, io and ed, self.m.out_ready() and h and ed, io and h and ed, self.m.out_ready() and kit, io and kit)): a.setEnabled(b and v)
        self.stack.setEnabled(b and (ed or self.stack.currentIndex() == 3))
        t = self.m.synth_text(); self.l_syn.setText(t if ed else "Not supported: different patch format. See Card link."); self.l_syn.setToolTip(t if ed else self.prof.note); self.l_syn.setStyleSheet(f"color:{MUTED if ed else WARN}")
    def _setting(self, k, v):
        if self.quiet or self.m.p.settings[k] == v: return
        self.m.checkpoint(); self.m.p.settings[k] = v; self._link_setup(); self.m.changed(False)
    def _model(self):
        k = self.model.currentData(); self.c_live.setChecked(False)
        if k != self.m.p.settings["profile"]:
            self.m.checkpoint(); S = self.m.p.settings; S["profile"] = k; S["card_slot"] = S["card_slot"] if S["card_slot"] in PROFILES[k].slots else PROFILES[k].slots[0]; self._link_setup(); self.m.changed(False)
    def _link_setup(self): self.m.link.set(self.m.p.settings["profile"], self.m.p.settings["device_id"])
    def refill(self):
        P = self.m.p; L = list(P.patches.values()); s = P.settings; was = self.cur.id if self.cur else None; self.cur = P.patches.get(was) or (L[0] if L else None)
        if (self.cur.id if self.cur else None) != was: self.mute.clear(); self.solo.clear()
        self.quiet = True; self.pick.clear(); [self.pick.addItem(f"{i + 1:03d}  {q.name}", q.id) for i, q in enumerate(L)]; self.pick.setCurrentIndex(L.index(self.cur) if self.cur else -1); self.model.setCurrentIndex(self.model.findData(s["profile"])); self.num.setValue(s["card_number"]); self.dev.setValue(self.device); self.slot.clear(); [self.slot.addItem(f"EXP-{x}", x) for x in self.prof.slots]; self.slot.setCurrentIndex(max(0, self.slot.findData(s["card_slot"]))); n = s["card_number"]
        t, c = (f"{n} is {BUILT_IN[n]}. Choose another number.", ERR) if n in BUILT_IN else (f"{n} belongs to a Roland board. That is fine unless you own it.", WARN) if n in OFFICIAL else ("Confirm this number once on your synth. The package report explains how.", MUTED); self.l_num.setText(t); self.l_num.setStyleSheet(f"color:{c}"); self.l_prof.setText(f"{self.prof.name}. {self.prof.note}\nSource: {self.prof.source}."); self.quiet = False; self._link_setup() if (self.m.link.profile.key, self.m.link.device) != (s["profile"], self.device) else None
        if self.dlg and (self.cur.id if self.cur else None) != was: self.dlg.close()
        self.form(); self.enable(self.m.busy is None); self._push()
    def _choose(self, i):
        if self.dlg: self.dlg.close()
        self.cur = self.m.p.patches.get(i); self.mute.clear(); self.solo.clear(); self.form(); self.enable(self.m.busy is None); self._push()
    def _view(self, i): self.form()

    # ---- forms
    def form(self):
        q = self.cur; i = self.g.checkedId(); self.name.setText(q.name if q else ""); self.c_link.setVisible(i == 0)
        if not q and i < 3: self.empty.setText("No patches yet.\nChoose Make from instruments to turn your card sounds into patches, or use Patch, New patch. Files can import a SYX, and Synth can fetch patches over MIDI."); self.stack.setCurrentIndex(4); self.key = None; return
        self.stack.setCurrentIndex(i)
        if not q: return
        key = (i, frozenset(self.open), frozenset(self.more), self.prof.key, q.c("efx_type") if i == 2 else 0)
        if i < 3 and key != self.key: self.key = key; pos = self.ts.verticalScrollBar().value(); (self._make_tones if i == 0 else self._make_common)(); self.ts.verticalScrollBar().setValue(pos)
        self._values()
    def _field(self, G, r, c, key, text, w, enabled=True, tip=""):
        from .main import label
        l = label(text, "muted"); l.setBuddy(w); w.setAccessibleName(text if key[0] is None else f"Tone {key[0] + 1} {text}"); w.setMinimumWidth(78); G.addWidget(l, r, c); G.addWidget(w, r, c + 1); G.setColumnStretch(c + 1, 1); self.w[key] = w
        if not enabled: w.setEnabled(False); w.setToolTip(f"The {self.prof.name} does not have this setting")
        elif tip: w.setToolTip(tip)
    def _widget(self, p, t):
        if p.words: w = _combo(p.words); w.activated.connect(lambda v: self._set(t, p, v + p.lo))
        else: w = ParamSpin(p); w.valueChanged.connect(lambda v: self._set(t, p, v))
        return w
    def _make_tones(self):
        from .main import row
        self.w, self.env = {}, {}; f = QWidget(); f.setObjectName("page"); G = QGridLayout(f); G.setContentsMargins(0, 0, 4, 0); G.setHorizontalSpacing(8); G.setVerticalSpacing(8)
        for r, (s, (basic, adv)) in enumerate(SECTIONS.items()):
            op, mo = s in self.open, s in self.more
            for t in range(4):
                c = QFrame(); c.setObjectName("card"); V = QVBoxLayout(c); V.setContentsMargins(8, 6, 8, 8); V.setSpacing(6); b = QPushButton(("▾ " if op else "▸ ") + s); b.setStyleSheet("text-align:left; background:transparent; padding:3px 2px; font-weight:600"); b.setAccessibleName(f"{s}, {'open' if op else 'closed'}"); b.clicked.connect(lambda _, s=s: self._toggle(self.open, s)); h = row(b, stretch=True)
                if op and adv: x = QPushButton("Less" if mo else "More"); x.setStyleSheet(f"background:transparent; padding:3px 4px; color:{MUTED}"); x.setAccessibleName(f"{s}: {'fewer' if mo else 'more'} settings"); x.clicked.connect(lambda _, s=s: self._toggle(self.more, s)); h.addWidget(x)
                V.addLayout(h)
                if op:
                    if s in ENV: e = EnvEdit(f"Tone {t + 1} {s}"); e.moved.connect(lambda i, a, l, first, t=t, s=s: self._env(t, s, i, a, l, first)); e.done.connect(lambda: self.m.changed(False)); self.env[t, s] = e; V.addWidget(e)
                    g = QGridLayout(); g.setHorizontalSpacing(6); g.setVerticalSpacing(5); V.addLayout(g)
                    for n, k in enumerate(basic + (adv if mo else [])):
                        if k == "_wave": w = QPushButton(); w.setStyleSheet("text-align:left; padding:5px 8px"); w.clicked.connect(lambda _, t=t: self.browse(t)); w.setAccessibleName(f"Tone {t + 1} wave"); w.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed); g.addWidget(w, n, 0, 1, 2); self.w[t, k] = w; continue
                        p = T[k]; text = p.label.replace("LFO1 ", "").replace("LFO2 ", "").replace("Control ", "Ctrl "); self._field(g, n, 0, (t, k), text[0].upper() + text[1:], self._widget(p, t), k not in self.prof.off)
                V.addStretch(1); G.addWidget(c, r, t); G.setColumnStretch(t, 1); G.setColumnMinimumWidth(t, 180)
        G.setRowStretch(G.rowCount(), 1); self.ts.setWidget(f)
    def _make_common(self):
        from .main import card, label
        self.w, self.env = {}, {}; v = "Common" if self.g.checkedId() == 1 else "Effects"; q = self.cur; f = QWidget(); f.setObjectName("page"); V = QVBoxLayout(f); V.setContentsMargins(0, 0, 8, 0); V.setSpacing(10); grp = {p.key: p for p in COMMON}
        if v == "Common": parts = [("Level and tuning", ["level", "pan", "octave", "stretch", "analog", "category", "tempo", "clock", "vel_switch", "priority"]), ("Playing", ["assign", "legato", "bend_up", "bend_down", "porta", "porta_mode", "porta_type", "porta_start", "porta_time"]), ("Tone pairs: structure, ring modulation and booster", ["struct12", "boost12", "struct34", "boost34"]), ("Controllers", ["src2", "src3", "hold1", "hold2", "hold3"])]
        else: parts = [("Multi-effect", ["efx_type"] + [f"_e{i}" for i in range(len(efx.TYPES[q.c('efx_type')][1]))]), ("Multi-effect routing and control", ["efx_out", "efx_level", "efx_cho", "efx_rev", "efx_src1", "efx_dep1", "efx_src2", "efx_dep2", "efx_hold"]), ("Chorus", [k for k in grp if k.startswith("cho_")]), ("Reverb and delay", [k for k in grp if k.startswith("rev_")])]
        for title, keys in parts:
            g = QGridLayout(); g.setHorizontalSpacing(8); g.setVerticalSpacing(7)
            for n, k in enumerate(keys):
                r, c = divmod(n, 2 if "pairs" in title else 3)
                if k[0] == "_":
                    i = int(k[2:]); x = efx.TYPES[q.c("efx_type")][1][i]
                    if x["words"]: w = _combo(x["words"]); w.activated.connect(lambda v, i=i: self._efx(i, v))
                    else: w = QSpinBox(); w.setRange(x["offset"], x["hi"] + x["offset"]); w.setKeyboardTracking(False); w.valueChanged.connect(lambda v, i=i, o=x["offset"]: self._efx(i, v - o))
                    self._field(g, r, 2 * c, (None, k), x["name"], w)
                else: self._field(g, r, 2 * c, (None, k), grp[k].label, self._widget(grp[k], None), k not in self.prof.off)
            box = [label(title, "h"), g]
            if "pairs" in title: self.l_str = label("", "muted", True); box.append(self.l_str)
            V.addWidget(card(*box))
        V.addStretch(1); self.sc[v].setWidget(f)
    def wave_name(self, q, t):
        if q.links[t]:
            n = next((x for l, x in self._links() if l == q.links[t]), None); return f"Card: {n}" if n else "Missing from the card"
        g, i, w = (q.t(t, k) for k in ("group", "group_id", "wave")); known = WAVES.get((g, i), (None,))[0] or (BUILT[i][0] if g == 2 and i in self.prof.built_in else f"{('Internal', 'PCM card', 'Board')[g]} {i},"); nm = self.m.wave_names.get(f"{g}:{i}", []); return f"{known} {w + 1:03d}" + (f"  {nm[w]}" if w < len(nm) else "")
    def _links(self): return [([i.id, w[0]], wave_name(self.m.p, i, w, len(L))) for i in self.m.p.instruments.values() if i.on_card and i.zones for L in [card_waves(i)] for w in L]
    def _values(self):
        q = self.cur; self.quiet = True
        for t in range(4):
            on = bool(q.tones[t][0]); h = self.head[t]; h["sel"].setChecked(t in self.sel); h["on"].setChecked(on); h["on"].setText("On" if on else "Off"); h["mute"].setChecked(t in self.mute); h["solo"].setChecked(t in self.solo)
        for (t, k), w in self.w.items():
            if k == "_wave": x = self.wave_name(q, t); w.setText(x); w.setToolTip(x + "\nClick to browse waves")
            elif k[0] == "_": x = efx.TYPES[q.c("efx_type")][1][int(k[2:])]; v = q.common[0x0D + int(k[2:])]; w.setCurrentIndex(v) if x["words"] else w.setValue(v + x["offset"])
            else: p = C[k] if t is None else T[k]; v = get(q.common if t is None else q.tones[t], p); w.setCurrentIndex(v - p.lo) if p.words else w.setValue(v)
        for (t, s), e in self.env.items(): x = ENV[s]; g = lambda a, n: [q.t(t, f"{x}_{a}{i + 1}") for i in range(n)]; L = g("l", 4) if x != "aenv" else g("l", 3) + [0]; e.set(g("t", 4), [v - 63 for v in L] if x == "penv" else L, -63 if x == "penv" else 0, 63 if x == "penv" else 127, 0, x == "aenv")
        if self.g.checkedId() == 1: a, b = q.c("struct12"), q.c("struct34"); self.l_str.setText(f"Tones 1+2, type {a + 1}: {STRUCT[a]}\nTones 3+4, type {b + 1}: {STRUCT[b]}" + ("\nIn types 2-10 the first tone of the pair runs through the second, so its own output settings are ignored. If one tone of a pair is off, the other plays as type 1." if a or b else ""))
        n = [f"tone {t + 1}" for t in sorted(self.mute)]; self.l_view.setText(("Solo: " + ", ".join(f"tone {t + 1}" for t in sorted(self.solo)) if self.solo else "Muted: " + ", ".join(n) if n else "Keyboard: dry card waves only") if self.g.checkedId() == 0 else ""); self.l_view.setToolTip("The keyboard below plays the card waves of the tones that are on, without filters, envelopes or effects. Hear the full patch on the synth."); self.quiet = False
    def _toggle(self, s, k): s.symmetric_difference_update({k}); self.form()

    # ---- editing
    def _targets(self, t): return sorted(self.sel) if self.c_link.isChecked() and t in self.sel else [t]
    def _change(self, f):
        if self.quiet or not self.cur: return
        self.m.checkpoint(); f(self.cur); self.m.changed(False)
    def _set(self, t, p, v):
        if self.quiet or not self.cur: return
        ts = [None] if t is None else self._targets(t)
        if all(get(self.cur.common if x is None else self.cur.tones[x], p) == v for x in ts): return
        def f(q):
            for x in ts:
                if x is None: q.set(**{p.key: v}); continue
                q.tone(x, **{p.key: v}); pair = {"vel_lo": ("vel_hi", max), "vel_hi": ("vel_lo", min), "key_lo": ("key_hi", max), "key_hi": ("key_lo", min)}.get(p.key)
                if pair: q.tone(x, **{pair[0]: pair[1](q.t(x, pair[0]), v)})      # keep low at or below high, as the synth requires
        self._change(f)
    def _env(self, t, s, i, a, l, first):
        x = ENV[s]
        if first: self.m.checkpoint()
        for k in self._targets(t):
            self.cur.tone(k, **{f"{x}_t{i + 1}": a})
            if l != -999: self.cur.tone(k, **{f"{x}_l{i + 1}": l + (63 if x == "penv" else 0)})
        self._values(); self._push()
    def _efx(self, i, v):
        if not self.quiet and self.cur.common[0x0D + i] != v: self._change(lambda q: q.common.__setitem__(0x0D + i, v))
    def _rename(self):
        t = self.name.text().strip()
        if self.cur and t and t != self.cur.name: self._change(lambda q: setattr(q, "name", t))
    def _select(self, t): self.sel ^= {t}; self._values()
    def _together(self, on):
        if on and len(self.sel) < 2: self.sel = {t for t in range(4) if self.cur.tones[t][0]} if sum(x[0] for x in self.cur.tones) > 1 else set(range(4))
        self._values()
    def _on(self, t): v = 1 - self.cur.tones[t][0]; self._change(lambda q: [q.tone(x, on=v) for x in self._targets(t)])
    def _mute(self, t): self.mute ^= {t}; self._values(); self._push()
    def _solo(self, t): self.solo ^= {t}; self._values(); self._push()
    def _tone_menu(self, b, m, t):
        m.clear(); m.addAction("Copy tone", lambda: self.copy(t)); a = m.addAction("Paste tone", lambda: self.paste(t)); a.setEnabled(self.clip is not None); m.addSeparator(); s = m.addMenu("Copy a section to the other tones")
        for k in SECTIONS: s.addAction(k, lambda k=k: self.copy_section(t, k))
        m.addAction("Copy everything to the other tones", lambda: self.copy_section(t, None)); m.addSeparator(); v = m.addMenu("Make velocity layers from this tone"); [v.addAction(f"{n} layers", lambda n=n: self.layers(t, n)) for n in (2, 3, 4)]; m.addAction("Initialize tone", lambda: self.init(t)); m.popup(b.mapToGlobal(b.rect().bottomLeft()))
    def copy(self, t): self.clip = (list(self.cur.tones[t]), copy.copy(self.cur.links[t])); self.m.say(f"Copied tone {t + 1}")
    def _put(self, q, t, d, l): q.tones[t] = list(d); q.links[t] = copy.copy(l)
    def paste(self, t): c = self.clip; self._change(lambda q: self._put(q, t, *c)); self.m.say(f"Pasted into tone {t + 1}")
    def copy_section(self, t, s):
        def f(q):
            for x in range(4):
                if x == t: continue
                if s is None: self._put(q, x, q.tones[t], q.links[t]); continue
                keys = [k for part in SECTIONS[s] for k in part if k != "_wave"] + (["group", "group_id", "wave"] if s == "Wave" else []); q.tone(x, **{k: q.t(t, k) for k in keys})
                if s == "Wave": q.links[x] = copy.copy(q.links[t])
        self._change(f); self.m.say(f"Copied {s or 'everything'} from tone {t + 1} to the other tones")
    def layers(self, t, n):
        two = partner(self.cur, t) is not None; self._change(lambda q: make_layers(q, t, n)); self.m.say(f"{'Two stereo pairs' if two else f'Tones 1-{n}'} now switch by velocity: darker and quieter when played softly. Undo brings the old tones back.")
    def init(self, t): self._change(lambda q: self._put(q, t, blank_tone(), None)); self.m.say(f"Tone {t + 1} is back to its starting settings")
    def browse(self, t):
        if self.dlg: self.dlg.close()
        d = self.dlg = WaveBrowser(self, t); d.finished.connect(lambda _: self._browsed(d)); d.show()      # not modal, so the keyboard stays playable
    def _browsed(self, d):
        if self.dlg is d: self.dlg = None; self.hear = None; self.audio_changed()
        d.deleteLater()
    def audio_zones(self):
        """What the keyboard plays here: the dry card waves of the tones that sound, within their key and velocity ranges."""
        P = self.m.p; out = []
        def layer(l): i = P.instruments.get(l[0]); w = next((w for w in card_waves(i) if w[0] == l[1]), None) if i else None; return (w[3], i.drum, w[4]) if w else ([], False, "")
        if self.hear: z, d, s = layer(self.hear); return [(x.lo, x.hi, 1, 127, x.asset, d, s, 0) for x in z]
        if not self.cur: return out
        t = self.sounding()[1]
        for n, l in enumerate(self.cur.links):
            if l and t[n][0]:
                z, d, s = layer(l); pan = self.cur.t(n, "tone_pan") if s else 64; a, b, v, w = (self.cur.t(n, k) for k in ("key_lo", "key_hi", "vel_lo", "vel_hi"))
                out += [(max(x.lo, a), min(x.hi, b), max(1, v), w, x.asset, d, s, max(-1, (pan - 64) / 63)) for x in z if max(x.lo, a) <= min(x.hi, b)]
        return out
    def audio_changed(self):
        if self.m.stack.currentWidget() is self and self.audio_zones() != self._sig: self._sig = self.audio_zones(); self.m.audition()
    def set_wave(self, t, link=None, group=0, board=1, wave=0):
        def f(q):
            for x in self._targets(t):
                q.links[x] = link; q.tone(x, on=1); i = self.m.p.instruments.get(link[0]) if link else None
                if i and i.stereo and not i.rhythm: q.tone(x, tone_pan=127 if link[1] >= RIGHT else 0)
                if link is None: q.tone(x, group=group, group_id=board, wave=wave)
        self._change(f)

    # ---- patches and files
    def _add(self, L):
        self.m.checkpoint()
        for q in L: self.m.p.patches[q.id] = q
        self.cur = L[0]; self.mute.clear(); self.solo.clear(); self.m.changed(False)
    def generate(self):
        P = self.m.p; have = {l[0] for q in P.patches.values() for l in q.links if l}; new, extra = [], []
        for i in P.instruments.values():
            if i.on_card and i.zones and not i.rhythm and i.id not in have and len(P.patches) + len(new) < 128: q, n = from_instrument(P, i, P.settings["card_number"]); new.append(q); extra += [i.name] * (n > 4)
        if not new: self.m.say("Every instrument on the card already has a patch. Drum kits use a Rhythm Set instead", WARN); return
        self._add(new); self.m.say(f"Made {len(new)} patch{'es' * (len(new) != 1)}" + (f". Only the first 4 velocity layers fit for {', '.join(extra)}" if extra else ""), WARN if extra else MINT)
    def new(self): q = Patch.new(); q.tone(0, on=1, group=0, group_id=1); l = self._links(); q.links[0] = l[0][0] if l else None; self._add([q])
    def duplicate(self): q = copy.deepcopy(self.cur); q.id = uuid.uuid4().hex[:12]; self._add([q])
    def delete(self): self.m.checkpoint(); self.m.p.patches.pop(self.cur.id); self.cur = None; self.m.changed(False); self.m.say("Patch deleted. Undo brings it back.")
    def import_syx(self):
        f, _ = QFileDialog.getOpenFileName(self, "Import patches", self.m.st.value("card_dir", str(Path.home())), "SysEx (*.syx *.SYX)")
        if f: self.import_file(f)
    def import_file(self, f):
        try: D = syx.read(Path(f).read_bytes())
        except (OSError, ValueError) as e: self.m.error("That SYX file could not be imported", e); return
        self.add_raw([v for _, v in sorted(D.items())])
    def add_raw(self, items):
        """Patches from a file or the synth. Anything outside Roland's documented ranges is refused."""
        new, bad, ids = [], 0, []
        for c, t in items:
            if problems(c, t): bad += 1; continue
            q = Patch(uuid.uuid4().hex[:12], c, t); new.append(q); ids += [x[2] for x in t if x[0] and x[1] == 2 and x[2] not in BUILT_IN]
        over = max(0, len(new) - (128 - len(self.m.p.patches))); new = new[:len(new) - over]
        if not new: self.m.error("No patches were added", "The project already has 128 patches." if over else f"{bad} patches contain values Roland does not document."); return
        self._add(new); cur = self.m.p.settings["card_number"]; ids = list(dict.fromkeys(ids)); self.m.say(f"Added {len(new)} patch{'es' * (len(new) != 1)}" + (f"; skipped {bad} with invalid values" if bad else "") + (f"; {over} did not fit" if over else "") + (f". They use board number {cur}, the same as your card" if ids == [cur] else ""), WARN if bad or over else MINT)
        if len(ids) == 1 and ids[0] != cur and ids[0] not in OFFICIAL: self.ask_number(ids[0])
    def ask_number(self, n):
        b = QMessageBox(QMessageBox.Question, "Board number", f"This uses a wave from board number {n}. Is that your custom card?", QMessageBox.Yes | QMessageBox.No, self); b.setInformativeText(f"Choose Yes only if you made this patch with a wave from the custom card. The card and its patches will then use {n} instead of {self.m.p.settings['card_number']}, and both need exporting again."); b.setAttribute(Qt.WA_DeleteOnClose); b.buttonClicked.connect(lambda x: b.standardButton(x) == QMessageBox.Yes and self._setting("card_number", n)); b.open()
    def _run(self, work, done, title, stopped="Nothing was written."):
        def fail(e):
            if isinstance(e, InterruptedError): self.m.say(f"Cancelled. {stopped}", WARN)
            else: self.m.error(f"{title} did not finish", "\n".join(f"{i.where}: {i.text}" for i in e.issues if i.level == "error") if isinstance(e, CardError) else e)
        self.m.run(work, done, title, fail=fail, exclusive=True)
    def _ready(self, ids=None):
        P = self.m.p; o = options(P); use = plan_use(P, o) if any(l for q in P.patches.values() for l in q.links) else []; keep = P.patches
        if ids:
            class Q: patches = {k: keep[k] for k in ids}
            return finished_patches(Q, use, o.number)
        return finished_patches(P, use, o.number)
    def _save(self, title, name): f, _ = QFileDialog.getSaveFileName(self, title, str(Path(self.m.st.value("card_dir", str(Path.home()))) / name), "SysEx (*.syx)"); return f if not f or f.lower().endswith(".syx") else f + ".syx"
    def export_one(self):
        f = self._save("Export this patch", f"{safe_name(self.cur.name)}.syx")
        if f: self.export_one_to(f)
    def export_one_to(self, f):
        k, d, n = self.cur.id, self.device, self.prof.common
        def work(j): (q, c, t), = self._ready([k]); write_single(f, c, t, d, n)
        self._run(work, lambda _: self.m.say(f"Saved {Path(f).name}. Sending it plays the patch without storing it."), "Exporting the patch")
    def export_bank(self):
        n = len(self.m.p.patches); d = FirstDialog(self, n)
        if d.exec() != QDialog.Accepted: return
        a = d.s.value(); f = self._save("Export the bank", f"{safe_name(self.m.p.name)} bank - overwrites USER {a:03d}-{a + n - 1:03d}.syx")
        if f: self.export_bank_to(f, a)
    def export_bank_to(self, f, a): d, n = self.device, self.prof.common; self._run(lambda j: write_bank(f, [(c, t) for _, c, t in self._ready()], a, d, n), lambda _: self.m.say(f"Saved {Path(f).name}. Sending it overwrites USER {a:03d}-{a + len(self.m.p.patches) - 1:03d}.", WARN), "Exporting the bank")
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
        def done(r): out, rep, card, n = r; self.last = out; self.m.rom._done(rep, card); self.m.say(f"Exported '{out.name}' with {n} patches. All software checks passed; hardware is still untested.")
        self._run(lambda j: export_package(P, f, a, j.progress), done, "Exporting the package")

    # ---- the synthesizer
    def sounding(self):
        """The current patch as it should sound now: wave numbers filled in, mute and solo applied."""
        q = self.cur; use = [dict(id=l[0], layer=l[1]) for l, _ in self._links()]; c, t, _ = resolve(q, use, self.m.p.settings["card_number"])
        for i in range(4): t[i][0] = int(bool(t[i][0]) and (i in self.solo if self.solo else i not in self.mute))
        return c, t
    def _push(self):
        self.audio_changed()
        if self.c_live.isChecked() and self.cur and self.prof.editable and self.m.out_ready():
            c, t = self.sounding()
            if not problems(c, t): self.m.link.live(c, t)
    def _live_on(self, on): self.m.link.forget(); self._push(); self.m.say("Live edit is on. Changes go to the synth's temporary area only." if on else "Live edit is off")
    def live_failed(self, t): self.c_live.setChecked(False); self.m.say(f"Live edit stopped: {t}", ERR)
    def identify(self):
        def done(r):
            p, dev, name = r; self.m.say(f"Found: {name}, device ID {dev}", MINT if p else WARN); S = self.m.p.settings
            if p and (S["device_id"] != dev or len(p) == 1 and S["profile"] != p[0].key):
                self.m.checkpoint(); S["device_id"] = dev
                if len(p) == 1: S["profile"] = p[0].key; S["card_slot"] = S["card_slot"] if S["card_slot"] in p[0].slots else p[0].slots[0]
                self.m.changed(False)
        self._run(lambda j: self.m.link.identify(), done, "Looking for the synthesizer")
    def fetch_current(self): self._run(lambda j: [self.m.link.read_patch()], self.add_raw, "Getting the current patch")
    def fetch_user(self):
        d = RangeDialog(self, "Get USER patches", "They are copied into this project. Nothing changes on the synth.")
        if d.exec() == QDialog.Accepted: self.fetch_range(d.a.value(), d.b.value())
    def fetch_range(self, a, b):
        def work(j):
            out = []
            for i in range(a, b + 1):
                if not j.progress(i - a, b - a + 1): raise InterruptedError
                out.append(self.m.link.read_patch(syx.user(i - 1)))
            return out
        self._run(work, self.add_raw, "Getting patches")
    def backup(self):
        d = RangeDialog(self, "Back up USER patches", "Saves them to a SYX file. All 128 take about a minute.")
        if d.exec() != QDialog.Accepted: return
        f = self._save("Save the backup", f"{self.prof.name} USER {d.a.value():03d}-{d.b.value():03d} backup {datetime.now():%Y-%m-%d %H%M}.syx")
        if f: self.backup_to(f, d.a.value(), d.b.value())
    def backup_to(self, f, a, b): self._run(lambda j: self.m.link.backup(f, a, b, j.progress), lambda w: self.m.say(f"Backed up {len(w)} patches and checked the file"), "Backing up")
    def send_now(self):
        c, t = self.sounding(); bad = problems(c, t)
        if bad: self.m.error("This patch cannot be sent", "; ".join(bad)); return
        self._run(lambda j: self.m.link.send_temp(c, t), lambda _: self.m.say("Sent to the temporary area. Play the synth in Patch mode; nothing was stored."), "Sending the patch", "The temporary area may hold part of the patch.")
    def _kit(self):
        P = self.m.p; k = self.m.kit(); o = options(P)
        class Q: instruments = {k.id: k}
        return next((c, n) for _, c, n in finished_kits(Q, plan_use(P, o), o.number))
    def send_kit(self): self._run(lambda j: self.m.link.send_rhythm(*self._kit()), lambda _: self.m.say(f"Sent {self.m.kit().name} to Part 10. Play it on MIDI channel 10 in a Performance; nothing was stored."), "Sending the drum kit", "The temporary area may hold part of the kit.")
    def write_kit(self):
        d = KitDialog(self, self.m.kit().name)
        if d.exec() == QDialog.Accepted: self.write_kit_confirmed(d.s.value())
    def write_kit_confirmed(self, slot):
        D = self.m.p.folder / "synth backups"; D.mkdir(exist_ok=True); f = D / f"USER rhythm {slot} before {datetime.now():%Y-%m-%d %H%M%S-%f}.syx"
        self._run(lambda j: self.m.link.write_rhythm(*self._kit(), slot, f, True, j.progress), lambda p: self.m.say(f"Wrote and checked USER rhythm set {slot}. The old one is in 'synth backups'."), "Writing the drum kit", "No rhythm set was changed.")
    def write_user(self):
        d = WriteDialog(self, len(self.m.p.patches))
        if d.exec() == QDialog.Accepted: self.write_confirmed(d.s.value(), d.all.isChecked())
    def write_confirmed(self, first, everything):
        """Only reached from the confirmation dialog."""
        ids = list(self.m.p.patches) if everything else [self.cur.id]; n = len(ids); D = self.m.p.folder / "synth backups"; D.mkdir(exist_ok=True); f = D / f"USER {first:03d}-{first + n - 1:03d} before {datetime.now():%Y-%m-%d %H%M%S-%f}.syx"
        self._run(lambda j: self.m.link.write_user([(c, t) for _, c, t in self._ready(ids)], first, f, True, j.progress), lambda p: self.m.say(f"Wrote and checked USER {first:03d}-{first + n - 1:03d}. The old patches are in 'synth backups'."), "Writing to USER memory", "No patch was changed.")


class FirstDialog(QDialog):
    def __init__(self, parent, n):
        from .main import button, label, row
        super().__init__(parent); self.setWindowTitle("Where should the bank go?"); V = QVBoxLayout(self); V.setSpacing(10); self.s = QSpinBox(minimum=1, maximum=129 - n, value=1); self.s.setPrefix("USER "); self.l = label("", None, True); self.s.valueChanged.connect(lambda v: self.l.setText(f"Sending this bank to the synth will overwrite USER {v:03d} to {v + n - 1:03d}. Back those up first.")); self.s.valueChanged.emit(1); self.l.setStyleSheet(f"color:{WARN}")
        V.addLayout(row(label("First patch"), self.s)); V.addWidget(self.l); ok = button("Continue", self.accept, True); ok.setDefault(True); V.addLayout(row(ok, button("Cancel", self.reject))); self.setMinimumWidth(420)


class RangeDialog(QDialog):
    def __init__(self, parent, title, text):
        from .main import button, label, row
        super().__init__(parent); self.setWindowTitle(title); V = QVBoxLayout(self); V.setSpacing(10); self.a, self.b = QSpinBox(minimum=1, maximum=128, value=1), QSpinBox(minimum=1, maximum=128, value=128); self.a.valueChanged.connect(lambda v: self.b.setValue(max(v, self.b.value()))); self.b.valueChanged.connect(lambda v: self.a.setValue(min(v, self.a.value()))); V.addLayout(row(label("From USER"), self.a, label("to"), self.b)); V.addWidget(label(text, "muted", True)); ok = button("Continue", self.accept, True); ok.setDefault(True); V.addLayout(row(ok, button("Cancel", self.reject))); self.setMinimumWidth(400)


class WriteDialog(QDialog):
    """The only route to permanent memory. The button stays off until the box is ticked."""
    def __init__(self, parent, n):
        from .main import button, label, row
        super().__init__(parent); self.setWindowTitle("Write to USER memory"); V = QVBoxLayout(self); V.setSpacing(10); self.one = QRadioButton(f"Only this patch: {parent.cur.name}"); self.all = QRadioButton(f"All {n} patches in the project"); self.one.setChecked(True); self.n = n; self.s = QSpinBox(minimum=1, maximum=128); self.s.setPrefix("USER "); self.l = label("", None, True); self.l.setStyleSheet(f"color:{WARN}"); self.c = QCheckBox(); self.go = button("Write", self.accept, True); self.go.setEnabled(False); self.c.toggled.connect(self.go.setEnabled)
        for w in (self.one, self.all, label("Start at"), self.s, self.l, self.c, label("The app first saves the patches that are there now, then writes, then reads everything back. On the XP-30, Exclusive Protect must be OFF (UTILITY, PROTECT).", "muted", True)): V.addWidget(w)
        self.s.valueChanged.connect(lambda _: self._t()); self.all.toggled.connect(lambda _: self._t()); cancel = button("Cancel", self.reject); cancel.setDefault(True); V.addLayout(row(self.go, cancel)); self.setMinimumWidth(460); self._t()
    def _t(self): k = self.n if self.all.isChecked() else 1; self.s.setMaximum(129 - k); a = self.s.value(); r = f"USER {a:03d}" + (f" to {a + k - 1:03d}" if k > 1 else ""); self.c.setChecked(False); self.l.setText(f"This permanently replaces {r} on your synthesizer."); self.c.setText(f"Yes, replace {r}")


class KitDialog(QDialog):
    """The only route to a permanent rhythm set."""
    def __init__(self, parent, name):
        from .main import button, label, row
        super().__init__(parent); self.setWindowTitle("Write the drum kit"); V = QVBoxLayout(self); V.setSpacing(10); self.s = QSpinBox(minimum=1, maximum=2); self.s.setPrefix("USER rhythm set "); self.c = QCheckBox(); self.go = button("Write", self.accept, True); self.go.setEnabled(False); self.c.toggled.connect(self.go.setEnabled)
        for w in (label(f"Store {name} on the synthesizer", "h"), self.s, self.c, label("The app first saves the rhythm set that is there now, then writes, then reads it back. On the XP-30, Exclusive Protect must be OFF (UTILITY, PROTECT).", "muted", True)): V.addWidget(w)
        self.s.valueChanged.connect(self._t); cancel = button("Cancel", self.reject); cancel.setDefault(True); V.addLayout(row(self.go, cancel)); self.setMinimumWidth(460); self._t()
    def _t(self, *_): self.c.setChecked(False); self.c.setText(f"Yes, permanently replace USER rhythm set {self.s.value()}")


class WaveBrowser(QDialog):
    def __init__(self, page, t):
        from .main import button, label, row, table
        super().__init__(page); self.page, self.t = page, t; self.setWindowTitle(f"Choose a wave for tone {t + 1}"); self.resize(620, 520); V = QVBoxLayout(self); V.setSpacing(8); self.src = _combo([], 22); self.q = QLineEdit(); self.q.setPlaceholderText("Search name or number"); self.q.textChanged.connect(self.fill); self.board = QSpinBox(minimum=1, maximum=127, value=1); self.board.setPrefix("Board "); self.board.valueChanged.connect(self.fill); self.src.addItem("Your card", "card")
        for (g, i), (n, c) in WAVES.items(): self.src.addItem(n, (g, i, c))
        for i in page.prof.built_in: self.src.addItem(f"{BUILT[i][0]} board (built in)", (2, i, BUILT[i][1]))
        self.src.addItem("Another expansion board", (2, None, 255)); self.src.currentIndexChanged.connect(self.fill); h = row(self.src, self.board, self.q, stretch=False); h.setStretch(2, 1); V.addLayout(h); self.tb = table(["No.", "Wave"], 1); self.tb.setSelectionMode(QAbstractItemView.SingleSelection); self.tb.cellDoubleClicked.connect(lambda *_: self.use()); self.tb.setAccessibleName("Waves"); V.addWidget(self.tb, 1); self.note = label("", "muted", True); V.addWidget(self.note)
        self.b_use = button("Use this wave", self.use, True); self.b_hear = button("Hear it", self.hear, tip="Plays your card sound on the keyboard below"); self.b_names = button("Load names…", self.load, tip="A text or CSV file with one wave name per line, in order"); V.addLayout(row(self.b_use, self.b_hear, self.b_names, QWidget(), button("Close", self.reject)))
        q = page.cur
        if not q.links[t] and (q.tones[t][0] or not page._links()):
            g, i = q.t(t, "group"), q.t(t, "group_id"); k = next((n for n in range(1, self.src.count()) if self.src.itemData(n)[:2] == (g, i)), self.src.count() - 1); self.board.setValue(i); self.src.setCurrentIndex(k)
        self.fill(); r = next((r for r in range(self.tb.rowCount()) if self.tb.item(r, 0).data(Qt.UserRole) == (q.links[t] or q.t(t, "wave"))), 0); self.tb.selectRow(r)
    def _src(self):
        d = self.src.currentData()
        return d if d == "card" or d[1] is not None else (2, self.board.value(), 255)
    def fill(self, *_):
        from .main import cell
        d, s = self._src(), self.q.text().lower(); card = d == "card"; self.board.setVisible(self.src.currentIndex() == self.src.count() - 1); rows = [(l, f"{n + 1:03d}", x) for n, (l, x) in enumerate(self.page._links())] if card else [(n, f"{n + 1:03d}", (self.page.m.wave_names.get(f"{d[0]}:{d[1]}", []) + [""] * 255)[n]) for n in range(d[2])]
        rows = [r for r in rows if s in r[1] or s in r[2].lower()]; self.tb.setRowCount(len(rows)); [(self.tb.setItem(r, 0, cell(a, MUTED, k)), self.tb.setItem(r, 1, cell(b or "Name not loaded", TEXT if b else MUTED))) for r, (k, a, b) in enumerate(rows)]; self.b_hear.setVisible(card); self.b_names.setVisible(not card)
        self.note.setText("Sounds you made in this app and ticked for the card." if card else "The app does not include Roland's wave names. You can load your own list, or pick by number and listen on the synth with Live edit."); self.tb.selectRow(0) if rows else None; self.b_use.setEnabled(bool(rows))
    def _row(self): i = self.tb.item(self.tb.currentRow(), 0); return i.data(Qt.UserRole) if i else None
    def use(self):
        k, d = self._row(), self._src()
        if k is None: return
        self.page.set_wave(self.t, k) if d == "card" else self.page.set_wave(self.t, None, d[0], d[1], k); self.accept()
    def hear(self):
        k = self._row()
        if k: self.page.hear = k; self.page.audio_changed(); self.page.m.say("Play the keyboard to hear it")
    def load(self):
        f, _ = QFileDialog.getOpenFileName(self, "Load wave names", str(Path.home()), "Text or CSV (*.txt *.csv)")
        if f: self.load_file(f)
    def load_file(self, f):
        import csv
        d = self._src(); out = {}
        try:
            for n, r in enumerate(x for x in csv.reader(Path(f).read_text("utf-8-sig", errors="replace").splitlines()) if x and any(c.strip() for c in x)): num = r[0].strip(); out.update({int(num) - 1: r[1].strip()[:40]} if len(r) > 1 and num.isdigit() else {n: num[:40]})
        except (OSError, ValueError, csv.Error) as e: self.page.m.error("Those names could not be loaded", e); return
        self.page.m.set_wave_names(f"{d[0]}:{d[1]}", [out.get(i, "") for i in range(d[2])]); self.fill(); self.page._values()
