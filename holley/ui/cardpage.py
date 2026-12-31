"""ROM build & capacity: choose instruments, check, listen to the decoded card, save the BIN."""
from __future__ import annotations
from pathlib import Path
from PySide6.QtCore import Qt, QRectF, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import *
from ..card import build, plan, CardError, Issue, image, reader
from ..card.build import finish, options, rendered
from ..card.half import verdict, treble
from ..project import safe_name
from ..stereo import advice
from .theme import DEEP, ERR, LINE, MINT, MUTED, PANEL, PRIMARY, TEXT, WARN
from .widgets import _small

LEVEL = {"error": ("Fix", ERR), "warning": ("Check", WARN), "note": ("Note", MUTED)}


class CapacityView(QWidget):
    """The card's eight 1 MB blocks; a sound must fit inside one of them."""
    def __init__(self): super().__init__(); self.free = None; self.setFixedHeight(58); self.setAccessibleName("Card space")
    def set(self, free): self.free = free; self.update()
    def paintEvent(self, _):
        p = QPainter(self); _small(p); w = (self.width() - 7 * 5) / 8
        for i in range(8):
            r = QRectF(i * (w + 5), 0, w, 34); p.fillRect(r, QColor(PANEL)); f = self.free[i] if self.free else image.PAYLOAD
            u = 1 - f / image.PAYLOAD; p.fillRect(QRectF(r.x(), 0, w * u, 34), QColor(PRIMARY)); p.setPen(QColor(TEXT))
            if self.free: p.drawText(r, Qt.AlignCenter, f"{u * 100:.0f}%")
            p.setPen(QColor(MUTED)); p.drawText(QRectF(r.x(), 37, w, 18), Qt.AlignCenter, f"{f / 1024:,.0f} KB free" if self.free else f"Block {i + 1}")


class CardPage(QWidget):
    def __init__(self, m):
        from .main import button, card, label, row, table
        super().__init__(); self.m = m; self.quiet = False; self.card = None; self.stale = False; self.planned = -1; self.free = None; V = QVBoxLayout(self); V.setContentsMargins(0, 0, 0, 0); V.setSpacing(8)
        self.b_build = button("Build BIN…", self.build, True, "Makes the 8 MB card image. It is saved only if every check passes."); self.b_prev = button("Preview card", self.preview, tip="Builds in memory, then plays the decoded card sounds on the keyboard"); self.b_open = button("Open BIN…", self.open, tip="Look inside a card image and play its waves")
        self.bright = QCheckBox("Brighten for the synth"); self.bright.setToolTip("Roland's playback softens highs, by about 4 dB at 8 kHz. This boosts them beforehand to compensate.\nNot proven on hardware yet, so compare both on a real card."); self.bright.clicked.connect(self._bright)
        self.pats = QCheckBox("Patches on card"); self.pats.setToolTip("Experimental. Also writes your XP-30 patches into the card's own patch table, like Roland's boards.\nThe format is well documented by others but untested on an XP-30. The SYX bank stays the main copy."); self.pats.clicked.connect(self._pats)
        self.b_st = button("Stereo where it helps", self.stereo, tip="Measures every instrument and keeps left and right only where they really differ. Uses twice the space for those."); self.b_sm = button("Save space…", self.space, tip="Lists the dark sounds that can be stored at half rate, for half the space"); V.addLayout(row(self.b_build, self.b_prev, self.b_open, self.b_st, self.b_sm, self.bright, self.pats)); self.cap = CapacityView(); self.l_cap = label("", None, True); V.addWidget(card(self.l_cap, self.cap))
        self.t = table(["On card", "Instrument", "Name on card", "Zones", "Sides"], 1); self.t.setSelectionMode(QAbstractItemView.SingleSelection); self.t.setAccessibleName("Instruments for the card"); self.t.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed); self.t.itemChanged.connect(self._edited)
        self.w = table(["No.", "Wave", "Velocity", "Sounds"], 3); self.w.setSelectionMode(QAbstractItemView.SingleSelection); self.w.setAccessibleName("Waves on the card"); self.w.itemSelectionChanged.connect(self._wave); self.l_w = label("Card preview", "h"); self.l_w2 = label("", "muted", True)
        L = QWidget(); a = QVBoxLayout(L); a.setContentsMargins(0, 0, 0, 0); a.addWidget(label("Instruments", "h")); a.addWidget(self.t, 1); R = QWidget(); a = QVBoxLayout(R); a.setContentsMargins(0, 0, 0, 0); a.addWidget(self.l_w); a.addWidget(self.l_w2); a.addWidget(self.w, 1)
        s = QHBoxLayout(); s.setSpacing(14); s.addWidget(L, 1); s.addWidget(R, 1); V.addLayout(s, 3)
        self.i = table(["", "Where", "What to know"], 2); self.i.setSelectionMode(QAbstractItemView.NoSelection); self.i.setWordWrap(True); self.i.setAccessibleName("Card messages"); self.i.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents); V.addWidget(self.i, 2)
        self.timer = QTimer(self, singleShot=True, interval=350, timeout=self.check); self._messages([]); self._waves()

    def opts(self): return options(self.m.p)
    def enable(self, b): n = any(i.on_card for i in self.m.p.instruments.values()); self.b_build.setEnabled(b and n); self.b_prev.setEnabled(b and n); self.b_open.setEnabled(b); self.t.setEnabled(b); self.b_st.setEnabled(b and n); self.b_sm.setEnabled(b and n); self.bright.setEnabled(b); self.pats.setEnabled(b)

    def refill(self):
        """Called after any project change."""
        self.stale = self.card is not None; self.quiet = True; P = self.m.p; self.bright.setChecked(bool(P.settings.get("card_brighten"))); self.pats.setChecked(bool(P.settings.get("card_patches"))); I = list(P.instruments.values()); self.t.setRowCount(len(I)); from ..card.build import card_name
        for r, i in enumerate(I):
            c = QTableWidgetItem(); c.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable); c.setCheckState(Qt.Checked if i.on_card else Qt.Unchecked); c.setData(Qt.UserRole, i.id); self.t.setItem(r, 0, c)
            for k, v in ((1, i.name), (3, str(len(i.zones))), (4, "Stereo" if i.stereo and not i.rhythm else "Mono")): c = QTableWidgetItem(v); c.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable); self.t.setItem(r, k, c)
            c = QTableWidgetItem(card_name(i)); c.setToolTip("Double-click to change. Up to 12 plain characters."); self.t.setItem(r, 2, c)
        self.quiet = False; self._waves_label(); self.enable(self.m.busy is None)
        if self.m.stack.currentWidget() is self: self.timer.start()

    def shown(self): self.timer.start()
    def ready(self): return bool(self.card and self.card.waves)
    def reset(self): self.card = None; self.stale = False; self._waves(); self.m.targets.button(4).setEnabled(False)

    def _edited(self, it):
        if self.quiet: return
        i = self.m.p.instruments.get(self.t.item(it.row(), 0).data(Qt.UserRole))
        if not i: return
        if it.column() == 0 and i.on_card != (it.checkState() == Qt.Checked): self.m.checkpoint(); i.on_card = not i.on_card; self.m.changed(False)
        elif it.column() == 2:
            t = it.text().strip().encode("ascii", "ignore").decode()[:12]
            if t != i.card_name: self.m.checkpoint(); i.card_name = t; self.m.changed(False)
    def _bright(self, v): self.m.p.settings["card_brighten"] = bool(v); self.m.t_save.start(); self.stale = self.card is not None; self._waves_label(); self.timer.start()

    def _pats(self, v): self.m.p.settings["card_patches"] = bool(v); self.m.t_save.start(); self.stale = self.card is not None; self._waves_label(); self.timer.start()

    def stereo(self):
        P = self.m.p; I = [i for i in P.instruments.values() if i.on_card and i.zones and not i.rhythm and not i.stereo]; L = [i for i in I if advice(P, i)[0]]
        if L: self.m.map.make_stereo(L, True)
        else: self.m.say("Nothing to change: no other instrument on the card gains from stereo. Hover over Stereo on the mapping page to see why.")

    def space(self):
        P, o = self.m.p, self.opts()
        def done(L): self.dlg = SpaceDialog(self, L); self.dlg.open()
        self.m.run(lambda j: scan(P, o, j.progress), done, "Measuring the treble in each sound", exclusive=True, fail=lambda e: self.m.say("Cancelled", WARN) if isinstance(e, InterruptedError) else self.m.error("The sounds could not be measured", e))
    def set_half(self, ids):
        P = self.m.p; was = {k for k, a in P.assets.items() if a.half_rate}; ids = set(ids)
        if was == ids: self.m.say("No change"); return
        self.m.checkpoint()
        for k, a in P.assets.items(): a.half_rate = k in ids
        self.m.changed(False); self.m.say(f"{len(ids)} sound{'s' * (len(ids) != 1)} will be stored at half rate. Preview card plays them as they will be stored." if ids else "Every sound is stored at full rate")

    # ---- checking
    def check(self):
        P, k = self.m.p, self.m._rev; o = self.opts(); self.planned = n = self.planned + 1; self.l_cap.setText("Checking what fits…"); self.l_cap.setStyleSheet(f"color:{MUTED}")
        def done(d):
            if n != self.planned: return
            self._usage(d["free"] if d["preps"] else None); self._messages(d["issues"])
        self.m.run(lambda j: plan(P, o), done, fail=lambda e: self._messages([Issue("error", "Card", str(e))]))
    def _usage(self, free):
        self.free = free; self.cap.set(free)
        if not free: self.l_cap.setText("Nothing on the card yet. An 8 MB card holds about 253 seconds of 32 kHz mono sound."); self.l_cap.setStyleSheet(f"color:{MUTED}"); return
        tot, f = 8 * image.PAYLOAD, sum(free); self.l_cap.setText(f"{(tot - f) / 1024:,.0f} KB used, {f / 1024:,.0f} KB free ({100 * f / tot:.0f}%). Room for about {f / 32000:.0f} more seconds; the longest single sound that fits is {max(free) / 32000:.1f} s."); self.l_cap.setStyleSheet(f"color:{WARN if f < tot * .05 else TEXT}")
    def _messages(self, L):
        from .main import cell
        L = sorted(L, key=lambda i: ("error", "warning", "note").index(i.level)); self.i.setRowCount(len(L)); self.i.setVisible(bool(L))
        for r, i in enumerate(L): t, c = LEVEL[i.level]; [self.i.setItem(r, k, cell(v, c if k == 0 else None)) for k, v in enumerate((t, i.where, i.text))]

    # ---- building
    def _done(self, rep, card, path=None):
        self.card = card; self.stale = False; self._waves([(w["velocity"], ", ".join(dict.fromkeys(z["sample"] for z in w["zones"]))) for w in rep["waves"]]); self._messages([Issue(**x) for x in rep["messages"]]); self.m.targets.button(4).setEnabled(True); self.w.selectRow(0); self.play()
        self.m.say(f"Saved {Path(path).name}. All software checks passed; not yet tested on hardware." if path else "Card built in memory and checked. Play the keyboard to hear the decoded card.")
    def _failed(self, e):
        if isinstance(e, CardError): self._messages(e.issues); self.m.say("The card was not built. See the items marked Fix.", ERR)
        elif isinstance(e, InterruptedError): self.m.say("Cancelled. No file was written.", WARN)
        else: self.m.error("The card could not be built", e)
    def preview(self): P, o = self.m.p, self.opts(); self.m.run(lambda j: build(P, None, o, j.progress), lambda r: self._done(*r), "Building the preview", fail=self._failed, exclusive=True)
    def build(self):
        s = self.m.st; f, _ = QFileDialog.getSaveFileName(self, "Build the card image", str(Path(s.value("card_dir", str(Path.home()))) / f"{safe_name(self.m.p.name)} SRJV.bin"), "SR-JV80 card image (*.bin)")
        if f: self.build_to(f if f.lower().endswith(".bin") else f + ".bin")
    def build_to(self, f):
        self.m.st.setValue("card_dir", str(Path(f).parent)); P, o = self.m.p, self.opts(); self.m.run(lambda j: build(P, f, o, j.progress), lambda r: self._done(*r, f), "Building the card", fail=self._failed, exclusive=True)
    def open(self):
        f, _ = QFileDialog.getOpenFileName(self, "Open a card image", self.m.st.value("card_dir", str(Path.home())), "Card images (*.bin *.BIN)")
        if f: self.open_file(f)
    def open_file(self, f):
        def done(c):
            self.card = c; self.stale = False; self._waves([([1, 127], f"{len(z.zones)} zone{'s' * (len(z.zones) != 1)}") for z in c.waves], f"{Path(f).name}: {len(c.waves)} waves, {len(c.samples)} sounds, {len(c.patches)} patches, board number {c.number or 'unknown'}, dated {c.date}."); self.m.targets.button(4).setEnabled(bool(c.waves))
            if c.waves: self.w.selectRow(0); self.play()
            odd = sum(s.mode not in (0, 2) for s in c.samples); self.m.say(f"Opened {Path(f).name}" + (f". {odd} sounds use loop types this preview plays only once" if odd else ""), WARN if odd else MINT)
        self.m.run(lambda j: reader.read(Path(f).read_bytes()), done, "Opening the card image", exclusive=True, fail=lambda e: self.m.error("That file could not be opened", e))

    # ---- preview
    def _waves(self, info=(), text=""):
        from .main import cell
        self.info = text; self.w.setRowCount(len(info))
        for r, (v, s) in enumerate(info): [self.w.setItem(r, k, cell(t)) for k, t in enumerate((f"{r + 1:03d}", self.card.waves[r].name, "All" if v == [1, 127] else f"{v[0]}-{v[1]}", s))]
        self._waves_label()
    def _waves_label(self):
        self.l_w2.setText("Choose Preview card to hear sounds decoded from the card image itself." if not self.card else "The project has changed since this preview. Build it again to hear the changes." if self.stale and not self.info else self.info or "Pick a wave and play the keyboard. This includes the synth's softer highs, as an approximation."); self.l_w2.setStyleSheet(f"color:{WARN if self.stale and self.card and not self.info else MUTED}")
    def _wave(self):
        if self.card and self.w.currentRow() >= 0: self.play()
    def play(self): self.m.targets.button(4).setChecked(True); self.m.audition()
    def zones(self):
        """For the audition job: (lo, hi, velocity, sound) from decoded card data."""
        from ..engine import Sound
        c, n = self.card, max(0, self.w.currentRow())
        if not c or n >= len(c.waves): return []
        out, made = [], {}
        for lo, hi, k in c.waves[n].zones:
            s = c.samples[k]
            if k not in made: x, l = reader.playback(c, s); made[k] = Sound.make(x[:, None].clip(-4, 4), c.rate or 32000, s.pitch, "forward" if l else "oneshot", *(l or (0, 0)), hold=not l)
            out.append((lo, hi, 1, 127, made[k]))
        return out


def scan(p, o, progress=lambda i, n: True):
    """Every sound that goes on the card, darkest first, with what half rate would save."""
    wide = {}
    for i in p.instruments.values():
        if i.on_card:
            for z in i.zones: wide[z.asset] = wide.get(z.asset, False) or i.stereo and not i.rhythm
    out = []
    for n, (k, st) in enumerate(wide.items()):
        if not progress(n, len(wide)): raise InterruptedError("Cancelled")
        a = p.assets[k]
        try: w = rendered(p, a, [], st)
        except (OSError, ValueError): w = None
        if not w: continue
        d = treble(w[1]); root = w[0].root if w[0].pitched else 60; ok, why = verdict(d, root); full = finish(a, o, w, False, []); small = finish(a, o, w, True, []) if ok else {}
        kb = lambda P_: sum(-(-len(q.x) // 32) * 32 for q in P_.values()) / 1024
        out.append(dict(id=k, name=a.name, on=a.half_rate, treble=d, ok=ok, why=why, kb=kb(full), saves=kb(full) - kb(small) if ok else 0.0, full=full, small=small))
    return sorted(out, key=lambda r: (not r["ok"], r["treble"]))


class SpaceDialog(QDialog):
    """Choose which dark sounds are stored at half rate. Bright ones are listed but cannot be ticked."""
    def __init__(self, page, rows):
        from .main import button, cell, label, row, table
        super().__init__(page); self.page, self.rows = page, rows; self.setWindowTitle("Save space with half rate"); self.resize(760, 560); V = QVBoxLayout(self); V.setSpacing(9); good = [r for r in rows if r["ok"]]
        V.addWidget(label(f"{len(good)} of {len(rows)} sounds are dark enough to store at half rate. They use half the space and keep their pitch. Everything above about 7 kHz is lost, so bright sounds stay at full rate.", None, True))
        self.t = table(["Half rate", "Sound", "Above 7 kHz", "Size", "Saves", "Advice"], 1); self.t.setSelectionMode(QAbstractItemView.SingleSelection); self.t.setAccessibleName("Sounds and half rate"); self.t.setRowCount(len(rows))
        for n, r in enumerate(rows):
            c = QTableWidgetItem(); c.setFlags((Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable) if r["ok"] or r["on"] else Qt.ItemIsSelectable | Qt.ItemIsEnabled)
            if r["ok"] or r["on"]: c.setCheckState(Qt.Checked if r["on"] else Qt.Unchecked)
            self.t.setItem(n, 0, c); col = TEXT if r["ok"] else MUTED
            for k, v in enumerate((r["name"], f"{r['treble']:.0f} dB" if r["treble"] > -90 else "None", f"{r['kb']:,.0f} KB", f"{r['saves']:,.0f} KB" if r["ok"] else "", r["why"]), 1): self.t.setItem(n, k, cell(v, col))
        self.t.itemChanged.connect(lambda _: self._sum()); self.t.itemSelectionChanged.connect(self._sel); V.addWidget(self.t, 1); self.sum = label("", None, True); V.addWidget(self.sum)
        self.b_full = button("Hear full rate", lambda: self.hear("full")); self.b_half = button("Hear half rate", lambda: self.hear("small")); self.b_all = button("Tick all good ones", self.tick); self.b_all.setEnabled(bool(good)); self.b_ok = button("Apply", self.apply, True); V.addLayout(row(self.b_full, self.b_half, self.b_all, QWidget(), self.b_ok, button("Cancel", self.reject)))
        self.finished.connect(lambda _: (page.m.engine.panic(), page.m.audition())); self._sum(); self.t.selectRow(0) if rows else None; self._sel()
    def ids(self): return [r["id"] for n, r in enumerate(self.rows) if self.t.item(n, 0).checkState() == Qt.Checked]
    def _sum(self): s = set(self.ids()); self.sum.setText(f"{len(s)} ticked, saving {sum(r['saves'] for r in self.rows if r['id'] in s):,.0f} KB." if s else "Nothing ticked.")
    def _sel(self): n = self.t.currentRow(); self.b_full.setEnabled(n >= 0); self.b_half.setEnabled(n >= 0 and bool(self.rows[n]["small"]))
    def tick(self):
        for n, r in enumerate(self.rows):
            if r["ok"]: self.t.item(n, 0).setCheckState(Qt.Checked)
    def hear(self, k):
        """Plays the sound's own note for two seconds, with the synth's playback filter."""
        import numpy as np
        from ..engine import Sound
        Q = self.rows[self.t.currentRow()][k]; e = self.page.m.engine; z = []; e.panic()
        for s, q in Q.items():
            x = reader.soften(q.x, q.loop); z.append((0, 127, 1, 127, Sound.make(x[:, None].clip(-4, 4), 32000, q.root + (1024 - q.fine) / 1024, "forward" if q.loop else "oneshot", *((q.loop[0], q.loop[1] + 1) if q.loop else (0, 0)), pan={"left": -1, "right": 1}.get(s, 0))))
        q = next(iter(Q.values())); note = q.root - 12 * q.half; e.set_zones(z); e.on(note, 100, "half"); QTimer.singleShot(2000, lambda: e.off(note, "half"))
    def apply(self): self.page.set_half(self.ids()); self.accept()
