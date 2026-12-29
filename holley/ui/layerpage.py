"""Combine two sounds: Wave A and Wave B are set separately, then printed into one new WAV."""
from __future__ import annotations
import tempfile
from dataclasses import replace
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import *
from ..layer import Layer, Side, create, natural_frames, render_layer
from .theme import MINT, MUTED, WARN
from .widgets import WaveView


class LayerPage(QWidget):
    def __init__(self, m):
        from .main import button, card, label, row
        super().__init__(); self.m = m; self.quiet = False; self.w = {}; self.what = "mix"; self.n = 0; self.audio = None; O = QVBoxLayout(self); O.setContentsMargins(0, 0, 0, 0); s = QScrollArea(); s.setWidgetResizable(True); O.addWidget(s); f = QWidget(); f.setObjectName("page"); s.setWidget(f); V = QVBoxLayout(f); V.setContentsMargins(0, 0, 0, 0); V.setSpacing(10)
        V.addWidget(label("Both sounds are printed into one new WAV, which can go on a card. This is not the same as a patch's four tones, which the synth keeps separate.", "muted", True)); H = QHBoxLayout(); H.setSpacing(12); V.addLayout(H)
        def spin(lo, hi, suf, st=1.0, d=1, v=0.0): s = QDoubleSpinBox(minimum=lo, maximum=hi, decimals=d, singleStep=st, suffix=suf, value=v, keyboardTracking=False); s.valueChanged.connect(self._changed); return s
        for k in "ab":
            c = QComboBox(); c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon); c.setMinimumContentsLength(16); c.activated.connect(self._changed); c.setAccessibleName(f"Wave {k.upper()} sound"); g = QGridLayout(); g.setVerticalSpacing(7); g.setColumnStretch(1, 1); g.setColumnStretch(3, 1); W = dict(asset=c, gain_db=spin(-60, 24, " dB", .5), semitones=spin(-36, 36, " st", 1, 2), delay_ms=spin(0, 10000, " ms", 10), fade_in_ms=spin(0, 10000, " ms", 10), fade_out_ms=spin(0, 10000, " ms", 10))
            for i, (f, t) in enumerate((("gain_db", "Level"), ("semitones", "Pitch"), ("delay_ms", "Start after"), ("fade_in_ms", "Fade in"), ("fade_out_ms", "Fade out"))): g.addWidget(label(t, "muted"), i // 2, 2 * (i % 2)); g.addWidget(W[f], i // 2, 2 * (i % 2) + 1); W[f].setAccessibleName(f"Wave {k.upper()} {t.lower()}")
            W["sustain"] = QCheckBox("Keep looping to the full length"); W["sustain"].setChecked(True); W["invert"] = QCheckBox("Invert polarity"); [W[x].clicked.connect(self._changed) for x in ("sustain", "invert")]; self.w[k] = W; H.addWidget(card(label(f"Wave {k.upper()}", "h"), c, g, row(W["sustain"], W["invert"])))
        self.mode = QComboBox(); self.mode.addItem("Mix together", "mix"); self.mode.addItem("Crossfade from A to B", "crossfade"); self.mode.activated.connect(self._changed); self.bal = QSlider(Qt.Horizontal, minimum=0, maximum=100, value=50); self.bal.setAccessibleName("Balance between Wave A and Wave B"); self.bal.setFixedWidth(150); self.bal.valueChanged.connect(self._changed); self.l_bal = label("", "muted"); self.l_bal.setFixedWidth(90); self.xs, self.xl = spin(0, 60000, " ms", 10, 0, 300), spin(1, 60000, " ms", 10, 0, 700); self.sec = spin(0, 60, " s", .1, 2); self.sec.setSpecialValueText("Automatic"); self.norm = QCheckBox("Set peak to −1 dB"); self.norm.setChecked(True); self.norm.clicked.connect(self._changed)
        a = QWidget(); a.setLayout(row(label("Balance", "muted"), self.bal, self.l_bal)); b = QWidget(); b.setLayout(row(label("Starts at", "muted"), self.xs, label("Takes", "muted"), self.xl)); self.r_mix, self.r_xf = a, b; [x.layout().setContentsMargins(0, 0, 0, 0) for x in (a, b)]; V.addWidget(card(row(self.mode, a, b, label("Length", "muted"), self.sec, self.norm)))
        self.g = QButtonGroup(self); q = []
        for i, (t, k) in enumerate((("Hear Wave A", "a"), ("Hear Wave B", "b"), ("Hear the result", "mix"))): x = QPushButton(t); x.setCheckable(True); x.key = k; self.g.addButton(x, i); q.append(x)
        self.g.button(2).setChecked(True); self.g.idClicked.connect(lambda i: self._what(self.g.button(i).key)); self.v = WaveView(); self.v.setMinimumHeight(130); self.v.message = "Choose two sounds"; V.addWidget(self.v, 1); self.name = QLineEdit(); self.name.setPlaceholderText("Name for the new sound"); self.name.setAccessibleName("Name for the new sound"); self.name.setFixedWidth(230); self.b_make = button("Create sound", self.make, True, "Adds a new WAV to the library. Wave A and Wave B are not changed."); self.l = label("", "muted", True); V.addLayout(row(*q, QWidget(), self.name, self.b_make, stretch=False)); V.itemAt(V.count() - 1).layout().setStretch(3, 1); V.addWidget(self.l); self.t = QTimer(self, singleShot=True, interval=180, timeout=self.render); self._labels()

    def enable(self, b): self.b_make.setEnabled(b and self.audio is not None)
    def layer(self):
        s = lambda k: Side(self.w[k]["asset"].currentData() or "", *(self.w[k][f].value() for f in ("gain_db", "semitones", "delay_ms", "fade_in_ms", "fade_out_ms")), self.w[k]["invert"].isChecked(), self.w[k]["sustain"].isChecked())
        return Layer(s("a"), s("b"), self.mode.currentData(), float(self.bal.value()), self.xs.value(), self.xl.value(), self.sec.value(), 32000, self.norm.isChecked())
    def refill(self):
        A = [a for a in self.m.p.assets.values()]; self.quiet = True
        for n, k in enumerate("ab"):
            c = self.w[k]["asset"]; cur = c.currentData(); c.clear(); [c.addItem(a.name, a.id) for a in A]; i = c.findData(cur); c.setCurrentIndex(i if i >= 0 else min(n, len(A) - 1))
        self.quiet = False
        if self.m.stack.currentWidget() is self: self.t.start()
    def shown(self):
        s = self.m.lib.ids()
        if len(s) == 2: self.quiet = True; [self.w[k]["asset"].setCurrentIndex(self.w[k]["asset"].findData(i)) for k, i in zip("ab", s)]; self.quiet = False
        self.t.start()
    def _labels(self): x = self.mode.currentData() == "crossfade"; self.r_mix.setVisible(not x); self.r_xf.setVisible(x); v = self.bal.value(); self.l_bal.setText("Equal" if v == 50 else f"{'A' if v < 50 else 'B'} louder" if 0 < v < 100 else f"Only {'A' if v == 0 else 'B'}")
    def _changed(self, *_):
        if not self.quiet: self._labels(); self.t.start()
    def _what(self, k): self.what = k; self.t.start()
    def render(self):
        l, w = self.layer(), self.what; self.n += 1; n = self.n; P = self.m.p; r = P.assets.get(l.a.asset); mid = (r.recipe.root + r.recipe.cents / 100 + l.a.semitones) if r and r.recipe.pitched else 60
        if w == "b" and l.b.asset in P.assets: q = P.assets[l.b.asset].recipe; mid = q.root + q.cents / 100 + l.b.semitones if q.pitched else 60
        if not P.assets: self.audio = None; self.v.set_audio(None, 1); self.l.setText("Import or add at least one sound first."); self.enable(self.m.busy is None); return
        def done(y):
            if n != self.n: return
            self.audio = (y, l.rate, mid); self.v.set_audio(y, l.rate); self.l.setText(f"{len(y) / l.rate:.2f} seconds, 32 kHz mono. Root {self._root(mid)}. Play the keyboard to hear it."); self.l.setStyleSheet(f"color:{MUTED}"); self.enable(self.m.busy is None); self.m.audition()
        def fail(e):
            if n == self.n: self.audio = None; self.v.set_audio(None, 1); self.l.setText(str(e)); self.l.setStyleSheet(f"color:{WARN}"); self.enable(self.m.busy is None); self.m.audition()
        self.m.run(lambda j: render_layer(P, l, None if w == "mix" else w), done, fail=fail)
    def _root(self, m): from ..analysis import note_name; return note_name(max(0, min(127, round(m))))
    def make(self):
        l, P = self.layer(), self.m.p; nm = self.name.text().strip() or f"{P.assets[l.a.asset].name} + {P.assets[l.b.asset].name}"; self.m.checkpoint()
        def work(j):
            with tempfile.TemporaryDirectory() as d: return create(P, l, nm[:80], d)
        def done(r): a, clip = r; self.name.clear(); self.m.changed(False); self.m.select(a.id); self.m.say(f"Created {a.name}" + (". It clips: lower the levels or tick Set peak" if clip else ". Find its loop in the analyzer."), WARN if clip else MINT)
        self.m.run(work, done, "Creating the sound", exclusive=True)
