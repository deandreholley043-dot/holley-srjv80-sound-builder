"""Main window, pages and the background-job plumbing."""
from __future__ import annotations
import re, copy, json, logging, os, platform, shutil, sys, tempfile, traceback, uuid
from dataclasses import replace
from pathlib import Path
import numpy as np
from PySide6.QtCore import (Qt, QObject, QRunnable, QThreadPool, QTimer, Signal, QSettings, QStandardPaths, QUrl, QEvent, QSignalBlocker)
from PySide6.QtGui import QAction, QColor, QIcon, QDesktopServices, QKeySequence
from PySide6.QtWidgets import *
from .. import APP_NAME, __version__, DSP_VERSION, feedback, tones
from ..analysis import KINDS, note_name, db, spectrum
from ..engine import Engine, MidiIn, MidiOut, Sound
from ..midi.link import Link
from ..drums import NAMES
from ..loopstyles import STYLES, ONESHOT
from ..project import Project, ProjectError, Instrument, Zone, safe_name
from ..recipe import Recipe, RATES, carry_loop, out_rate, publish_audio, rendered_frames
from ..wavio import write_wav, quantize
from ..stereo import SIDES, advice, prepare, switch
from . import theme
from .theme import MINT, ERR, WARN, MUTED, TEXT
from .cardpage import CardPage
from .patchpage import PatchPage
from .fxpage import FxPage
from .layerpage import LayerPage
from .widgets import WaveView, SeamView, SpectrumView, MapView, Piano

log = logging.getLogger("holley")
KEYS = {k: i for i, k in enumerate("ZSXDCVGBHNJM")} | {k: 12 + i for i, k in enumerate("Q2W3ER5T6Y7UI9O0P")}
STATE = {"none": ("No loop", MUTED), "passed": ("Loop passed", MINT), "review": ("Needs review", WARN),
         "manual": ("Set by hand", TEXT), "locked": ("Locked", MINT)}


def label(t, name=None, wrap=False):
    l = QLabel(t); l.setWordWrap(wrap)
    if name: l.setObjectName(name)
    return l
def button(t, fn, primary=False, tip=""):
    b = QPushButton(t); b.clicked.connect(lambda *_: fn()); b.setToolTip(tip)
    if primary: b.setObjectName("primary")
    return b
def row(*w, stretch=True, space=8):
    h = QHBoxLayout(); h.setSpacing(space); h.setContentsMargins(0, 0, 0, 0)
    for x in w: h.addLayout(x) if isinstance(x, QLayout) else h.addWidget(x)
    if stretch: h.addStretch(1)
    return h
def card(*items, space=8):
    f = QFrame(); f.setObjectName("card"); v = QVBoxLayout(f); v.setContentsMargins(12, 10, 12, 12); v.setSpacing(space)
    for x in items: v.addLayout(x) if isinstance(x, QLayout) else v.addWidget(x)
    return f
def table(cols, stretch=0):
    t = QTableWidget(0, len(cols)); t.setHorizontalHeaderLabels(cols); t.verticalHeader().hide(); t.setShowGrid(False)
    t.verticalHeader().setDefaultSectionSize(38); t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers); t.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel); h = t.horizontalHeader(); h.setHighlightSections(False); h.setFixedHeight(34)
    h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    for i in range(len(cols)): h.setSectionResizeMode(i, QHeaderView.Stretch if i == stretch else QHeaderView.ResizeToContents)
    return t
def cell(t, color=None, data=None):
    i = QTableWidgetItem(str(t))
    if color: i.setForeground(QColor(color))
    if data is not None: i.setData(Qt.UserRole, data)
    return i


class NoteSpin(QSpinBox):
    """Shows C4 instead of 60; accepts either."""
    def __init__(self, v=60): super().__init__(); self.setRange(0, 127); self.setValue(v)
    def textFromValue(self, v): return note_name(v)
    def valueFromText(self, t):
        from ..sfz import parse_key
        try: return max(0, min(127, parse_key(t)))
        except ValueError: return self.value()
    def validate(self, t, p):
        from PySide6.QtGui import QValidator
        from ..sfz import parse_key
        try: return (QValidator.Acceptable if 0 <= parse_key(t) <= 127 else QValidator.Intermediate, t, p)
        except ValueError: return (QValidator.Intermediate if len(t) < 5 else QValidator.Invalid, t, p)


class _Sig(QObject):
    done = Signal(object); fail = Signal(object); step = Signal(int, int)


class Job(QRunnable):
    def __init__(self, fn): super().__init__(); self.setAutoDelete(False); self.fn, self.sig, self.cancel = fn, _Sig(), False
    def progress(self, i, n): self.sig.step.emit(i, n); return not self.cancel
    def run(self):
        try: r = self.fn(self)
        except Exception as e: log.error("%s", traceback.format_exc()); self.sig.fail.emit(e)
        else: self.sig.done.emit(r)


class Main(QMainWindow):
    def __init__(self, project: Project, settings: QSettings, audio=True):
        super().__init__(); self.st = settings; self.p = project; self.cur = None; self.ins = None
        self.jobs, self.busy = set(), None; self.undo_, self.redo_ = [], []; self.engine = Engine(); self._rev = 0; self._octave = 48; self._keys = {}
        self.midi_sig = _Sig(); self.midi = MidiIn(self.engine, lambda n, on: self.midi_sig.step.emit(n, on), lambda b: self.link.feed(b)); self.out = MidiOut(); self.link = Link(self.out.send); self.link.on_error = lambda t: self.link_sig.fail.emit(t); self.link_sig = _Sig(); self.link_sig.fail.connect(lambda t: self.pat.live_failed(t)); self._kit_sig = self._kit_id = ""; self.keys_out = False; self.wave_names = {}; self._load_names(); self.midi_sig.step.connect(lambda n, on: self.piano.hold(n, "midi", bool(on)))
        self.setWindowTitle(APP_NAME); self.setWindowIcon(QIcon(str(Path(__file__).parents[1] / "assets" / "icon.png"))); self.setMinimumSize(1200, 660); self.resize(1280, 820); self.setAcceptDrops(True)
        self._build(); self._shortcuts()
        self.t_save = QTimer(self, singleShot=True, interval=700, timeout=self.save); self.t_aud = QTimer(self, singleShot=True, interval=90, timeout=self._load_audition)
        self.t_ui = QTimer(self, interval=33, timeout=self._tick); self.t_ui.start()
        self.engine.volume = float(self.st.value("volume", 70)) / 100
        if audio:
            self.start_audio()
            name = self.st.value("midi", "")
            if name:
                try: self.midi.open(name)
                except Exception as e: self.say(str(e), WARN)
            name = self.st.value("midi_out", "")
            if name:
                try: self.out.open(name)
                except Exception as e: self.say(str(e), WARN)
        QApplication.instance().installEventFilter(self); self.use_project(project)

    # ---------------------------------------------------------------- layout
    def _build(self):
        root = QWidget(); root.setObjectName("page"); self.setCentralWidget(root); V = QVBoxLayout(root); V.setContentsMargins(14, 12, 14, 10); V.setSpacing(10)
        self.l_proj = label("", "muted"); self.b_keys = QPushButton(); self.b_keys.setCheckable(True); self.b_keys.toggled.connect(self.set_keyboard); self.b_keys.setToolTip("Show or hide the playable keyboard (F8)")
        self.b_undo = button("Undo", self.undo, tip="Ctrl+Z"); self.b_redo = button("Redo", self.redo, tip="Ctrl+Y"); self.b_file = QPushButton("Project"); m = QMenu(self.b_file); self.b_file.setMenu(m)
        for t, f, k in (("New project…", self.new_project, "Ctrl+N"), ("Open project…", self.open_project, "Ctrl+O"), ("Save a copy as…", self.save_as, "Ctrl+Shift+S"), ("Show project folder", self.show_folder, None)):
            a = QAction(t, self); a.triggered.connect(lambda *_, f=f: f()); m.addAction(a); self.addAction(a)
            if k: a.setShortcut(QKeySequence(k))
        V.addLayout(row(label("Holley SR-JV80 Sound Builder", "title"), self.l_proj, QWidget(), stretch=False)); top = V.itemAt(0).layout(); top.setStretch(2, 1)
        for w in (self.b_undo, self.b_redo, self.b_file, self.b_keys): top.addWidget(w)
        mid = QHBoxLayout(); mid.setSpacing(14); V.addLayout(mid, 1); self.nav = QListWidget(); self.nav.setObjectName("nav"); self.nav.setFixedWidth(190); self.nav.setAccessibleName("Pages"); mid.addWidget(self.nav)
        self.stack = QStackedWidget(); mid.addWidget(self.stack, 1); self.lib, self.wave, self.map, self.sett = Library(self), WavePage(self), MapPage(self), SettingsPage(self); self.rom = CardPage(self); self.pat = PatchPage(self); self.lay = LayerPage(self); self.fxp = FxPage(self)
        for t, w in (("Sample library", self.lib), ("Wave & pitch analyzer", self.wave), ("Dry effects", self.fxp), ("Combine two sounds", self.lay), ("Multisample mapping", self.map), ("ROM build & capacity", self.rom), ("Four-tone patch editor", self.pat), ("Settings & QA", self.sett)):
            self.nav.addItem(t); w.setObjectName("page"); self.stack.addWidget(w)
        self.nav.currentRowChanged.connect(self._page)
        # keyboard dock
        self.dock = QFrame(); self.dock.setObjectName("card"); d = QVBoxLayout(self.dock); d.setContentsMargins(10, 8, 10, 8); d.setSpacing(6); self.targets = QButtonGroup(self); tb = []
        for i, (k, t, tip) in enumerate((("original", "Original", "The untouched recording"), ("processed", "Processed", "With your edits and loop"),
                                         ("final", "Final WAV", "Exactly what a 24-bit export contains"), ("instrument", "Instrument", "The mapped instrument, across the keyboard"), ("card", "Card", "Decoded from the card image. Build or preview a card first."))):
            b = QPushButton(t); b.setCheckable(True); b.setToolTip(tip); b.key = k; self.targets.addButton(b, i); tb.append(b)
        self.targets.button(1).setChecked(True); self.targets.button(4).setEnabled(False); self.targets.idClicked.connect(lambda _: self.audition())
        self.vel = QSlider(Qt.Horizontal, minimum=1, maximum=127, value=100); self.vel.setFixedWidth(64); self.vel.setAccessibleName("Velocity"); self.l_vel = label("Velocity 100", "muted"); self.l_vel.setFixedWidth(78); self.vel.valueChanged.connect(lambda v: self.l_vel.setText(f"Velocity {v}"))
        self.vol = QSlider(Qt.Horizontal, minimum=0, maximum=100, value=int(self.st.value("volume", 70))); self.vol.setFixedWidth(64); self.vol.setAccessibleName("Volume"); self.vol.valueChanged.connect(self._volume)
        self.c_match = QCheckBox("Match"); self.c_match.setAccessibleName("Match levels"); self.c_match.setToolTip("Play every target at the same loudness for a fair comparison"); self.c_match.toggled.connect(lambda _: self.audition())
        self.b_sus = QPushButton("Sustain"); self.b_sus.setCheckable(True); self.b_sus.toggled.connect(self.engine.sustain); self.l_note = label("", "muted"); self.l_note.setMinimumWidth(70)
        d.addLayout(row(label("Play", "muted"), *tb, QWidget(), self.l_note, self.l_vel, self.vel, label("Volume", "muted"), self.vol, self.c_match, self.b_sus, button("Stop", self.stop_notes, tip="Fade out all notes (Esc)"), button("Panic", self.panic, tip="Cut all sound at once"), stretch=False, space=7))
        d.itemAt(0).layout().setStretch(6, 1); self.piano = Piano(); self.piano.note_on.connect(lambda n: self.play(n, "ui")); self.piano.note_off.connect(lambda n: self.note_off(n, "ui"))
        lo, hi = button("◀", lambda: self.piano.shift(-1), tip="Lower octave"), button("▶", lambda: self.piano.shift(1), tip="Higher octave")
        for b, n in ((lo, "Lower octave"), (hi, "Higher octave")): b.setFixedSize(34, 104); b.setAccessibleName(n); b.setStyleSheet("padding:0")
        d.addLayout(row(lo, self.piano, hi, stretch=False, space=5)); V.addWidget(self.dock)
        self.bar = QProgressBar(); self.bar.setFixedWidth(150); self.bar.setTextVisible(False); self.bar.hide(); self.b_cancel = button("Cancel", self._cancel); self.b_cancel.hide()
        self.l_status = label(""); self.l_audio = label("", "muted"); V.addLayout(row(self.l_status, self.bar, self.b_cancel, QWidget(), self.l_audio, stretch=False)); V.itemAt(V.count() - 1).layout().setStretch(3, 1)

    def _shortcuts(self):
        for k, f in (("Ctrl+Z", self.undo), ("Ctrl+Y", self.redo), ("Ctrl+Shift+Z", self.redo), ("F8", self.b_keys.toggle), ("Escape", self.stop_notes), ("Ctrl+I", self.lib.import_files)):
            a = QAction(self); a.setShortcut(QKeySequence(k)); a.triggered.connect(lambda *_, f=f: f()); self.addAction(a)

    # ---------------------------------------------------------------- status and jobs
    def say(self, t, col=MINT): self.l_status.setText(f"● {t}"); self.l_status.setStyleSheet(f"color:{col}"); log.info(t)
    def error(self, title, e):
        self.say(title, ERR); box = QMessageBox(QMessageBox.Warning, APP_NAME, title, parent=self); box.setInformativeText(str(e)); box.setAttribute(Qt.WA_DeleteOnClose); box.open()

    def run(self, fn, done, title="", fail=None, exclusive=False):
        """Run fn(job) on a worker. Exclusive jobs show progress and block each other."""
        if exclusive and self.busy: self.say("Please wait for the current task to finish", WARN); return None
        j = Job(fn); proj = self.p; self.jobs.add(j)
        def end(ok, v):
            self.jobs.discard(j)
            if self.busy is j: self.busy = None; self.bar.hide(); self.b_cancel.hide(); self._enable()
            if proj is not self.p: return
            if ok: done(v)
            elif fail: fail(v)
            else: self.error(f"{title or 'That'} did not finish", v)
        j.sig.done.connect(lambda v: end(True, v)); j.sig.fail.connect(lambda e: end(False, e))
        if exclusive:
            self.busy = j; self.bar.setRange(0, 0); self.bar.show(); self.b_cancel.show(); self.say(f"{title}…"); j.sig.step.connect(lambda i, n: (self.bar.setRange(0, n), self.bar.setValue(i))); self._enable()
        QThreadPool.globalInstance().start(j); return j

    def _cancel(self):
        if self.busy: self.busy.cancel = True; self.say("Cancelling…", WARN)
    def _enable(self):
        b = self.busy is None; self.b_undo.setEnabled(b and bool(self.undo_)); self.b_redo.setEnabled(b and bool(self.redo_)); self.b_file.setEnabled(b); self.lib.enable(b); self.map.enable(b); self.rom.enable(b); self.pat.enable(b); self.lay.enable(b); self.fxp.enable(b)

    # ---------------------------------------------------------------- project
    def use_project(self, p):
        self.fxp.commit(); self.panic(); self.p = p; self.cur = self.ins = None; self.undo_.clear(); self.redo_.clear(); self.targets.button(1).setChecked(True); self.rom.reset(); self.l_proj.setText(p.name); self.piano.clear()
        self.ins = next(iter(p.instruments.values()), None); self.st.setValue("last_project", str(p.folder))
        with QSignalBlocker(self.b_keys): self.b_keys.setChecked(bool(p.settings.get("keyboard", True)))
        self._keyboard_ui(); self.refresh(); self._enable(); self.nav.setCurrentRow(0); ids = list(p.assets)
        if ids: self.select(ids[0])
        else: self.select(None)
        miss = p.missing(); self.say(f"{len(miss)} original recordings are missing from the project folder" if miss else "Ready", WARN if miss else MINT)

    def save(self):
        try: self.p.save(); return True
        except OSError as e: self.error("The project could not be saved", e); return False
    def new_project(self):
        f, _ = QFileDialog.getSaveFileName(self, "New project", str(self.p.folder.parent / "New Sounds.holley"), "Holley project (*.holley)")
        if not f or not self.save(): return
        try: self.use_project(Project.create(f if f.endswith(".holley") else f + ".holley"))
        except (OSError, ProjectError) as e: self.error("The project could not be created", e)
    def open_project(self):
        f, _ = QFileDialog.getOpenFileName(self, "Open the project.json inside a .holley folder", str(self.p.folder.parent), "Holley project (project.json)")
        if not f or not self.save(): return
        try: p = Project.open(Path(f).parent); p.snapshot(); self.use_project(p)
        except (OSError, ProjectError) as e: self.error("The project could not be opened", e)
    def save_as(self):
        f, _ = QFileDialog.getSaveFileName(self, "Save a copy as", str(self.p.folder.parent / f"{self.p.name} copy.holley"), "Holley project (*.holley)")
        if not f: return
        self.run(lambda j: self.p.copy_to(f if f.endswith(".holley") else f + ".holley"), self.use_project, "Copying the project", exclusive=True)
    def show_folder(self): QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.p.folder)))

    # ---------------------------------------------------------------- editing with undo
    def _state(self):
        return ([(a, dict(a.__dict__, recipe=replace(a.recipe))) for a in self.p.assets.values()], copy.deepcopy(list(self.p.instruments.values())), copy.deepcopy(list(self.p.patches.values())), dict(self.p.settings))
    def checkpoint(self): self.undo_.append(self._state()); del self.undo_[:-100]; self.redo_.clear()
    def changed(self, audio=True): self._rev += 1; self.t_save.start(); self._enable(); self.refresh(); (self.audition() if audio else None)
    def _swap(self, src, dst):
        if not src or self.busy: return
        dst.append(self._state()); A, I, Q, S = src.pop(); self.p.assets.clear(); self.p.instruments.clear(); self.p.patches.clear(); self.p.patches.update((q.id, q) for q in Q); self.p.settings.update({k: S[k] for k in ("card_number", "card_slot", "device_id", "profile")})
        for a, d in A: a.__dict__.update(d, recipe=replace(d["recipe"])); self.p.assets[a.id] = a
        for i in I: self.p.instruments[i.id] = i
        self.ins = self.p.instruments.get(self.ins.id if self.ins else "") or next(iter(self.p.instruments.values()), None)
        self.changed(); self.select(self.cur.id if self.cur and self.cur.id in self.p.assets else next(iter(self.p.assets), None))
    def undo(self): self.fxp.commit(); self._swap(self.undo_, self.redo_)
    def redo(self): self.fxp.commit(); self._swap(self.redo_, self.undo_)

    def edit(self, a, state=None, also=None, **k):
        """Change recipe fields of one sound. `also` holds finished recipes for other sounds, changed in the same undo step."""
        new = replace(a.recipe, **k)
        if new == a.recipe and not also and (state is None or state == a.loop_state): return
        self.checkpoint(); carry_loop(a.recipe, new, a.frames, a.rate)
        if new.loop_style not in ONESHOT and not new.looped: new.loop_style = "oneshot"; state = state or "none"; self.say("The loop no longer fits, so it was removed", WARN)
        a.recipe = new
        if state: a.loop_state = state
        for i, r in (also or {}).items():
            if r.loop_style not in ONESHOT and not r.looped: r.loop_style = "oneshot"; self.p.assets[i].loop_state = "none"
            self.p.assets[i].recipe = r
        self.changed(); self.wave.reload(True)

    def refresh(self): self.lib.refill(); self.map.refill(); self.rom.refill(); self.pat.refill(); self.lay.refill(); self.fxp.refill()
    def select(self, aid):
        self.fxp.commit(); self.cur = self.p.assets.get(aid) if aid else None; self.lib.show_detail(); self.wave.reload(); self.fxp.refill(); self._enable()
        if self.cur and self.cur.recipe.pitched: self.piano.reveal(self.cur.recipe.root)
        self.audition()
    def _page(self, i):
        self.fxp.commit(); self.stack.setCurrentIndex(i)
        w = self.stack.currentWidget()
        if w is self.map and self.ins and self.ins.zones: self.targets.button(3).setChecked(True); self.audition()
        elif w in (self.lib, self.wave, self.fxp) and self.targets.checkedId() in (3, 4): self.targets.button(1).setChecked(True); self.audition()
        if w is self.rom: self.rom.shown()
        if w is self.fxp: self.fxp.shown()
        if w is self.lay: self.lay.shown()
        elif w is self.pat or getattr(self, "_was", None) in (self.lay, self.pat, self.fxp) or w is self.fxp: self.audition()
        if w is self.sett: self.sett.fill()
        self._was = w

    # ---------------------------------------------------------------- playing
    def target(self): return self.targets.checkedButton().key
    def audition(self): self.t_aud.start()

    def kit(self):
        I = self.p.instruments; k = self.ins if self.ins and self.ins.rhythm else I.get(self._kit_id); k = k if k and k.rhythm and k.id in I else next((i for i in I.values() if i.rhythm and i.zones), None); self._kit_id = k.id if k else ""; return k
    def _load_audition(self):
        p, a, tgt, match, ins = self.p, self.cur, self.target(), self.c_match.isChecked(), copy.deepcopy(self.ins)
        rev = self._aud = getattr(self, "_aud", 0) + 1; cur = replace(a.recipe) if a else None
        rec = {k: replace(v.recipe) for k, v in p.assets.items()}
        self.piano.root = a.recipe.root if a and a.recipe.pitched and tgt not in ("instrument", "card") else None
        page = self.stack.currentWidget()
        if page is self.fxp: match = match or self.fxp.match.isChecked(); cur = self.fxp.heard(cur, a) if a else None
        own = page is self.lay or page is self.pat; pz = self.pat.audio_zones() if page is self.pat else []
        for b in self.targets.buttons(): b.setEnabled(not own and (b.key != "card" or self.rom.ready()))
        if own: self.piano.root = None
        self.piano.zones = {k for z in pz for k in range(z[0], z[1] + 1)} if pz else None if own else {k for z in ins.zones for k in range(z.lo, z.hi + 1)} if tgt == "instrument" and ins else None; self.piano.update()

        def make(a, r, tgt, drum=False, side="", pan=0.0):
            rate = a.rate; style, s, e = "oneshot", 0, 0
            if tgt == "original": y = p.original(a)
            else:
                y = p.processed(a, r); rate = out_rate(r, a.rate)
                if tgt == "final":
                    y, loop = publish_audio(y, r); y = quantize(y, 24)[0] / 2 ** 23
                    if loop: style, (s, e) = ("sustain_release" if r.loop_style == "sustain_release" else "forward"), loop
                else: style, s, e = r.loop_style, r.loop_start, r.loop_end
                if style not in ONESHOT and e - s < 4: style = "oneshot"
            g = 1.0
            if match: g = min(8, .1 / max(1e-4, float(np.sqrt(np.mean(np.square(y))))))
            if side and y.shape[1] > 1: y = y[:, [SIDES[side]]]
            return Sound.make(y, rate, r.root + r.cents / 100, style, s, e, track=r.pitched, gain=g, hold=drum or a.sound_kind == "bell" and style in ONESHOT, decay=p.tail_decay(a, r) if tgt in ("processed", "final") and r.tail else 0.0, pan=pan)

        def z_make(i): return make(p.assets[i], rec[i], "processed", True)
        kit = self.kit(); kit = copy.deepcopy(kit) if kit else None; sig = repr((kit.zones, [rec[z.asset] for z in kit.zones], match)) if kit else ""
        if sig != self._kit_sig:                 # MIDI channel 10 always plays the drum kit
            self._kit_sig = sig; self.run(lambda _: kit_zones(kit, z_make) if kit else [], lambda z, s=sig: self.engine.set_kit(z) if s == self._kit_sig else None, fail=lambda e: self.say(f"The drum kit cannot be played: {e}", ERR))
        lay = self.lay.audio if self.stack.currentWidget() is self.lay else None
        def work(_):
            if page is self.pat: c = {k: make(p.assets[k[0]], rec[k[0]], "processed", *k[1:]) for k in {z[4:] for z in pz}}; return [(*z[:4], c[z[4:]]) for z in pz]
            if page is self.lay: return [(0, 127, 1, 127, Sound.make(lay[0], lay[1], lay[2]))] if lay else []
            if tgt == "card": return self.rom.zones()
            if tgt == "instrument":
                if not ins: return []
                c = {}
                return kit_zones(ins, z_make) if ins.rhythm else [(z.lo, z.hi, z.lovel, z.hivel, c.setdefault(z.asset, None) or c.update({z.asset: make(p.assets[z.asset], rec[z.asset], "processed", ins.drum)}) or c[z.asset]) for z in ins.zones]
            return [(0, 127, 1, 127, make(a, cur, tgt))] if a else []
        def done(z):
            if rev == self._aud: self.engine.set_zones(z)
        self.run(work, done, fail=lambda e: self.say(f"Cannot play this sound: {e}", ERR))

    # ---- synthesizer
    def goto(self, w): self.nav.setCurrentRow(self.stack.indexOf(w))
    def out_ready(self): return bool(self.out.port)
    def midi_ready(self): return bool(self.out.port and self.midi.port)
    def synth_text(self):
        if self.midi_ready(): return f"Connected to {self.out.name} and {self.midi.name}"
        if self.out.port: return "MIDI output only: choose an input in Settings to read patches"
        return "Not connected. Choose the MIDI input and output in Settings."
    def synth_keys(self, on):
        if self.keys_out and self.out.port: self._silence()
        self.panic(); self.keys_out = on; self.say("The keyboard now plays the synth" if on else "The keyboard plays samples again")
    def _silence(self):
        try: self.link.silence(int(self.st.value("midi_ch", 1)))
        except OSError as e: self.say(str(e), ERR)
    def note_off(self, n, src):
        if self.keys_out: self._send_note(n, 0)
        else: self.engine.off(n, src)
    def _send_note(self, n, v):
        try: self.link.note(n, v, int(self.st.value("midi_ch", 1)))
        except OSError as e: self.keys_out = False; self.pat.c_keys.setChecked(False); self.say(str(e), ERR)
    def _load_names(self):
        try: self.wave_names = {k: [str(x) for x in v] for k, v in json.loads((data_dir() / "wave_names.json").read_text("utf-8")).items()}
        except (OSError, ValueError, AttributeError): pass
    def set_wave_names(self, k, v): self.wave_names[k] = v; (data_dir() / "wave_names.json").write_text(json.dumps(self.wave_names), "utf-8")

    def play(self, n, src):
        if self.keys_out: self._send_note(n, self.vel.value()); return
        self.engine.on(n, self.vel.value(), src)
        if not self.engine.stream: self.say(self.engine.error or "No audio output", WARN)
    def stop_notes(self): self.engine.stop(); self.keys_out and self._silence(); self._keys.clear(); self.b_sus.setChecked(False); self.piano.clear()
    def panic(self): self.engine.panic(); self.keys_out and self._silence(); self._keys.clear(); self.b_sus.setChecked(False); self.piano.clear()
    def _volume(self, v): self.engine.volume = v / 100; self.st.setValue("volume", v)

    def set_keyboard(self, on): self.p.settings["keyboard"] = bool(on); self._keyboard_ui(); self.t_save.start()
    def _keyboard_ui(self):
        on = self.b_keys.isChecked(); self.b_keys.setText(f"Keyboard: {'ON' if on else 'OFF'}"); self.dock.setVisible(on)
        if not on:
            if self.keys_out: self._silence()
            for s in ("ui", "keys"): self.engine.release_source(s); self.piano.clear({"ui": "mouse"}.get(s, s))
            self._keys.clear(); self.b_sus.setChecked(False)

    def eventFilter(self, o, e):
        t = e.type()
        if t in (QEvent.KeyPress, QEvent.KeyRelease) and self.b_keys.isChecked() and not e.isAutoRepeat():
            k = e.key(); c = chr(k) if 48 <= k <= 90 else ""
            if t == QEvent.KeyRelease and k in self._keys:
                n = self._keys.pop(k); self.note_off(n, "keys"); self.piano.hold(n, "keys", False)
            elif t == QEvent.KeyPress and c in KEYS and not (e.modifiers() & ~(Qt.ShiftModifier | Qt.KeypadModifier)) and self._typing_ok() and k not in self._keys:
                n = self._octave + KEYS[c]
                if n < 128: self._keys[k] = n; self.play(n, "keys"); self.piano.hold(n, "keys", True)
                return True
        elif t == QEvent.Wheel and isinstance(o, (QAbstractSpinBox, QComboBox)) and not o.hasFocus():
            e.ignore(); return True             # scrolling a panel must not change values under the pointer
        elif t == QEvent.ApplicationDeactivate and self._keys:
            self.engine.release_source("keys"); self._keys.clear(); self.piano.clear("keys")
        return super().eventFilter(o, e)

    def _typing_ok(self):
        f = QApplication.focusWidget()
        return self.isActiveWindow() and not isinstance(f, (QLineEdit, QAbstractSpinBox, QPlainTextEdit, QComboBox)) and not QApplication.activePopupWidget()

    def start_audio(self):
        d = self.st.value("audio_device", ""); dev = next((i for i, n in Engine.devices() if n == d), None); ok = self.engine.start(dev, int(self.st.value("block", 512)))
        if ok and d and dev is None: self.say("Your chosen audio device is not connected; using the default one", WARN)
        self._aud_label(); return ok
    def _aud_label(self): self.l_audio.setText(f"Audio {self.engine.rate / 1000:g} kHz" if self.engine.stream else "No audio output")

    def _tick(self):
        e = self.engine; txt = ""
        if e.active: txt = f"{note_name(e.note)}  {db(e.peak):.0f} dB" if e.note >= 0 else ""
        hot = e.clips != getattr(self, "_clips", 0); self._clips = e.clips
        if hot: self._hot = 30
        self._hot = max(0, getattr(self, "_hot", 0) - 1); self.l_note.setText(txt + ("  CLIPPING" if self._hot else "")); self.l_note.setStyleSheet(f"color:{ERR if self._hot else MUTED}")
        if self.stack.currentIndex() == 1: self.wave.cursor(e.cursor if e.active and self.target() not in ("instrument", "card") else -1)
        if e.stream is None and e.error and self.l_audio.text() != "No audio output": self._aud_label()

    # ---------------------------------------------------------------- window events
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls(): e.acceptProposedAction()
    def dropEvent(self, e): self.lib.import_paths([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
    def closeEvent(self, e):
        self.fxp.commit()
        if self.busy: self.busy.cancel = True
        if not self.save() and QMessageBox.question(self, APP_NAME, "The project could not be saved. Close anyway and lose recent changes?") != QMessageBox.Yes: e.ignore(); return
        QApplication.instance().removeEventFilter(self); self.t_ui.stop(); self.engine.close(); self.keys_out and self._silence(); self.midi.close(); self.out.close(); QThreadPool.globalInstance().waitForDone(5000); e.accept()


# ==================================================================== library
NOTE_TAIL = re.compile(r"(?i)[ _-]+[a-g](#|s|b)?-?\d$")


def kit_zones(ins, make):
    c = {}
    for z in ins.zones: c.setdefault(z.asset, None) or c.update({z.asset: make(z.asset)})
    return [(z.lo, z.hi, z.lovel, z.hivel, replace(c[z.asset], track=False, hold=True, gain=c[z.asset].gain * z.level / 100, pan=z.pan / 64, tune=z.tune, group=z.mute)) for z in ins.zones]


class EvenDialog(QDialog):
    """What sticks out, what the correction does about it, and which notes are worth recording."""
    def __init__(self, page, ins, r, amount):
        super().__init__(page); self.page, self.r = page, r; self.setWindowTitle("Even out"); self.resize(680, 560); V = QVBoxLayout(self); V.setSpacing(9); L = len({q["layer"] for q in r["rows"]}); rows = r["rows"]
        a, b = r["volume"], r["tone"]; self.sum = label(f"Volume differences between notes: {a[0]:.1f} dB now, {a[1]:.1f} dB after.  Tone: {b[0]:.1f} dB now, {b[1]:.1f} dB after." if rows and not r["few"] else "At least 5 different notes are needed in every velocity layer before they can be compared.", None, True); V.addWidget(self.sum)
        from ..even import FAR
        g = r["gaps"]; w = []
        if g: w.append("Wide key gaps. For a natural piano, also record around " + ", ".join(note_name(k) for k in g[:8]) + (f" and {len(g) - 8} more" if len(g) > 8 else "") + ". Math cannot replace missing notes.")
        if any(q["limited"] for q in rows): w.append("Notes marked * needed more than the 9 dB limit. Record them again if you can.")
        self.warn = label("\n".join(w), None, True); self.warn.setStyleSheet(f"color:{WARN}"); self.warn.setVisible(bool(w)); V.addWidget(self.warn)
        self.t = table(["Note", "Sound"] + ["Layer"] * (L > 1) + ["Volume", "After", "Tone", "After", "Stretch"], 1); self.t.setAccessibleName("Notes compared with their neighbours"); self.t.setRowCount(len(rows)); V.addWidget(self.t, 1)
        for n, q in enumerate(sorted(rows, key=lambda q: (q["root"], q["layer"]))):
            far = max(q["up"], q["down"]); c = [(note_name(q["root"]), TEXT), (q["name"], TEXT)] + [(str(q["layer"] + 1), MUTED)] * (L > 1) + [(f"{round(q['volume'], 1) + 0.0:+.1f} dB", WARN if abs(q["volume"]) > 2 else TEXT), (f"{round(q['volume_after'], 1) + 0.0:+.1f} dB" + "*" * q["limited"], WARN if abs(q["volume_after"]) > 2 else MINT), (f"{q['tone']:.1f} dB", WARN if q["tone"] > 4 else TEXT), (f"{q['tone_after']:.1f} dB", WARN if q["tone_after"] > 4 else MINT), (f"{far} keys", WARN if far > FAR else TEXT)]
            for k, (t, col) in enumerate(c): self.t.setItem(n, k, cell(t, col))
        V.addWidget(label("Volume and tone show how far a note is from the smooth trend across the keyboard, so bass still sounds like bass. Your recordings are not changed.", "muted", True))
        self.s = QComboBox(); self.s.addItem("Full correction", 1.0); self.s.addItem("Light correction", .5); self.s.setCurrentIndex(0 if amount == 1 else 1); self.s.setAccessibleName("Amount"); self.s.activated.connect(self._again); can = bool(rows) and not r["few"]
        self.b_ok = button("Apply", self._apply, True); self.b_ok.setEnabled(can); self.b_off = button("Remove correction", self._off); self.b_off.setEnabled(any(P.recipe.even_db or P.recipe.even_tone for P in (page.m.p.assets[q["asset"]] for q in rows))); self.s.setEnabled(can); V.addLayout(row(self.s, self.b_ok, self.b_off, QWidget(), button("Close", self.reject)))
    def _again(self): self.accept(); self.page.even(self.s.currentData())
    def _apply(self): v = self.r["volume"]; self.page.set_even(self.r["recipes"]); self.page.m.say(f"Evened {len(self.r['rows'])} sounds. Volume differences went from {v[0]:.1f} to {v[1]:.1f} dB. Undo brings the old sound back."); self.accept()
    def _off(self): self.page.set_even({q["asset"]: replace(self.page.m.p.assets[q["asset"]].recipe, even_db=0.0, even_tone=[]) for q in self.r["rows"]}); self.page.m.say("Correction removed"); self.accept()


class Library(QWidget):
    COLS = ["", "Name", "Type", "Root", "Length", "Format", "Loop"]

    def __init__(self, m):
        super().__init__(); self.m = m; V = QVBoxLayout(self); V.setContentsMargins(0, 0, 0, 0); V.setSpacing(8)
        self.b_imp = button("Import WAV or SFZ…", self.import_files, True, "Ctrl+I, or drop files on the window"); self.b_loop = button("Find loops", self.batch_loops, tip="Smart Loop for the selected sounds. Only loops that pass every check are applied.")
        self.b_prep = button("Set to 32 kHz mono", self.prep, tip="Recommended SR-JV80 authoring format. Originals are not changed."); self.b_exp = button("Export WAV…", self.export); self.b_rep = button("Report for Claude…", self.report, tip="Save sounds, ratings and your changes in a file for Claude, to improve this software. Nothing is sent."); self.b_rem = button("Remove", self.remove, tip="Removes from the list; the original stays in the project folder")
        V.addLayout(row(self.b_imp, self.b_loop, self.b_prep, self.b_exp, self.b_rep, self.b_rem))
        self.q = QLineEdit(); self.q.setPlaceholderText("Search name, category or note"); self.q.setClearButtonEnabled(True); self.q.textChanged.connect(self.refill)
        self.f = QComboBox(); self.f.addItem("All sounds", ""); self.f.addItem("Favorites", "fav"); self.f.addItem("Needs review", "review"); self.f.addItem("Not rated", "unrated"); self.f.addItem("Rated with a problem", "bad"); [self.f.addItem(v, k) for k, v in KINDS.items()]; self.f.currentIndexChanged.connect(self.refill); h = row(self.q, self.f, stretch=False); h.setStretch(0, 1); V.addLayout(h)
        self.t = table(self.COLS, 1); self.t.setSelectionMode(QAbstractItemView.ExtendedSelection); self.t.setAccessibleName("Sounds"); self.t.itemSelectionChanged.connect(self._sel); self.t.cellDoubleClicked.connect(lambda *_: m.nav.setCurrentRow(1)); self.t.cellClicked.connect(self._star)
        self.empty = QWidget(); e = QVBoxLayout(self.empty); e.addStretch(1); l = label("No sounds yet", "h"); l.setAlignment(Qt.AlignCenter); e.addWidget(l); l = label("Import your own recordings, or drop WAV and SFZ files here.", "muted"); l.setAlignment(Qt.AlignCenter); e.addWidget(l)
        r = QHBoxLayout(); r.addStretch(1); r.addWidget(button("Add demo sounds", self.demo, tip="Seven original synthetic sounds to try things out")); r.addStretch(1); e.addLayout(r); e.addStretch(1)
        self.st = QStackedWidget(); self.st.addWidget(self.t); self.st.addWidget(self.empty); V.addWidget(self.st, 1)
        self.name = QLineEdit(); self.name.editingFinished.connect(lambda: self._meta("name", self.name)); self.cat = QLineEdit(); self.cat.setPlaceholderText("For example LinnDrum, Strings, My synth"); self.cat.editingFinished.connect(lambda: self._meta("category", self.cat))
        self.rights = QLineEdit(); self.rights.setPlaceholderText("For example: recorded by me, 2026"); self.rights.editingFinished.connect(lambda: self._meta("rights", self.rights)); self.rate = QComboBox(); [self.rate.addItem(v, k) for k, v in feedback.RATINGS.items()]; self.rate.activated.connect(self._rate); self.rate.setToolTip("Rates every selected sound"); self.note = QLineEdit(); self.note.setPlaceholderText("For example: click at 2 seconds"); self.note.editingFinished.connect(lambda: self._meta("note", self.note))
        self.info = label("", "muted", True); g = QGridLayout(); g.setHorizontalSpacing(8)
        for i, (t, w) in enumerate((("Name", self.name), ("Category", self.cat), ("Source and rights", self.rights), ("How does it sound?", self.rate), ("Rating note", self.note))): l = label(t, "muted"); l.setBuddy(w); g.addWidget(l, 0, i); g.addWidget(w, 1, i); w.setAccessibleName(t)
        self.detail = card(g, self.info); V.addWidget(self.detail)

    def enable(self, b):
        n = len(self.ids()); self.b_imp.setEnabled(b); self.b_rep.setEnabled(b and bool(self.m.p.assets)); self.rate.setEnabled(b)
        for w in (self.b_loop, self.b_prep, self.b_exp, self.b_rem): w.setEnabled(b and n > 0)
    def ids(self): return [self.t.item(i.row(), 1).data(Qt.UserRole) for i in self.t.selectionModel().selectedRows()] if self.m.p.assets else []

    def refill(self, *_):
        keep = set(self.ids()) or ({self.m.cur.id} if self.m.cur else set()); q, f = self.q.text().lower(), self.f.currentData(); A = []
        for a in list(self.m.p.assets.values()):
            r = a.recipe; root = note_name(r.root) if r.pitched else ""
            if f == "fav" and not a.favorite or f == "review" and a.loop_state != "review" or f == "unrated" and a.rating or f == "bad" and a.rating in ("", "good") or f in KINDS and a.sound_kind != f: continue
            if q and q not in f"{a.name} {a.category} {root} {KINDS[a.sound_kind]}".lower(): continue
            A.append((a, root))
        with QSignalBlocker(self.t):
            pos = self.t.verticalScrollBar().value(); self.t.clearSelection(); self.t.setRowCount(len(A)); sm = self.t.selectionModel()
            for i, (a, root) in enumerate(A):
                r = a.recipe; s = STATE[a.loop_state] if a.loop_state != "none" or not r.looped else ("Loop", TEXT)
                fmt = f"{a.rate / 1000:g} kHz, {a.bits}-bit {'mono' if a.channels == 1 else 'stereo' if a.channels == 2 else f'{a.channels} ch'}"
                if r.rate or r.channels != "keep": fmt += f"  →  {out_rate(r, a.rate) / 1000:g} kHz{' mono' if a.channels > 1 and r.channels != 'keep' else ''}"
                for c, it in enumerate((cell("★" if a.favorite else "☆", WARN if a.favorite else MUTED), cell(a.name, data=a.id), cell(KINDS[a.sound_kind], MUTED), cell(root or "Unpitched", None if root else MUTED), cell(f"{a.seconds:.2f} s", MUTED), cell(fmt, MUTED), cell(*s))): self.t.setItem(i, c, it)
                if a.id in keep: sm.select(self.t.model().index(i, 0), sm.SelectionFlag.Select | sm.SelectionFlag.Rows)
            self.t.verticalScrollBar().setValue(pos)
        self.st.setCurrentIndex(0 if self.m.p.assets else 1); self.show_detail(); self.t.viewport().update(); self.enable(self.m.busy is None); self.m.map.enable(self.m.busy is None)

    def _sel(self):
        ids = self.ids(); self.enable(self.m.busy is None)
        if ids and (not self.m.cur or self.m.cur.id not in ids or len(ids) == 1 and self.m.cur.id != ids[0]): self.m.select(ids[-1])
    def _star(self, r, c):
        if c: return
        a = self.m.p.assets[self.t.item(r, 1).data(Qt.UserRole)]; self.m.checkpoint(); a.favorite = not a.favorite; self.m.changed(False)
    def _meta(self, k, w):
        a = self.m.cur
        if not a or getattr(a, k) == w.text().strip() or (k == "name" and not w.text().strip()): return
        self.m.checkpoint(); setattr(a, k, w.text().strip()); self.m.changed(False)

    def _rate(self, _):
        v = self.rate.currentData(); ids = self.ids() or ([self.m.cur.id] if self.m.cur else []); ids = [i for i in ids if self.m.p.assets[i].rating != v]
        if not ids: return
        self.m.checkpoint()
        for i in ids: self.m.p.assets[i].rating = v
        self.m.changed(False); n = sum(bool(a.rating) for a in self.m.p.assets.values()); self.m.say(f"{n} of {len(self.m.p.assets)} sounds rated")

    def show_detail(self):
        a = self.m.cur; self.detail.setVisible(bool(a))
        if not a: return
        for w, v in ((self.name, a.name), (self.cat, a.category), (self.rights, a.rights), (self.note, a.note)):
            if not w.hasFocus() or w.property("aid") != a.id: w.setText(v); w.setProperty("aid", a.id)
        self.rate.setCurrentIndex(max(0, self.rate.findData(a.rating)))
        L, k = a.analysis["levels"], a.analysis["kind"]; bits = [f"{KINDS[k['kind']]} ({k['reason'].lower()})", f"peak {L['peak_db']:.1f} dB, average {L['rms_db']:.1f} dB", f"{a.frames:,} frames, {a.data_bytes / 1024:,.0f} KB"]
        if L["clipped"]: bits.append(f"{L['clipped']} samples at full scale")
        if L.get("stereo_correlation", 1) < 0: bits.append("left and right partly cancel in mono")
        self.info.setText("   ·   ".join(bits + a.warnings))

    # ---- actions
    def import_files(self):
        f, _ = QFileDialog.getOpenFileNames(self, "Import sounds", self.m.st.value("import_dir", str(Path.home())), "Sounds (*.wav *.sfz *.WAV *.SFZ)")
        if f: self.m.st.setValue("import_dir", str(Path(f[0]).parent)); self.import_paths(f)
    def import_paths(self, paths):
        files = []
        for p in map(Path, paths): files += sorted(q for q in p.rglob("*") if q.suffix.lower() == ".wav") if p.is_dir() else [p]
        files = [f for f in files if f.suffix.lower() in (".wav", ".sfz")]
        if not files: self.m.say("Only WAV and SFZ files can be imported", WARN); return
        P = self.m.p; self.m.checkpoint(); before = set(P.assets)
        def work(j):
            have = {a.sha256 for a in P.assets.values()}; bad, dup = [], 0; ins = None; from ..project import sha256
            for i, f in enumerate(files):
                if not j.progress(i, len(files)): break
                try:
                    if f.suffix.lower() == ".sfz": ins, w = P.import_sfz(f); bad += w; continue
                    h = sha256(f)
                    if h in have: dup += 1; continue
                    P.import_wav(f); have.add(h)
                except (OSError, ValueError) as e: bad.append(f"{f.name}: {e}")
            return bad, dup, ins
        def done(r):
            bad, dup, ins = r; new = [k for k in P.assets if k not in before]
            if not new: self.m.undo_.pop()
            if ins: self.m.ins = ins
            self.m.changed(False)
            if new: self.t.clearSelection(); self.m.select(new[0]); self.refill()
            self.m.say(f"Imported {len(new)} sound{'s' * (len(new) != 1)}" + (f", skipped {dup} already in the project" if dup else ""), MINT if new else WARN)
            if bad: self.m.error("Some items need your attention", "\n".join(bad[:12]) + (f"\n…and {len(bad) - 12} more" if len(bad) > 12 else ""))
        self.m.run(work, done, "Importing", exclusive=True)

    def demo(self):
        d = Path(tempfile.mkdtemp(prefix="holley-demo-"))
        for n, (x, _) in tones.demo().items(): write_wav(d / f"{n}.wav", x, 44100, 24)
        self.import_paths([str(d)])

    def batch_loops(self):
        P = self.m.p; ids = [i for i in self.ids() if P.assets[i].loop_state != "locked"]; skipped = len(self.ids()) - len(ids)
        if not ids: self.m.say("The selected loops are locked", WARN); return
        rec = {i: replace(P.assets[i].recipe) for i in ids}
        def work(j):
            out = {}
            for n, i in enumerate(ids):
                if not j.progress(n, len(ids)): break
                out[i] = (P.assets[i].sound_kind, P.find_loops(P.assets[i], rec[i]))
            return out
        def done(out):
            self.m.checkpoint(); c = dict(passed=0, review=0, none=0)
            for i, (kind, L) in out.items():
                a = P.assets.get(i)
                if not a or a.recipe != rec[i]: continue
                if L and L[0].passed: apply_loop(a.recipe, L[0], out_rate(a.recipe, a.rate)); a.loop_state = "passed"
                elif kind in ("drum", "bell", "struck"): a.recipe.loop_style = "oneshot"; a.loop_state = "none"
                else: a.loop_state = "review"
                c[a.loop_state] += 1
            self.m.changed(); self.m.wave.reload(True)
            self.m.say(f"{c['passed']} loops passed, {c['review']} need review, {c['none']} kept as one-shot" + (f", {skipped} locked" if skipped else ""), WARN if c["review"] else MINT)
        self.m.run(work, done, "Finding loops", exclusive=True)

    def prep(self):
        P = self.m.p; self.m.checkpoint(); skip = []
        for i in self.ids():
            a = P.assets[i]; ch = "average"
            if a.channels > 1 and a.analysis["levels"].get("stereo_correlation", 1) < 0: ch = a.recipe.channels; skip.append(a.name)
            new = replace(a.recipe, rate=32000, channels=ch); carry_loop(a.recipe, new, a.frames, a.rate)
            if new.loop_style not in ONESHOT and not new.looped: new.loop_style = "oneshot"
            if a.loop_state == "passed" and new != a.recipe: a.loop_state = "review"      # frame positions moved
            a.recipe = new
        self.m.changed(); self.m.wave.reload(True)
        if skip: self.m.say(f"Kept stereo because averaging would cancel: {', '.join(skip[:3])}. Choose left or right in the analyzer.", WARN)
        else: self.m.say("Set to 32 kHz mono. Run Find loops again to recheck loops.")

    def export(self):
        d = ExportDialog(self.m)
        if d.exec() != QDialog.Accepted: return
        f = QFileDialog.getExistingDirectory(self, "Export WAV files to", self.m.st.value("export_dir", str(Path.home())))
        if not f: return
        self.m.st.setValue("export_dir", f); ids = self.ids(); P = self.m.p; bits, fmt, cut = d.choice()
        def done(r):
            c = [x["name"] for x in r if x["clipped_samples"]]
            if c: self.m.error("Exported, but some files clip", "Lower the gain for: " + ", ".join(c[:10]))
            else: self.m.say(f"Exported {len(r)} of {len(ids)} WAV files")
        self.m.run(lambda j: P.export_wavs(ids, f, bits, fmt, cut, j.progress), done, "Exporting", exclusive=True)

    def report(self): self.dlg = ReportDialog(self); self.dlg.open()

    def remove(self):
        ids = set(self.ids()); P = self.m.p; used = {i.name for i in P.instruments.values() for z in i.zones if z.asset in ids}
        if used and QMessageBox.question(self, APP_NAME, f"Also remove these sounds from {', '.join(sorted(used))}?") != QMessageBox.Yes: return
        self.m.checkpoint()
        for i in ids: P.assets.pop(i)
        for i in P.instruments.values(): i.zones = [z for z in i.zones if z.asset not in ids]
        self.m.cur = None; self.t.clearSelection(); self.m.changed(False); self.m.select(next(iter(P.assets), None)); self.refill(); self.m.say(f"Removed {len(ids)}. Undo brings them back.")


class ReportDialog(QDialog):
    """Which sounds go into the report for Claude, and what it holds."""
    def __init__(self, lib):
        super().__init__(lib); self.lib, self.m = lib, lib.m; self.setWindowTitle("Report for Claude"); self.setMinimumWidth(560); V = QVBoxLayout(self); V.setSpacing(10); self.sel = lib.ids(); n = len(self.m.p.assets)
        V.addWidget(label("Saves what the app decided, what you changed and your ratings, so Claude can improve a later version. Attach the file in your chat with Claude.", None, True))
        self.which = QComboBox(); self.which.addItem("The first sounds in the project", "first")
        if len(self.sel) > 1: self.which.addItem(f"The {len(self.sel)} selected sounds", "sel"); self.which.setCurrentIndex(1)
        self.which.setAccessibleName("Sounds"); self.n = QSpinBox(); self.n.setRange(1, max(1, min(n, 500))); self.n.setValue(min(40, max(1, n))); self.n.setAccessibleName("How many"); V.addLayout(row(label("Sounds"), self.which, self.n))
        self.audio = QCheckBox("Include the recordings (needed to test a fix on your sounds)"); self.audio.setChecked(True); V.addWidget(self.audio); self.say = QLineEdit(); self.say.setPlaceholderText("Anything else? For example: pads loop too early"); self.say.setAccessibleName("Comment"); V.addWidget(self.say)
        self.info = label("", None, True); V.addWidget(self.info); V.addWidget(label("The app sends nothing. It only saves the file. The names of your sounds are in it, but no folder names.", "muted", True))
        ok = button("Save report…", self._save, True); ok.setDefault(True); V.addLayout(row(ok, button("Cancel", self.reject)))
        self.which.currentIndexChanged.connect(self._show); self.n.valueChanged.connect(self._show); self.audio.toggled.connect(self._show); self._show()
    def ids(self): return self.sel if self.which.currentData() == "sel" else list(self.m.p.assets)[:self.n.value()]
    def _show(self, *_):
        P = self.m.p; self.n.setEnabled(self.which.currentData() == "first"); ids = [i for i in self.ids() if P.path(P.assets[i]).exists()]; k = sum(bool(P.assets[i].rating) for i in ids); parts = len(feedback.split(P, ids, self.audio.isChecked())); mb = sum(P.path(P.assets[i]).stat().st_size for i in ids) / 1e6 if self.audio.isChecked() else 0
        self.info.setText(f"{len(ids)} sounds, {k} rated" + (f", up to {mb:.0f} MB" if mb >= 1 else "") + (f" in {parts} files. Attach all of them." if parts > 1 else ".") + (" Rate more of them in the library first if you can: ratings help the most." if k < len(ids) / 2 else "")); self.info.setStyleSheet(f"color:{WARN if k < len(ids) / 2 else MINT}")
    def _save(self):
        m, P, ids = self.m, self.m.p, self.ids(); f = QFileDialog.getExistingDirectory(self, "Save the report in", m.st.value("export_dir", str(Path.home())))
        if not f: return
        m.st.setValue("export_dir", f); text, audio = self.say.text(), self.audio.isChecked(); self.accept(); m.save()
        m.run(lambda j: feedback.write(P, ids, f, text, audio, j.progress), lambda L: m.say(f"Saved {L[0].name}" + (f" and {len(L) - 1} more" if len(L) > 1 else "") + ". Attach it in your chat with Claude."), "Making the report", fail=lambda e: m.say("Report cancelled", WARN) if isinstance(e, InterruptedError) else m.error("The report could not be saved", e), exclusive=True)


class ExportDialog(QDialog):
    def __init__(self, m, sfz=False):
        super().__init__(m); self.setWindowTitle("Export settings"); V = QVBoxLayout(self); V.setSpacing(10); self.b = QComboBox()
        for t, v in (("24-bit (recommended)", (24, "pcm")), ("16-bit", (16, "pcm")), ("32-bit float", (32, "float")), ("Same as each original", (0, "pcm")))[:2 if sfz else 4]: self.b.addItem(t, v)
        self.c = QCheckBox("Cut audio after the loop end"); V.addLayout(row(label("Bit depth"), self.b)); V.addWidget(self.c)
        V.addWidget(label("Loops are stored in the WAV. Ping-pong and reverse styles are written out as normal forward loops, so they play the same everywhere.", "muted", True)); ok = button("Continue", self.accept, True); ok.setDefault(True); V.addLayout(row(ok, button("Cancel", self.reject)))
        self.setMinimumWidth(420)
    def choice(self): return (*self.b.currentData(), self.c.isChecked())


def apply_loop(r: Recipe, l, rate):
    r.loop_start, r.loop_end, r.loop_style = l.start, l.end, l.style if l.style != "forward" else "forward"; r.crossfade_ms = round(l.crossfade / rate * 1000, 3)


# ==================================================================== analyzer
class WavePage(QWidget):
    def __init__(self, m):
        super().__init__(); self.m = m; self.view = "processed"; self.cands = []; self._load = 0; self.quiet = False
        H = QHBoxLayout(self); H.setContentsMargins(0, 0, 0, 0); H.setSpacing(12); L = QVBoxLayout(); L.setSpacing(8); H.addLayout(L, 1)
        self.name = label("No sound selected", "name"); self.g = QButtonGroup(self); vb = []
        for i, t in enumerate(("Trim original", "Edited sound")): b = QPushButton(t); b.setCheckable(True); self.g.addButton(b, i); vb.append(b)
        self.g.button(1).setChecked(True); self.g.idClicked.connect(self._view); self.b_loopview = button("Zoom to loop", self._zoomloop)
        h = row(self.name, QWidget(), *vb, button("Zoom out", lambda: self.w.x is not None and self.w.zoom(1e9)), self.b_loopview, stretch=False); h.setStretch(1, 1); L.addLayout(h)
        self.w = WaveView(); self.w.markers.connect(self._marked); self.w.dragging.connect(self._drag); L.addWidget(self.w, 3); self.seam, self.spec = SeamView(), SpectrumView(); s = QHBoxLayout(); s.setSpacing(8); s.addWidget(self.seam); s.addWidget(self.spec); L.addLayout(s, 2)
        self.lv = label("", "muted", True); L.addWidget(self.lv)
        side = QWidget(); S = QVBoxLayout(side); S.setContentsMargins(0, 0, 8, 0); S.setSpacing(10); sc = QScrollArea(); sc.setWidget(side); sc.setWidgetResizable(True); sc.setFixedWidth(376); sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); H.addWidget(sc)
        # loop
        self.kind = QComboBox(); self.kind.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon); self.kind.setMinimumContentsLength(12); self.kind.addItem("Detected", ""); [self.kind.addItem(v, k) for k, v in KINDS.items()]; self.kind.currentIndexChanged.connect(self._kind)
        self.b_find = button("Find loops", self.find, True); self.ct = table(["Score", "Length", "Result"], 2); self.ct.setSelectionMode(QAbstractItemView.SingleSelection); self.ct.verticalHeader().setDefaultSectionSize(32); self.ct.setFixedHeight(134); self.ct.cellClicked.connect(self._use); self.ct.cellActivated.connect(self._use); self.ct.setAccessibleName("Loop suggestions"); self.ct.hide()
        self.style_ = QComboBox(); [self.style_.addItem(v[0], k) or self.style_.setItemData(self.style_.count() - 1, v[1], Qt.ToolTipRole) for k, v in STYLES.items()]; self.style_.activated.connect(self._style); self.l_style = label("", "muted", True)
        self.ls, self.le = QSpinBox(), QSpinBox(); self.l_ls, self.l_le = label("", "muted"), label("", "muted")
        for q in (self.ls, self.le): q.setRange(0, 2 ** 31 - 1); q.setKeyboardTracking(False); q.setGroupSeparatorShown(True); q.valueChanged.connect(self._points)
        self.xf = QDoubleSpinBox(maximum=500, decimals=1, singleStep=5, suffix=" ms", keyboardTracking=False); self.xf.valueChanged.connect(lambda v: self._set(crossfade_ms=v)); self.xc = QComboBox(); self.xc.addItem("Equal gain", "equal_gain"); self.xc.addItem("Equal power", "equal_power"); self.xc.activated.connect(lambda _: self._set(crossfade_curve=self.xc.currentData()))
        self.lock = QCheckBox("Lock this loop"); self.lock.setToolTip("Batch loop finding will leave it alone"); self.lock.clicked.connect(self._lock); self.verdict = label("", None, True); self.lbox = QWidget(); g = QGridLayout(self.lbox); g.setContentsMargins(0, 0, 0, 0); g.setVerticalSpacing(7)
        for i, (t, a, b) in enumerate((("Start frame", self.ls, self.l_ls), ("End frame", self.le, self.l_le), ("Crossfade", self.xf, self.xc))): g.addWidget(label(t, "muted"), i, 0); g.addWidget(a, i, 1); g.addWidget(b, i, 2); a.setAccessibleName(t)
        h = row(self.kind, self.b_find, stretch=False); h.setStretch(0, 1); S.addWidget(card(label("Smart Loop", "h"), label("Sound type", "muted"), h, self.ct, self.style_, self.l_style, self.lbox, self.verdict, self.lock))
        # pitch
        self.det = label("", None, True); self.root = NoteSpin(); self.root.setKeyboardTracking(False); self.root.valueChanged.connect(lambda v: self._set(root=v)); self.cents = QDoubleSpinBox(minimum=-100, maximum=100, decimals=1, suffix=" cents", keyboardTracking=False); self.cents.valueChanged.connect(lambda v: self._set(cents=v))
        self.pit = QCheckBox("This sound has a pitch"); self.pit.clicked.connect(lambda v: self._set(pitched=v)); self.b_det = button("Use detected", self._usedet); S.addWidget(card(label("Root and tuning", "h"), self.det, self.pit, row(self.root, self.cents, stretch=False), label("Cents show how far the recording sits above its root. Playback corrects for it.", "muted", True), self.b_det))
        # edits
        self.rate = QComboBox(); self.rate.addItem("Keep original", 0); [self.rate.addItem(f"{r / 1000:g} kHz" + (" (SR-JV80)" if r == 32000 else ""), r) for r in RATES]; self.rate.activated.connect(lambda _: self._set(rate=self.rate.currentData()))
        self.ch = QComboBox(); [self.ch.addItem(t, k) for k, t in (("keep", "Keep"), ("average", "Mono: average"), ("left", "Mono: left"), ("right", "Mono: right"))]; self.ch.activated.connect(lambda _: self._set(channels=self.ch.currentData()))
        D = lambda lo, hi, suf, key, st=1.0: self._spin(lo, hi, suf, key, st); self.gain = D(-60, 24, " dB", "gain_db", .5); self.fi = D(0, 5000, " ms", "fade_in_ms", 5); self.fo = D(0, 5000, " ms", "fade_out_ms", 5)
        self.dc = QCheckBox("Remove DC offset"); self.dc.clicked.connect(lambda v: self._set(remove_dc=v)); self.inv = QCheckBox("Invert polarity"); self.inv.clicked.connect(lambda v: self._set(invert=v)); g = QGridLayout(); g.setVerticalSpacing(7); g.setColumnStretch(1, 1)
        for i, (t, w) in enumerate((("Sample rate", self.rate), ("Channels", self.ch), ("Gain", self.gain), ("Fade in", self.fi), ("Fade out", self.fo))): g.addWidget(label(t, "muted"), i, 0); g.addWidget(w, i, 1); w.setAccessibleName(t)
        S.addWidget(card(label("Edits", "h"), g, self.dc, self.inv, button("Reset all edits", self._reset))); S.addStretch(1); self.side = side

    def _spin(self, lo, hi, suf, key, st):
        s = QDoubleSpinBox(minimum=lo, maximum=hi, decimals=1, singleStep=st, suffix=suf, keyboardTracking=False); s.valueChanged.connect(lambda v: self._set(**{key: v})); return s
    def _set(self, **k):
        if not self.quiet and self.m.cur: self.m.edit(self.m.cur, **k)
    def _reset(self):
        a = self.m.cur; p = a.analysis["pitch"]; r = Recipe(root=p["midi"] or 60, cents=round(p["cents"] or 0, 1), pitched=p["pitched"]); self.m.edit(a, "none", **r.to_dict())
    def _view(self, i): self.view = "processed" if i else "original"; self.reload()

    def reload(self, keep=False):
        a = self.m.cur; self.side.setEnabled(bool(a)); self._load += 1; k = self._load
        if not keep: self.cands = []; self.ct.hide()
        if not a: self.name.setText("No sound selected"); self.w.set_audio(None, 1); self.seam.set(None, 0, 0, 0); self.spec.set([]); self.lv.setText(""); self.det.setText(""); self.verdict.setText(""); return
        self.name.setText(a.name); r = replace(a.recipe); p = a.analysis["pitch"]; self.quiet = True; rate = out_rate(r, a.rate)
        self.kind.setItemText(0, f"Detected: {KINDS[a.analysis['kind']['kind']]}"); self.kind.setCurrentIndex(max(0, self.kind.findData(a.kind))); self.style_.setCurrentIndex(self.style_.findData(r.loop_style)); self.l_style.setText(STYLES[r.loop_style][1]); lk = a.loop_state == "locked"
        n = rendered_frames(r, a.frames, a.rate); self.ls.setMaximum(n); self.le.setMaximum(n); self.ls.setValue(r.loop_start); self.le.setValue(r.loop_end); self.xf.setValue(r.crossfade_ms); self.xc.setCurrentIndex(self.xc.findData(r.crossfade_curve)); self._times(r.loop_start, r.loop_end, rate)
        self.lbox.setVisible(r.loop_style not in ONESHOT); self.lock.setVisible(r.looped); self.lock.setChecked(lk); [w.setEnabled(not lk) for w in (self.lbox, self.style_, self.b_find, self.ct)]
        self.root.setValue(r.root); self.cents.setValue(r.cents); self.pit.setChecked(r.pitched); self.root.setEnabled(r.pitched); self.cents.setEnabled(r.pitched); self.b_det.setEnabled(p["midi"] is not None)
        if p["f0"]: self.det.setText(f"Detected {note_name(p['midi'])} {p['cents']:+.1f} cents, {p['f0']:.2f} Hz, {p['confidence'] * 100:.0f}% sure" + (". Root taken from the file name and confirmed by the sound." if p.get("source") == "name" else ". Bells have uneven overtones, so check the root by ear." if p.get("source") == "overtone" else ". It could be an octave lower, so check by ear." if p["octave_warning"] else "" if p["pitched"] else ". Treated as unpitched."))
        else: self.det.setText("No steady pitch detected")
        i = self.rate.findData(r.rate)
        if i < 0: self.rate.addItem(f"{r.rate / 1000:g} kHz", r.rate); i = self.rate.count() - 1
        self.rate.setCurrentIndex(i); self.ch.setCurrentIndex(self.ch.findData(r.channels)); self.ch.setEnabled(a.channels > 1); self.gain.setValue(r.gain_db); self.fi.setValue(r.fade_in_ms); self.fo.setValue(r.fade_out_ms); self.dc.setChecked(r.remove_dc); self.inv.setChecked(r.invert); self.b_loopview.setEnabled(r.looped and self.view == "processed"); self.quiet = False
        P, view = self.m.p, self.view
        def work(_):
            from ..analysis import levels
            o = P.original(a); y = P.processed(a, r); return o, y, spectrum(o, a.rate), spectrum(y, rate), levels(y, rate), P.check_loop(a, r)
        def done(v):
            if k != self._load: return
            o, y, so, sy, lv, chk = v; self.w.locked = lk and view == "processed"
            if view == "original": self.w.set_audio(o, a.rate, keep); self.w.set_markers(r.trim_start, r.trim_end or len(o), "trim")
            else: self.w.set_audio(y, rate, keep); self.w.set_markers(r.loop_start, r.loop_end, "loop" if r.looped else None)
            if r.looped: b, lp = publish_audio(y, r); self.seam.set(b, *lp, rate / p["f0"] if p["f0"] and p["pitched"] else 0)
            else: self.seam.set(None, 0, 0, 0)
            self.spec.set([("Edited", MINT, *sy), ("Original", "#7FB4CC", *so)])
            t = f"Edited: peak {lv['peak_db']:.1f} dB, true peak {lv['true_peak_db']:.1f} dB, average {lv['rms_db']:.1f} dB, DC {abs(lv['dc']) * 100:.2f}%, {len(y):,} frames ({len(y) / rate:.3f} s) at {rate / 1000:g} kHz, {'mono' if y.shape[1] == 1 else f'{y.shape[1]} channels'}"
            over = lv["true_peak_db"] > -1; self.lv.setText(t + ("   Peak is above the −1 dB target; lower the gain." if over else "")); self.lv.setStyleSheet(f"color:{WARN if over else MUTED}"); self._verdict(chk)
        self.m.run(work, done, fail=lambda e: (self.w.set_audio(None, 1), self.lv.setText(f"This sound could not be read: {e}"), self.lv.setStyleSheet(f"color:{ERR}")))

    def _verdict(self, c):
        if not c: self.verdict.setText(""); return
        m = c.metrics; d = [f"seam step {m['jump'] * 100:.1f}%", f"level change {m['rms_db']:.2f} dB", f"tone change {m['spectral_db']:.1f} dB"]
        if m["corr"] is not None: d.append(f"waveform match {m['corr'] * 100:.1f}%")
        if m["cents"] is not None: d.append(f"pitch shift {m['cents']:+.1f} cents")
        self.verdict.setText((f"Passes every check ({c.score:.0f}/100)" if c.passed else f"Check this loop ({c.score:.0f}/100): " + ", ".join(c.failures)) + "\n" + (s := ", ".join(d))[0].upper() + s[1:]); self.verdict.setStyleSheet(f"color:{MINT if c.passed else WARN}")
    def _times(self, s, e, rate): self.l_ls.setText(f"{s / rate * 1000:,.1f} ms"); self.l_le.setText(f"{e / rate * 1000:,.1f} ms")
    def _drag(self, s, e):
        if self.view == "processed":
            self.quiet = True; self.ls.setValue(s); self.le.setValue(e); self.quiet = False; self._times(s, e, self.w.rate)
    def _marked(self, s, e):
        a = self.m.cur
        if self.view == "original": self.m.edit(a, trim_start=s, trim_end=0 if e >= a.frames else e)
        else: self.m.edit(a, "manual", loop_start=s, loop_end=e)
    def _points(self, *_):
        if self.quiet or not self.m.cur: return
        s, e = self.ls.value(), self.le.value()
        if e - s < 4: self.m.say("The loop end must be at least 4 frames after the start", WARN); self.reload(True); return
        self.m.edit(self.m.cur, "manual", loop_start=s, loop_end=e)
    def _style(self, _):
        a = self.m.cur; k = self.style_.currentData(); r = a.recipe; s, e = r.loop_start, r.loop_end
        if k not in ONESHOT and e - s < 4: n = rendered_frames(r, a.frames, a.rate); s, e = n // 2, n
        if k not in ONESHOT and e - s < 4: self.m.say("This sound is too short to loop", WARN); self.reload(True); return
        x = {}
        if k == "crossfade" and not r.crossfade_ms: x["crossfade_ms"] = 25.0
        if k == "piano": x["crossfade_ms"] = max(180.0, r.crossfade_ms)
        elif k == "pad": x["crossfade_ms"] = max(300.0, r.crossfade_ms)
        elif r.loop_style in ("piano", "pad"): x["crossfade_ms"] = 25.0 if k == "crossfade" else 0.0
        if k == "single_cycle" and a.analysis["pitch"]["f0"] and r.pitched: e = min(rendered_frames(r, a.frames, a.rate), s + max(4, round(out_rate(r, a.rate) / a.analysis["pitch"]["f0"])))
        self.m.edit(a, "none" if k in ONESHOT else "manual", loop_style=k, loop_start=s, loop_end=e, **x)
    def _lock(self, v): self.m.edit(self.m.cur, "locked" if v else "manual")
    def _kind(self, _):
        a = self.m.cur
        if self.quiet or not a or a.kind == self.kind.currentData(): return
        self.m.checkpoint(); a.kind = self.kind.currentData(); self.m.changed(False); self.reload(True)
    def _usedet(self):
        a = self.m.cur; p = a.analysis["pitch"]; d = a.recipe.fx; self.m.edit(a, root=p["midi"], cents=round(p["cents"], 1), pitched=True, **({"fx": {**d, "rooted": 0.0}} if d else {}))
    def _zoomloop(self):
        if self.w.x is not None and self.w.mode == "loop": self.w.show_range(self.w.a, self.w.b)

    def find(self):
        a, P = self.m.cur, self.m.p; rec = replace(a.recipe)
        def done(L):
            if self.m.cur is not a: return
            self.cands = L; self.ct.setRowCount(len(L)); self.ct.setVisible(bool(L)); rate = out_rate(rec, a.rate)
            for i, l in enumerate(L):
                t = ("Passed" if l.passed else l.failures[0].capitalize()) + (" with crossfade" if l.crossfade else ""); self.ct.setItem(i, 0, cell(f"{l.score:.0f}")); self.ct.setItem(i, 1, cell(f"{(l.end - l.start) / rate * 1000:.0f} ms")); c = cell(t, MINT if l.passed else WARN); c.setToolTip(", ".join(l.failures) or "Every check passed"); self.ct.setItem(i, 2, c)
            if not L: self.m.say("This recording has its complete ending, so it plays whole. Choose Piano / plucked to loop it anyway." if a.sound_kind in ("bell", "struck") else "Drums stay one-shot. Choose another sound type to loop this anyway." if a.sound_kind == "drum" else "No usable loop found, so this stays a one-shot", WARN)
            elif L[0].passed: self._use(0); self.m.say("Loop found and applied. Click another suggestion to compare.")
            else: self.m.say("No loop passed every check. Click a suggestion to hear it, or keep a one-shot.", WARN)
        self.m.run(lambda j: P.find_loops(a, rec), done, "Finding loops", exclusive=True)
    def _use(self, i, *_):
        a = self.m.cur; l = self.cands[i]; r = replace(a.recipe); apply_loop(r, l, out_rate(r, a.rate)); self.ct.selectRow(i); self.m.edit(a, "passed" if l.passed else "review", loop_start=r.loop_start, loop_end=r.loop_end, loop_style=r.loop_style, crossfade_ms=r.crossfade_ms)
    def cursor(self, c):
        t = self.m.target(); show = c >= 0 and (t == "original") == (self.view == "original")
        if show and t == "final" and self.m.cur and self.m.cur.recipe.loop_style in ("pingpong", "reverse", "reverse_pingpong", "reverse_oneshot"): show = False
        self.w.set_cursor(c if show else -1)


# ==================================================================== mapping
class MapPage(QWidget):
    def __init__(self, m):
        super().__init__(); self.m = m; self.quiet = False; V = QVBoxLayout(self); V.setContentsMargins(0, 0, 0, 0); V.setSpacing(8)
        self.c = QComboBox(); self.c.setMinimumWidth(200); self.c.activated.connect(self._pick); self.name = QLineEdit(); self.name.setPlaceholderText("Instrument name"); self.name.setAccessibleName("Instrument name"); self.name.editingFinished.connect(self._rename)
        self.b_new = button("New from selected", lambda: self.new(False), True, "Uses the sounds selected in the library, split by root note"); self.b_drum = button("New drum kit", self.drums, tip="Recognises each drum by its name and puts it on its General MIDI key, for channel 10"); self.b_pno = button("New piano", self.piano, tip="Finds pitch and loops, maps the keys, and makes a patch with velocity layers"); self.b_del = button("Delete", self.delete); self.b_exp = button("Export SFZ…", self.export)
        h = row(self.c, self.name, self.b_new, self.b_pno, self.b_drum, self.b_del, self.b_exp, stretch=False); h.setStretch(1, 1); V.addLayout(h); self.v = MapView(); self.v.picked.connect(lambda i: self.t.selectRow(i)); V.addWidget(self.v, 2)
        self.msg = label("", None, True); self.b_even = button("Even out…", self.even, tip="Measures every note's volume and tone, warns about wide gaps, and corrects the notes that stick out"); self.c_st = QCheckBox("Stereo"); self.c_st.setToolTip("Keeps left and right as two card waves"); self.c_st.clicked.connect(self.stereo); h = row(self.msg, self.c_st, self.b_even, stretch=False); h.setStretch(0, 1); V.addLayout(h); self.t = table(["Sound", "Low key", "High key", "Low velocity", "High velocity", "Root", "Loop"], 0); self.t.setSelectionMode(QAbstractItemView.SingleSelection); self.t.itemSelectionChanged.connect(self._sel); self.t.setMinimumHeight(112); V.addWidget(self.t, 3)
        self.lo, self.hi = NoteSpin(), NoteSpin(); self.lv, self.hv = QSpinBox(minimum=1, maximum=127), QSpinBox(minimum=1, maximum=127); self.b_z = button("Remove zone", self.rem); w = []
        for q, k, t in ((self.lo, "lo", "Low key"), (self.hi, "hi", "High key"), (self.lv, "lovel", "Low velocity"), (self.hv, "hivel", "High velocity")): q.setKeyboardTracking(False); q.setMinimumWidth(66); q.setAccessibleName(t); q.valueChanged.connect(lambda v, k=k: self._set(k, v)); x = label(t, "muted"); w += [x, q]; q.lab = x
        self.b_add = button("Add selected sounds", self.add); self.c_br = QCheckBox("Harder hits brighter"); self.c_br.setToolTip("Uses the synth's own filter in the Rhythm Set. You hear it on the synth, not in the app."); self.c_br.clicked.connect(self._bright); self.ed = card(row(*w, self.b_z, self.b_add, self.c_br)); V.addWidget(self.ed)
        self.d_key = QComboBox(); [self.d_key.addItem(f"{note_name(k)}  {NAMES.get(k, 'Extra sound')}", k) for k in range(27, 99)]; self.d_key.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon); self.d_key.setMinimumContentsLength(15); self.d_key.setAccessibleName("Drum"); self.d_key.activated.connect(lambda _: self._drum()); self.dz = {}; w = [self.d_key]
        for k, t, lo, hi in (("level", "Level", 0, 127), ("pan", "Pan", -64, 63), ("mute", "Mute group", 0, 31), ("reverb", "Reverb", 0, 127), ("tune", "Tune", -24, 24)):
            q = QDoubleSpinBox(decimals=2) if k == "tune" else QSpinBox(); q.setRange(lo, hi); q.setKeyboardTracking(False); q.setAccessibleName(t); q.valueChanged.connect(lambda v, k=k: self._set(k, v)); self.dz[k] = q; w += [label(t, "muted"), q]
        self.dz["mute"].setSpecialValueText("Off"); self.dz["mute"].setToolTip("Drums in the same group cut each other off, like open and closed hi-hat"); self.dz["reverb"].setToolTip("Send to the synth's own reverb. It is never recorded into the sample."); self.kd = card(row(*w)); V.addWidget(self.kd)

    def enable(self, b):
        n = bool(self.m.lib.ids()); i = self.m.ins
        self.b_new.setEnabled(b and n); self.b_drum.setEnabled(b and n); self.b_pno.setEnabled(b and n); self.b_even.setEnabled(b and bool(i and i.zones and not i.drum)); self.c_st.setEnabled(b and bool(i and i.zones and not i.drum and not i.rhythm)); self.b_del.setEnabled(b and bool(i)); self.b_exp.setEnabled(b and bool(i and i.zones)); self.b_add.setEnabled(b and n and bool(i))
    def refill(self):
        P, I = self.m.p, self.m.ins; sel = max(0, self.t.currentRow()); self.quiet = True; self.c.clear(); [self.c.addItem(i.name, i.id) for i in P.instruments.values()]; self.c.setCurrentIndex(self.c.findData(I.id) if I else -1); self.name.setText(I.name if I else ""); self.name.setEnabled(bool(I)); self.c.setEnabled(bool(I)); Z = I.zones if I else []; self.t.setRowCount(len(Z)); rows = []
        for i, z in enumerate(Z):
            a = P.assets[z.asset]; r = a.recipe; root = z.lo if I.rhythm or I.drum and not r.pitched else r.root; rows.append((z.lo, z.hi, z.lovel, z.hivel, root, a.name))
            for c, v in enumerate((a.name, note_name(z.lo), NAMES.get(z.lo, "Extra sound") if I.rhythm else note_name(z.hi), z.lovel, z.hivel, f"Group {z.mute}" if I.rhythm and z.mute else "" if I.rhythm else note_name(root), STYLES[r.loop_style][0])): self.t.setItem(i, c, cell(v))
        kit = bool(I and I.rhythm); self.t.setHorizontalHeaderLabels(["Sound", "Key" if kit else "Low key", "Drum" if kit else "High key", "Low velocity", "High velocity", "Mute" if kit else "Root", "Loop"]); self.kd.setVisible(kit); self.c_br.setVisible(kit); self.c_br.setChecked(bool(kit and I.bright)); self.lo.lab.setText("Key" if kit else "Low key"); [x.setVisible(not kit) for x in (self.hi, self.hi.lab)]
        self.c_st.setChecked(bool(I and I.stereo)); self.c_st.setVisible(not kit)
        if I: w = advice(P, I); self.c_st.setText("Stereo" if I.stereo or not w[0] else "Stereo (recommended)"); self.c_st.setToolTip(w[1] + ".\nStereo keeps left and right as two card waves: twice the space, two tones for each strength, half the notes at once.")
        self.v.kit = kit; sel = min(sel, len(Z) - 1); self.v.set(rows, sel); self.quiet = False
        if sel >= 0: self.t.selectRow(sel)
        self._fields(); pr = P.map_problems(I) if I else []
        if not I: self.msg.setText("Select sounds in the Sample library, then choose New from selected or New piano."); self.msg.setStyleSheet(f"color:{MUTED}")
        else: self.msg.setText("Check the map: " + ". ".join(pr[:4]) if pr else f"{len({z.lo for z in Z})} drums on their standard keys. MIDI channel 10 always plays this kit." if I.rhythm and Z else "Every mapped key plays one sound." if Z else "This instrument has no zones yet."); self.msg.setStyleSheet(f"color:{WARN if pr else MINT}")
        if odd := P.odd_effects(I) if I else []: self.msg.setText(self.msg.text() + f" {len(odd)} sound{'s have' if len(odd) != 1 else ' has'} different effects. See Dry effects."); self.msg.setStyleSheet(f"color:{WARN}")
    def _z(self): i = self.t.currentRow(); return self.m.ins.zones[i] if self.m.ins and 0 <= i < len(self.m.ins.zones) else None
    def _fields(self):
        z = self._z(); q0 = self.quiet; self.quiet = True
        for q, k in ((self.lo, "lo"), (self.hi, "hi"), (self.lv, "lovel"), (self.hv, "hivel")):
            q.setEnabled(bool(z))
            if z: q.setValue(getattr(z, k))
        if z: self.d_key.setCurrentIndex(self.d_key.findData(z.lo)); [q.setValue(getattr(z, k)) for k, q in self.dz.items()]
        self.b_z.setEnabled(bool(z)); self.quiet = q0
    def _sel(self):
        if self.quiet: return
        self._fields(); self.v.set(self.v.z, self.t.currentRow())
    def _set(self, k, v):
        z = self._z()
        if self.quiet or not z or getattr(z, k) == v: return
        self.m.checkpoint(); z = self._z(); setattr(z, k, v)
        if k in self.dz: self.m.changed(); return
        other = {"lo": "hi", "hi": "lo", "lovel": "hivel", "hivel": "lovel"}[k]
        if self.m.ins.rhythm and k == "lo": z.hi = v
        if (z.lo > z.hi) or (z.lovel > z.hivel): setattr(z, other, v)
        self.m.changed()
    def _pick(self, _): self.m.ins = self.m.p.instruments.get(self.c.currentData()); self.refill(); self.m.audition()
    def _rename(self):
        t = self.name.text().strip()
        if self.m.ins and t and t != self.m.ins.name: self.m.checkpoint(); self.m.ins.name = t; self.m.changed(False)
    def new(self, drum):
        ids = self.m.lib.ids(); P = self.m.p; un = [i for i in ids if not P.assets[i].recipe.pitched]
        if not drum: ids = [i for i in ids if i not in un]
        if not ids: self.m.say("Those sounds have no root note. Use New drum kit, or set a root in the analyzer.", WARN); return
        from ..piano import card_title, split_families
        used = {(i.card_name or i.name[:12]).lower() for i in P.instruments.values()}
        self.m.checkpoint(); G = [[P.assets[i] for i in ids]] if drum else split_families([P.assets[i] for i in ids]); first = None
        for g in G:
            n = "Drum kit" if drum else "Instrument" if len(G) == 1 else (NOTE_TAIL.sub("", g[0].name).strip(" -_") or "Instrument"); taken = {i.name for i in P.instruments.values()}; k = 1; nm = n if len(G) > 1 else f"{n} 1"
            while nm in taken: k += 1; nm = f"{n} {k}"
            I = Instrument(uuid.uuid4().hex[:12], nm, P.auto_map([a.id for a in g], drum), drum); I.card_name = card_title(nm, used) if len(G) > 1 else ""; I.stereo = not drum and advice(P, I)[0] and all(a.channels < 2 or a.recipe.channels == "keep" for a in g); P.instruments[I.id] = I; first = first or I
        self.m.ins = first; self.m.targets.button(3).setChecked(True); self.m.changed(); self.m.say(f"Mapped {len(ids)} sound{'s' * (len(ids) != 1)}" + (f" as {len(G)} instruments, because they are different sounds on the same note" if len(G) > 1 else "") + (f"; left out {len(un)} unpitched" if un and not drum else ""))
    def stereo(self, on): self.make_stereo([self.m.ins], bool(on))
    def make_stereo(self, L, on):
        P = self.m.p; ids = [i.id for i in L]; self.c_st.setChecked(L[0].stereo if self.m.ins in L else self.c_st.isChecked())
        def done(made):
            self.m.checkpoint(); I = [P.instruments[k] for k in ids if k in P.instruments]; full = []
            for n, i in enumerate(I): full += switch(P, i, on, made if not n else None)
            bad = [P.assets[k].name for k, (r, s) in made.items() if s == "review" and k in P.assets]; self.m.changed(); self.m.wave.reload(True); who = I[0].name if len(I) == 1 else f"{len(I)} instruments"
            t = f"{who} now stereo: left and right are separate waves, played by paired tones" if on else f"{who} now mono"; t += f". No room for a pair in: {', '.join(full[:3])}. Set those up by hand" if full else ""; t += f". Listen to the loop of: {', '.join(bad[:3])}{' and more' if len(bad) > 3 else ''}" if bad else ""; self.m.say(t, WARN if full or bad else MINT)
        self.m.run(lambda j: prepare(P, L, on, j.progress), done, "Checking both sides" if on else "Checking in mono", fail=lambda e: self.m.say("Cancelled", WARN) if isinstance(e, InterruptedError) else self.m.error("Stereo could not be changed", e), exclusive=True)
    def _bright(self, v): self.m.checkpoint(); self.m.ins.bright = bool(v); self.m.changed(False)
    def _drum(self):
        z, k = self._z(), self.d_key.currentData()
        if self.quiet or not z or z.lo == k: return
        from ..drums import MUTE, PAN
        self.m.checkpoint(); z = self._z(); z.lo = z.hi = k; z.mute = MUTE.get(k, 0); z.pan = PAN.get(k, 0); self.m.changed()
    def _ready(self, ids):
        P = self.m.p
        for i in ids:
            a = P.assets[i]
            if a.loop_state not in ("manual", "locked"): a.kind = "drum"; a.recipe.loop_style = "oneshot"; a.loop_state = "none"; a.recipe.crossfade_ms = 0.0
    def drums(self):
        from ..drums import setup
        ids, P, k = self.m.lib.ids(), self.m.p, 1
        while f"Drum kit {k}" in {i.name for i in P.instruments.values()}: k += 1
        r = setup(P, ids, f"Drum kit {k}"); self.m.checkpoint(); self._ready(ids)
        for i in r["instruments"]: P.instruments[i.id] = i
        self.m.ins = r["instruments"][0]; self.m.targets.button(3).setChecked(True); self.m.changed(); self.m.wave.reload(True); n, u = len(r["instruments"]), r["unknown"]
        self.m.say(f"Mapped {len(ids)} sounds" + (f" into {n} kits with the same layout, because some drums have several takes" if n > 1 else " to their standard keys") + (f". Not recognised, so placed from E6 up: {', '.join(u[:4])}{' and more' if len(u) > 4 else ''}" if u else ""), WARN if u else MINT)
    def even(self, amount=1.0):
        from ..even import plan
        P, I = self.m.p, copy.deepcopy(self.m.ins); A = {z.asset: copy.deepcopy(P.assets[z.asset]) for z in I.zones}
        def done(r): self.m.say(f"Compared {len(r['rows'])} sounds"); self.dlg = EvenDialog(self, I.id, r, amount); self.dlg.open()
        self.m.run(lambda j: plan(P, A, I.zones, amount, j.progress), done, "Comparing the notes", fail=lambda e: self.m.say("Cancelled", WARN) if isinstance(e, InterruptedError) else self.m.error("The notes could not be compared", e), exclusive=True)
    def set_even(self, recipes):
        self.m.checkpoint()
        for k, r in recipes.items():
            if k in self.m.p.assets: self.m.p.assets[k].recipe = r
        self.m.changed(); self.m.wave.reload(True)
    def piano(self):
        from ..piano import setup
        ids, P, k = self.m.lib.ids(), self.m.p, 1
        while f"Piano {k}" in {i.name for i in P.instruments.values()}: k += 1
        def done(r):
            self.m.checkpoint()
            for a in r["assets"]: P.assets[a.id] = a
            P.instruments[r["instrument"].id] = r["instrument"]; self.m.ins = r["instrument"]; room = len(P.patches) < 128
            if room: P.patches[r["patch"].id] = r["patch"]; self.m.pat.cur = r["patch"]
            self.last = r; self.m.targets.button(3).setChecked(True); self.m.cur = P.assets.get(self.m.cur.id) if self.m.cur else None; self.m.changed(); self.m.wave.reload(True); n = len(r["assets"]); t = f"Piano ready: {n} sound{'s' * (n != 1)}, " + (f"{r['real_layers']} recorded velocity layers" if r["real_layers"] > 1 else f"{2 if r['stereo'] else 3} velocity levels from one strength") + (f", {len(r['oneshot'])} without a loop" if r["oneshot"] else "") + ("" if room else ", no patch because the project has 128")
            e = r["even"]; g = e["gaps"]; t += (". Stereo, so left and right each get a tone" if r["stereo"] else ". Mono: " + r["stereo_why"][:1].lower() + r["stereo_why"][1:] if any(a.channels > 1 for a in r["assets"]) else ""); t += f". Evened: volume differences {e['volume'][0]:.1f} to {e['volume'][1]:.1f} dB" if e["volume"][0] > e["volume"][1] + .1 else ""
            more = ([f"wide key gaps, see Even out"] if g else []) + ([f"used {r['notes']} of {r['found']} notes, the most one card wave holds"] if r["found"] > r["notes"] else []) + ([f"left out {', '.join(r['skipped'][:3])}"] if r["skipped"] else []) + ([f"root taken from the name: {', '.join(r['fixed'][:3])}"] if r["fixed"] else []) + (["only 4 layers fit in a patch"] if r["real_layers"] > 4 else []); self.m.say(t + ("; " + "; ".join(more) if more else ""), WARN if r["skipped"] or r["real_layers"] > 4 or g else MINT)
        self.m.run(lambda j: setup(P, ids, f"Piano {k}", 3, j.progress), done, "Setting up the piano", fail=lambda e: self.m.say("Cancelled", WARN) if isinstance(e, InterruptedError) else self.m.error("The piano could not be set up", e), exclusive=True)
    def add(self):
        I = self.m.ins; ids = self.m.lib.ids()
        if I.rhythm:
            from ..drums import assign, zones
            kits, lost = assign([self.m.p.assets[i] for i in ids], {z.lo for z in I.zones}); more = sum(len(g) for q in kits[1:] for g in q.values()); self.m.checkpoint(); I.zones = sorted(I.zones + zones(kits[0]), key=lambda z: (z.lo, z.lovel)); self._ready([z.asset for z in zones(kits[0])]); self.m.changed(); self.m.say(f"Added {len(ids) - more} drums" + (f"; {more} left out because their keys are taken. Use New drum kit for those" if more else ""), WARN if more else MINT); return
        self.m.checkpoint(); used = {k for z in I.zones for k in range(z.lo, z.hi + 1)}
        for i in ids:
            r = self.m.p.assets[i].recipe; k = r.root if r.pitched else next((k for k in range(36, 128) if k not in used), 127); used.add(k); I.zones.append(Zone(i, k, k))
        self.m.changed(); self.m.say(f"Added {len(ids)} zones. Set their key ranges below.")
    def rem(self): i = self.t.currentRow(); self.m.checkpoint(); del self.m.ins.zones[i]; self.m.changed()
    def delete(self): self.m.checkpoint(); self.m.p.instruments.pop(self.m.ins.id); self.m.ins = next(iter(self.m.p.instruments.values()), None); self.m.changed(); self.m.say("Instrument deleted. Undo brings it back.")
    def export(self):
        d = ExportDialog(self.m, True)
        if d.exec() != QDialog.Accepted: return
        f = QFileDialog.getExistingDirectory(self, "Export the instrument folder to", self.m.st.value("export_dir", str(Path.home())))
        if not f: return
        self.m.st.setValue("export_dir", f); bits, _, cut = d.choice(); I = copy.deepcopy(self.m.ins); P = self.m.p; odd = P.odd_effects(I)
        self.m.run(lambda j: P.export_sfz(I, f, bits, cut), lambda p: self.m.say(f"Exported to {p}" + (f". {len(odd)} of its sounds have different effects" if odd else ""), WARN if odd else MINT), "Exporting", exclusive=True)


# ==================================================================== settings
class SettingsPage(QWidget):
    def __init__(self, m):
        super().__init__(); self.m = m; o = QVBoxLayout(self); o.setContentsMargins(0, 0, 0, 0); w = QWidget(); sc = QScrollArea(); sc.setWidget(w); sc.setWidgetResizable(True); o.addWidget(sc); V = QVBoxLayout(w); V.setContentsMargins(0, 0, 8, 0); V.setSpacing(10)
        self.dev, self.blk, self.mid, self.mout = QComboBox(), QComboBox(), QComboBox(), QComboBox(); self.chn = QSpinBox(minimum=1, maximum=16); self.chn.setAccessibleName("MIDI channel"); self.chn.valueChanged.connect(lambda v: self.m.st.setValue("midi_ch", v)); self.mout.activated.connect(self._out); [self.blk.addItem(f"{b} frames", b) for b in (128, 256, 512, 1024, 2048)]; self.l = label("", "muted", True); self.lm = label("", "muted", True)
        for q in (self.dev, self.mid, self.mout): q.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon); q.setMinimumContentsLength(34)
        self.dev.activated.connect(self._audio); self.blk.activated.connect(self._audio); self.mid.activated.connect(self._midi)
        V.addWidget(card(label("Sound output", "h"), row(label("Device", "muted"), self.dev, label("Buffer", "muted"), self.blk, button("Refresh", self.rescan)), self.l)); V.addWidget(card(label("MIDI", "h"), row(label("Input", "muted"), self.mid), row(label("Output", "muted"), self.mout, label("Channel", "muted"), self.chn), self.lm, label("The input receives notes and patches. The output is used only for things you start in the patch editor: requests, live edits, notes and confirmed writes.", "muted", True)))
        self.a4 = QDoubleSpinBox(minimum=400, maximum=480, decimals=1, suffix=" Hz", keyboardTracking=False); self.a4.valueChanged.connect(self._a4); V.addWidget(card(label("Tuning reference", "h"), row(label("A4", "muted"), self.a4), label("Applies to sounds you import from now on.", "muted")))
        self.qa = label("", "muted", True); self.qa.setTextInteractionFlags(Qt.TextSelectableByMouse); V.addWidget(card(label("Checks", "h"), row(button("Run self-test", self.test), button("Verify original recordings", self.verify)), self.qa))
        V.addWidget(card(label("About", "h"), label(f"{APP_NAME} {__version__}, audio processing version {DSP_VERSION}, Python {platform.python_version()}\nFree software under the GNU GPL version 3. Works offline and sends nothing anywhere.\n"
            "Not in this version yet: spectral morphing, sample EQ and effects, and Curtis filters. Card images and patches pass software checks but have not been tested on a synthesizer. Playback here is a preview, not proof of how a Roland will sound. Not affiliated with Roland.", "muted", True), row(button("Open log folder", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(data_dir()))))))); V.addStretch(1)
    def fill(self):
        s = self.m.st; self.dev.clear(); self.dev.addItem("System default", ""); [self.dev.addItem(n, n) for _, n in Engine.devices()]; self.dev.setCurrentIndex(max(0, self.dev.findData(s.value("audio_device", "")))); self.blk.setCurrentIndex(max(0, self.blk.findData(int(s.value("block", 512))))); self.mid.clear(); self.mid.addItem("Off", ""); [self.mid.addItem(p, p) for p in MidiIn.ports()]; self.mid.setCurrentIndex(max(0, self.mid.findData(self.m.midi.name))); self.mout.clear(); self.mout.addItem("Off", ""); [self.mout.addItem(p, p) for p in MidiOut.ports()]; self.mout.setCurrentIndex(max(0, self.mout.findData(self.m.out.name))); self.chn.setValue(int(s.value("midi_ch", 1)))
        with QSignalBlocker(self.a4): self.a4.setValue(self.m.p.settings["a4"])
        self._info()
    def rescan(self):
        try:                                    # PortAudio only rescans after a restart
            import sounddevice as sd; self.m.engine.close(); sd._terminate(); sd._initialize()
        except Exception as e: log.warning("rescan: %s", e)
        self.m.start_audio(); self.fill()
    def _info(self):
        e = self.m.engine; self.l.setText(f"Playing at {e.rate / 1000:g} kHz, about {e.stream.latency * 1000:.0f} ms delay, {e.dropouts} dropouts so far. If you hear crackling, choose a larger buffer." if e.stream else e.error or "No audio output"); self.lm.setText(self.m.synth_text())
    def _audio(self, _): self.m.st.setValue("audio_device", self.dev.currentData()); self.m.st.setValue("block", self.blk.currentData()); self.m.start_audio(); self._info()
    def _midi(self, _):
        n = self.mid.currentData(); self.m.piano.clear("midi")
        try: self.m.midi.open(n) if n else self.m.midi.close(); self.m.st.setValue("midi", n)
        except Exception as e: self.m.error("The MIDI input could not be opened", e)
        self.m._enable()
        self._info()
    def _out(self, _):
        n = self.mout.currentData(); self.m.keys_out = False; self.m.pat.c_keys.setChecked(False); self.m.pat.c_live.setChecked(False); self.m.link.forget()
        try: self.m.out.open(n) if n else self.m.out.close(); self.m.st.setValue("midi_out", n)
        except Exception as e: self.m.error("The MIDI output could not be opened", e)
        self._info(); self.m._enable()
    def _a4(self, v): self.m.p.settings["a4"] = v; self.m.t_save.start()
    def test(self):
        from ..selftest import checks
        self.m.run(lambda j: checks(j.progress), lambda r: (self.qa.setText("\n".join(f"{'Pass' if ok else 'FAIL'}  {n}" + (f": {d}" if d else "") for n, ok, d in r)), self.m.say("Self-test passed" if all(x[1] for x in r) else "Self-test found a problem", MINT if all(x[1] for x in r) else ERR)), "Running the self-test", exclusive=True)
    def verify(self): self.m.run(lambda j: self.m.p.verify(), lambda bad: (self.qa.setText("Missing or changed: " + ", ".join(bad) if bad else f"All {len(self.m.p.assets)} originals match their stored fingerprints."), self.m.say("Originals checked" if not bad else "Some originals have a problem", ERR if bad else MINT)), "Checking originals", exclusive=True)


def data_dir() -> Path: p = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)); p.mkdir(parents=True, exist_ok=True); return p


def start(argv=None, project=None, audio=True):
    """-> (app, window)"""
    from logging.handlers import RotatingFileHandler
    app = QApplication.instance() or QApplication(argv or sys.argv); app.setOrganizationName("Holley"); app.setApplicationName("SRJV80 Sound Builder"); app.setApplicationVersion(__version__); D = data_dir(); theme.apply(app, D)
    if not log.handlers: h = RotatingFileHandler(D / "app.log", maxBytes=500_000, backupCount=2, encoding="utf-8"); h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s")); log.addHandler(h); log.setLevel(logging.INFO)
    st = QSettings(str(D / "settings.ini") if project is None else str(Path(project).with_suffix(".ini")), QSettings.IniFormat); win = None
    def hook(t, v, tb):
        log.error("%s", "".join(traceback.format_exception(t, v, tb)))
        if win: win.error("Something went wrong", f"{v}\nDetails are in the log (Settings & QA, Open log folder).")
    sys.excepthook = hook; p = None; note = ""
    last = project or st.value("last_project", "")
    if last and (Path(last) / "project.json").exists():
        try: p = Project.open(last); p.snapshot()
        except (OSError, ProjectError) as e: note = f"{last}: {e}"
    if p is None:
        base = Path(project) if project else Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)) / "Holley SRJV80" / "My Sounds.holley"; f, n = base, 2
        if not note and (f / "project.json").exists():
            try: p = Project.open(f)
            except (OSError, ProjectError) as e: note = f"{f}: {e}"
        while p is None:
            if not f.exists(): p = Project.create(f)
            else: f = base.with_name(f"{base.stem} {n}.holley"); n += 1
    win = Main(p, st, audio)
    if note: QTimer.singleShot(300, lambda: win.error("Your last project could not be opened, so a new one was started", note))
    return app, win
