"""Draws the app icon (original artwork: a wave above three piano keys)."""
import math, sys
from pathlib import Path
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen, QPolygonF
app = QGuiApplication(sys.argv); im = QImage(1024, 1024, QImage.Format_ARGB32); im.fill(Qt.transparent); p = QPainter(im); p.setRenderHint(QPainter.Antialiasing); p.setPen(Qt.NoPen)
p.setBrush(QColor("#1F252C")); p.drawRoundedRect(QRectF(32, 32, 960, 960), 190, 190)
for i in range(3): p.setBrush(QColor("#F1F3F5")); p.drawRoundedRect(QRectF(170 + i * 232, 560, 220, 300), 28, 28)
for i in range(2): p.setBrush(QColor("#345069")); p.drawRoundedRect(QRectF(321 + i * 232, 520, 150, 190), 24, 24)
p.setPen(QPen(QColor("#8DDAC4"), 48, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)); p.setBrush(Qt.NoBrush)
p.drawPolyline(QPolygonF([QPointF(180 + i * 6.64, 330 - 130 * math.sin(i / 100 * 4 * math.pi) * math.sin(math.pi * i / 100) ** .5) for i in range(101)])); p.end()
im.save(str(Path(__file__).parents[1] / "holley" / "assets" / "icon.png"))
