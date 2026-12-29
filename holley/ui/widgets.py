"""Painted widgets: waveform, seam, spectrum, key map, piano."""
from __future__ import annotations
import math
import numpy as np
from PySide6.QtCore import Qt, Signal, QPointF, QRectF, QRect
from PySide6.QtGui import QPainter, QColor, QPen, QPolygonF, QPixmap, QFont
from PySide6.QtWidgets import QWidget, QSizePolicy
from .theme import *
from ..analysis import note_name

C = QColor


def _small(p, px=11):
    f = QFont(p.font()); f.setPixelSize(px); p.setFont(f)


class WaveView(QWidget):
    """Zoomable waveform with two draggable markers."""
    markers = Signal(int, int)       # after a drag ends
    dragging = Signal(int, int)

    def __init__(self):
        super().__init__(); self.x = None; self.rate = 44100; self.a = self.b = 0; self.mode = None
        self.v0, self.vn, self.cursor, self._drag, self._pix, self._peaks = 0, 1, -1, None, None, None
        self.message = "Select a sound in the library"; self.locked = False
        self.setMinimumHeight(170); self.setMouseTracking(True); self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("Waveform. Plus and minus zoom, left and right scroll.")
        self.setToolTip("Drag the markers. Scroll to zoom, Shift+scroll or arrow keys to move.")

    def set_audio(self, x, rate, keep=False):
        same = keep and self.x is not None and x is not None and len(x) == len(self.x)
        self.x, self.rate, self._pix = x, rate, None
        if x is not None:
            n = len(x) // 256 * 256; r = x[:n].reshape(-1, 256, x.shape[1])
            self._peaks = (r.min(1), r.max(1)) if n else None
        if not same: self.v0, self.vn, self.cursor = 0, max(1, 0 if x is None else len(x)), -1
        self.update()

    def set_markers(self, a, b, mode):    # mode: "loop", "trim" or None
        self.a, self.b, self.mode = a, b, mode; self.update()

    def set_cursor(self, c):
        if c != self.cursor: self.cursor = c; self.update()

    def zoom(self, k, at=None):
        if self.x is None: return
        at = self.v0 + self.vn / 2 if at is None else at; n = int(np.clip(self.vn * k, min(32, len(self.x)), len(self.x)))
        self.v0 = int(np.clip(at - (at - self.v0) * n / self.vn, 0, len(self.x) - n)); self.vn = n; self._pix = None; self.update()

    def scroll(self, d):
        if self.x is None: return
        self.v0 = int(np.clip(self.v0 + d * self.vn, 0, len(self.x) - self.vn)); self._pix = None; self.update()

    def show_range(self, a, b):
        n = max(32, int((b - a) * 1.25)); self.vn = min(n, len(self.x)); self.v0 = int(np.clip(a - (self.vn - b + a) / 2, 0, len(self.x) - self.vn))
        self._pix = None; self.update()

    def _px(self, f): return (f - self.v0) / self.vn * self.width()
    def _fr(self, px): return int(round(self.v0 + px / max(1, self.width()) * self.vn))

    def _draw(self):
        w, h = self.width(), self.height(); dpr = self.devicePixelRatioF()
        pm = QPixmap(int(w * dpr), int(h * dpr)); pm.setDevicePixelRatio(dpr); pm.fill(C(DEEP)); p = QPainter(pm); _small(p)
        top, bot = 4, 18; ch = min(2, self.x.shape[1]); lane = (h - top - bot) / ch
        step = 10 ** math.floor(math.log10(max(self.vn / self.rate, 1e-6))); span = self.vn / self.rate
        step = next(s for s in (step / 10, step / 5, step / 2, step, step * 2, step * 5) if span / s <= max(2, w / 90))
        t = math.ceil(self.v0 / self.rate / step) * step
        while t < (self.v0 + self.vn) / self.rate:
            px = self._px(t * self.rate); p.setPen(C(PANEL)); p.drawLine(QPointF(px, top), QPointF(px, h - bot)); p.setPen(C(MUTED))
            p.drawText(QPointF(px + 3, h - 5), f"{t * 1000:.4g} ms" if span < 1 else f"{t:.4g} s"); t += step
        for c in range(ch):
            mid = top + lane * (c + .5); amp = lane * .48; p.setPen(C(LINE)); p.drawLine(QPointF(0, mid), QPointF(w, mid))
            seg = self.x[self.v0:self.v0 + self.vn, c]; p.setPen(QPen(C("#7FB4CC"), 1))
            if self.vn / w < 2:
                p.setRenderHint(QPainter.Antialiasing); xs = np.arange(len(seg)) / self.vn * w
                p.drawPolyline(QPolygonF([QPointF(a, mid - b * amp) for a, b in zip(xs, np.clip(seg, -1, 1))]))
                p.setRenderHint(QPainter.Antialiasing, False)
            else:
                if self.vn / w > 512 and self._peaks:
                    i0, i1 = self.v0 // 256, (self.v0 + self.vn) // 256; lo, hi = (k[i0:i1, c] for k in self._peaks)
                else: lo = hi = seg
                e = np.unique((np.arange(w) * len(lo) / w).astype(int)); lo, hi = np.minimum.reduceat(lo, e), np.maximum.reduceat(hi, e)
                # stretch each column to touch its neighbour so the line has no gaps
                plo, phi = np.r_[lo[0], lo[:-1]], np.r_[hi[0], hi[:-1]]; lo, hi = np.minimum(lo, phi), np.maximum(hi, plo)
                k = w / len(e)
                for i, (a, b) in enumerate(zip(np.clip(lo, -1, 1), np.clip(hi, -1, 1))):
                    p.drawLine(QPointF(i * k, mid - a * amp + .5), QPointF(i * k, mid - b * amp - .5))
        p.end(); return pm

    def paintEvent(self, _):
        p = QPainter(self); r = self.rect()
        if self.x is None:
            p.fillRect(r, C(DEEP)); p.setPen(C(MUTED)); p.drawText(r, Qt.AlignCenter, self.message); return
        if self._pix is None or self._pix.deviceIndependentSize().toSize() != self.size(): self._pix = self._draw()
        p.drawPixmap(0, 0, self._pix); h = self.height()
        if self.mode:
            xa, xb = self._px(self.a), self._px(self.b)
            if self.mode == "loop": p.fillRect(QRectF(xa, 0, xb - xa, h - 18), C(141, 218, 196, 30))
            else: p.fillRect(QRectF(0, 0, xa, h - 18), C(20, 25, 33, 190)); p.fillRect(QRectF(xb, 0, self.width() - xb, h - 18), C(20, 25, 33, 190))
            col = C(MINT if self.mode == "loop" else WARN); _small(p)
            for q, s, right in ((xa, "Start", True), (xb, "End", False)):
                p.setPen(QPen(col, 1.5)); p.drawLine(QPointF(q, 0), QPointF(q, h - 18)); box = QRectF(q if right else q - 34, 0, 34, 15)
                p.fillRect(box, col); p.setPen(C(DEEP)); p.drawText(box, Qt.AlignCenter, s)
        if self.cursor >= 0: q = self._px(self.cursor); p.setPen(QPen(C(TEXT), 1)); p.drawLine(QPointF(q, 0), QPointF(q, h - 18))
        if self.hasFocus(): p.setPen(QPen(C(MINT), 1)); p.drawRect(r.adjusted(0, 0, -1, -1))

    def _hit(self, px):
        if not self.mode or self.locked: return None
        d = [(abs(px - self._px(self.a)), "a"), (abs(px - self._px(self.b)), "b")]
        k = min(d); return k[1] if k[0] < 12 else None

    def mousePressEvent(self, e):
        if self.x is not None and e.button() == Qt.LeftButton: self._drag = self._hit(e.position().x())

    def mouseMoveEvent(self, e):
        if self.x is None: return
        px = e.position().x()
        if self._drag:
            f = int(np.clip(self._fr(px), 0, len(self.x)))
            if self._drag == "a": self.a = min(f, self.b - 4)
            else: self.b = max(f, self.a + 4)
            self.a = max(0, self.a); self.dragging.emit(self.a, self.b); self.update()
        else: self.setCursor(Qt.SizeHorCursor if self._hit(px) else Qt.ArrowCursor)

    def mouseReleaseEvent(self, _):
        if self._drag: self._drag = None; self.markers.emit(self.a, self.b)

    def wheelEvent(self, e):
        d = e.angleDelta().y() or e.angleDelta().x()
        if e.modifiers() & Qt.ShiftModifier or e.angleDelta().x(): self.scroll(-d / 1200)
        else: self.zoom(.8 ** (d / 120), self._fr(e.position().x()))
        e.accept()

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Plus, Qt.Key_Equal): self.zoom(.6)
        elif k == Qt.Key_Minus: self.zoom(1.6)
        elif k == Qt.Key_Left: self.scroll(-.2)
        elif k == Qt.Key_Right: self.scroll(.2)
        else: super().keyPressEvent(e)


class SeamView(QWidget):
    """The join itself: the last moments before the loop end, then the loop start."""
    def __init__(self): super().__init__(); self.d = None; self.setMinimumHeight(110); self.setAccessibleName("Loop seam close-up")

    def set(self, x, s, e, period):
        self.d = None
        if x is not None and 0 <= s < e <= len(x):
            n = int(min(e - s, max(40, 1.5 * period if period else 200))); m = x.mean(1)
            self.d = (m[e - n:e].copy(), m[s:s + n].copy())
        self.update()

    def paintEvent(self, _):
        p = QPainter(self); w, h = self.width(), self.height(); p.fillRect(self.rect(), C(DEEP)); _small(p); p.setPen(C(MUTED))
        if not self.d: p.drawText(self.rect(), Qt.AlignCenter, "Set a loop to see its seam"); return
        a, b = self.d; pk = max(np.abs(a).max(), np.abs(b).max(), 1e-6); y = np.concatenate([a, b]) / pk; n = len(y)
        p.setPen(C(LINE)); p.drawLine(0, h // 2, w, h // 2); p.setRenderHint(QPainter.Antialiasing)
        pts = [QPointF(i / (n - 1) * w, h / 2 - v * h * .36) for i, v in enumerate(y)]; k = len(a)
        p.setPen(QPen(C("#7FB4CC"), 1.6)); p.drawPolyline(QPolygonF(pts[:k])); p.setPen(QPen(C(MINT), 1.6)); p.drawPolyline(QPolygonF(pts[k - 1:]))
        p.setPen(QPen(C(MUTED), 1, Qt.DashLine)); p.drawLine(QPointF(w / 2, 0), QPointF(w / 2, h))
        p.setPen(C(MUTED)); p.drawText(8, 14, "Loop end"); p.drawText(QRectF(0, 2, w - 8, 16), Qt.AlignRight, "Back to loop start")


class SpectrumView(QWidget):
    def __init__(self): super().__init__(); self.curves = []; self.setMinimumHeight(110); self.setAccessibleName("Frequency spectrum")
    def set(self, curves): self.curves = curves; self.update()      # [(label, colour, freqs, dB)]

    def paintEvent(self, _):
        p = QPainter(self); w, h = self.width(), self.height(); p.fillRect(self.rect(), C(DEEP)); _small(p); lo, hi = 20, 22000
        X = lambda f: (np.log(np.maximum(f, 1)) - math.log(lo)) / math.log(hi / lo) * w; Y = lambda d: np.clip(-d / 110, 0, 1) * (h - 18)
        for f, t in ((50, "50"), (100, "100"), (500, "500"), (1000, "1k"), (5000, "5k"), (10000, "10k")):
            q = float(X(np.array(f))); p.setPen(C(PANEL)); p.drawLine(QPointF(q, 0), QPointF(q, h - 16)); p.setPen(C(MUTED)); p.drawText(QPointF(q + 3, h - 4), t)
        p.setRenderHint(QPainter.Antialiasing); right = w - 8
        for label, col, f, d in reversed(self.curves):
            k = (f >= lo) & (f <= hi); xs, ys = X(f[k]), Y(d[k]); b = np.round(xs * 1.0).astype(int)
            if not len(b): continue
            e = np.flatnonzero(np.r_[True, np.diff(b) > 0]); p.setPen(QPen(C(col), 1.4))
            p.drawPolyline(QPolygonF([QPointF(a, c) for a, c in zip(xs[e], np.minimum.reduceat(ys, e))]))
            r = QRectF(0, 2, right, 16); p.drawText(r, Qt.AlignRight, label); right -= p.fontMetrics().horizontalAdvance(label) + 14


class MapView(QWidget):
    """Zones over keys (across) and velocity (up)."""
    picked = Signal(int)
    COL = ["#3C6D83", "#5B7F6E", "#7A6A8E", "#8A7350", "#4F6FA0", "#7F5A66"]

    def __init__(self): super().__init__(); self.z = []; self.sel = -1; self.kit = False; self.setMinimumHeight(110); self.setAccessibleName("Key map")
    def set(self, zones, sel): self.z, self.sel = zones, sel; self.update()   # (lo, hi, lovel, hivel, root, label)

    def _scale(self): a, b = (min([35] + [z[0] for z in self.z]), max([88] + [z[1] for z in self.z])) if self.kit else (0, 127); return a, self.width() / (b - a + 1)
    def _rect(self, z):
        a, w = self._scale(); h = self.height() - 16; return QRectF((z[0] - a) * w, h - z[3] / 127 * h, (z[1] - z[0] + 1) * w, (z[3] - z[2] + 1) / 127 * h)

    def paintEvent(self, _):
        p = QPainter(self); p.fillRect(self.rect(), C(DEEP)); _small(p); a, w = self._scale(); h = self.height() - 16
        for o in range(-(-a // 12) * 12, 128, 12): p.setPen(C(PANEL)); p.drawLine(QPointF((o - a) * w, 0), QPointF((o - a) * w, h)); p.setPen(C(MUTED)); p.drawText(QPointF((o - a) * w + 2, self.height() - 4), note_name(o))
        for i, z in enumerate(self.z):
            r = self._rect(z).adjusted(.5, .5, -.5, -.5); c = C(self.COL[i % 6]); c.setAlpha(210); p.fillRect(r, c)
            p.setPen(QPen(C(MINT if i == self.sel else DEEP), 2 if i == self.sel else 1)); p.drawRect(r)
            if self.kit: p.save(); p.setClipRect(r); p.translate(r.x() + w / 2 + 4, r.bottom() - 5); p.rotate(-90); p.setPen(C(TEXT)); p.drawText(QPointF(0, 0), z[5]); p.restore(); continue
            if z[0] <= z[4] <= z[1]: p.fillRect(QRectF(z[4] * w, r.bottom() - 5, max(2, w), 5), C(TEXT))
            p.setPen(C(TEXT)); p.drawText(r.adjusted(4, 2, -2, -2), Qt.AlignLeft | Qt.AlignTop, z[5])

    def mousePressEvent(self, e):
        for i in reversed(range(len(self.z))):
            if self._rect(self.z[i]).contains(e.position()): self.picked.emit(i); return


BLACK = {1, 3, 6, 8, 10}


class Piano(QWidget):
    """MIDI 0-127. Mouse, touch, or focus it and use arrows + Space."""
    note_on = Signal(int); note_off = Signal(int)

    def __init__(self):
        super().__init__(); self.first = 36; self.down = {}; self.root = None; self.zones = None; self._mouse = None; self.focus_note = 60
        self.setFixedHeight(104); self.setFocusPolicy(Qt.StrongFocus); self.setMinimumWidth(300); self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName("Piano keyboard. Arrow keys choose a note, Space plays it."); self.setAttribute(Qt.WA_AcceptTouchEvents, False)

    @property
    def KW(self): return 22
    def _white(self, n): return sum(1 for k in range(self.first, n) if k % 12 not in BLACK)
    def count(self): return self.width() // self.KW + 1

    def shift(self, octs):
        self.first = int(np.clip(self.first + 12 * octs, 0, 120)); 
        while self.first > 0 and self._white(128) * self.KW < self.width(): self.first -= 12
        self.first = max(0, self.first); self.update()

    def reveal(self, n):
        while n < self.first: self.first -= 12
        while self.first < 108 and self._white(n + 1) * self.KW > self.width(): self.first += 12
        self.first = max(0, self.first); self.update()

    def rect_of(self, n):
        x = self._white(n) * self.KW
        return QRectF(x - 7, 0, 14, 62) if n % 12 in BLACK else QRectF(x, 0, self.KW, self.height())

    def at(self, pt):
        if not self.rect().contains(pt.toPoint()): return None
        R = range(self.first, min(128, self.first + self.width() // 12 + 14))
        for n in R:
            if n % 12 in BLACK and self.rect_of(n).contains(pt): return n
        return next((n for n in R if n % 12 not in BLACK and self.rect_of(n).contains(pt)), None)

    def hold(self, n, src, on):
        s = self.down.setdefault(n, set()); (s.add if on else s.discard)(src); self.update()

    def clear(self, src=None):
        for s in self.down.values(): s.clear() if src is None else s.discard(src)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self); p.fillRect(self.rect(), C(DEEP)); _small(p, 10); notes = []
        n = self.first
        while n < 128 and self.rect_of(n).left() < self.width(): notes.append(n); n += 1
        for black in (False, True):
            for n in notes:
                if (n % 12 in BLACK) != black: continue
                r = self.rect_of(n); active = self.zones is None or n in self.zones
                col = (("#20262D" if active else "#4A5158") if black else ("#E8ECEF" if active else "#8D969E"))
                if self.down.get(n): col = MINT
                p.setPen(C(DEEP)); p.setBrush(C(col)); p.drawRoundedRect(r.adjusted(.5, -4, -.5, -1), 3, 3)
                if n == self.root: p.setRenderHint(QPainter.Antialiasing); p.setBrush(C(PRIMARY)); p.setPen(Qt.NoPen); p.drawEllipse(QPointF(r.center().x(), r.bottom() - (10 if black else 26)), 4.5, 4.5); p.setRenderHint(QPainter.Antialiasing, False)
                if n % 12 == 0: p.setPen(C(DEEP)); p.drawText(r.adjusted(0, 0, 0, -5), Qt.AlignHCenter | Qt.AlignBottom, note_name(n))
                if self.hasFocus() and n == self.focus_note: p.setBrush(Qt.NoBrush); p.setPen(QPen(C(PRIMARY), 2)); p.drawRect(r.adjusted(2, 2, -2, -3))

    def _to(self, n):
        if n == self._mouse: return
        if self._mouse is not None: self.hold(self._mouse, "mouse", False); self.note_off.emit(self._mouse)
        self._mouse = n
        if n is not None: self.hold(n, "mouse", True); self.note_on.emit(n)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton: self._to(self.at(e.position()))
    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton: self._to(self.at(e.position()))
    def mouseReleaseEvent(self, e): self._to(None)
    def hideEvent(self, e): self._to(None); super().hideEvent(e)
    def wheelEvent(self, e): self.shift(-1 if (e.angleDelta().y() or e.angleDelta().x()) > 0 else 1)
    def resizeEvent(self, e): self.shift(0)
    def focusOutEvent(self, e): self._to(None); super().focusOutEvent(e)

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Left, Qt.Key_Right): self.focus_note = int(np.clip(self.focus_note + (1 if k == Qt.Key_Right else -1), 0, 127)); self.reveal(self.focus_note)
        elif k in (Qt.Key_Up, Qt.Key_Down): self.focus_note = int(np.clip(self.focus_note + (12 if k == Qt.Key_Up else -12), 0, 127)); self.reveal(self.focus_note)
        elif k == Qt.Key_Space:
            if not e.isAutoRepeat(): self._to(self.focus_note)
        else: super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat(): self._to(None)
        else: super().keyReleaseEvent(e)
