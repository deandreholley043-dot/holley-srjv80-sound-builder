"""Colour and type tokens from the handoff document."""
import sys
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette

BG, PANEL, DEEP, SEL = "#1F252C", "#2A2F39", "#141921", "#345069"
PRIMARY, SECOND, LINE = "#3C6D83", "#425462", "#46525D"
TEXT, MUTED, MINT, ERR, WARN = "#F1F3F5", "#B5BEC8", "#8DDAC4", "#F09898", "#E9BC75"

QSS = f"""
* {{ font-size: 13px; color: {TEXT}; }}
QMainWindow, QDialog, QMessageBox {{ background: {BG}; }}
QWidget#page, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {BG}; }}
QLabel {{ background: transparent; }}
QLabel#title {{ font-size: 20px; font-weight: 600; }}
QLabel#h {{ font-size: 16px; font-weight: 600; }}
QLabel#name {{ font-size: 16px; font-weight: 600; color: {MINT}; }}
QLabel#muted {{ color: {MUTED}; }}
QFrame#card {{ background: {DEEP}; border-radius: 8px; }}
QFrame#line {{ background: {LINE}; max-height: 1px; min-height: 1px; }}
QListWidget#nav {{ background: transparent; border: none; outline: 0; }}
QListWidget#nav::item {{ background: {PANEL}; border-radius: 7px; padding: 11px 10px; margin: 0 0 8px 0; }}
QListWidget#nav::item:selected {{ background: {SEL}; }}
QListWidget#nav::item:focus {{ border: 2px solid {MINT}; }}
QPushButton {{ background: {SECOND}; border: 2px solid transparent; border-radius: 7px; padding: 6px 12px; min-height: 18px; }}
QPushButton:hover {{ background: #4D6170; }}
QPushButton:pressed {{ background: {SEL}; }}
QPushButton:focus {{ border-color: {MINT}; }}
QPushButton:checked {{ background: {SEL}; border-color: {PRIMARY}; }}
QPushButton:checked:focus {{ border-color: {MINT}; }}
QPushButton#primary {{ background: {PRIMARY}; }}
QPushButton#primary:hover {{ background: #477D95; }}
QPushButton:disabled, QPushButton#primary:disabled {{ background: {PANEL}; color: #7F8A95; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit {{ background: {PANEL}; border: 1px solid {LINE};
  border-radius: 6px; padding: 5px 7px; selection-background-color: {SEL}; min-height: 18px; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{ border: 1px solid {MINT}; }}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{ color: #7F8A95; }}
QComboBox QAbstractItemView {{ background: {PANEL}; selection-background-color: {SEL}; border: 1px solid {LINE}; outline: 0; }}
QTableWidget {{ background: {BG}; alternate-background-color: {BG}; border: none; gridline-color: transparent; outline: 0;
  selection-background-color: {SEL}; }}
QTableWidget::item {{ background: {PANEL}; padding: 0 8px; border-bottom: 4px solid {BG}; }}
QTableWidget::item:selected {{ background: {SEL}; }}
QTableWidget:focus {{ border: 1px solid {MINT}; border-radius: 4px; }}
QHeaderView, QHeaderView::section {{ background: {BG}; color: {MUTED}; border: none; padding: 5px 8px; }}
QTableCornerButton::section {{ background: {BG}; border: none; }}
QCheckBox {{ spacing: 7px; background: transparent; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid {MUTED}; border-radius: 4px; background: {PANEL}; }}
QCheckBox::indicator:checked {{ background: {MINT}; border-color: {MINT}; }}
QCheckBox::indicator:focus {{ border: 2px solid {MINT}; }}
QSlider::groove:horizontal {{ height: 4px; background: {LINE}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {PRIMARY}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 14px; margin: -6px 0; border-radius: 7px; background: {MUTED}; }}
QSlider::handle:horizontal:focus {{ background: {MINT}; }}
QScrollBar {{ background: transparent; }} QScrollBar:vertical {{ width: 11px; }} QScrollBar:horizontal {{ height: 11px; }}
QScrollBar::handle {{ background: {LINE}; border-radius: 5px; min-height: 28px; min-width: 28px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollArea {{ border: none; }}
QMenu {{ background: {PANEL}; border: 1px solid {LINE}; }} QMenu::item {{ padding: 6px 22px; }} QMenu::item:selected {{ background: {SEL}; }}
QMenu::item:disabled {{ color: #7F8A95; }}
QToolTip {{ background: {DEEP}; color: {TEXT}; border: 1px solid {LINE}; padding: 4px; }}
QSplitter::handle {{ background: {BG}; }}
QProgressBar {{ background: {PANEL}; border: none; border-radius: 4px; max-height: 8px; }} QProgressBar::chunk {{ background: {MINT}; border-radius: 4px; }}
"""


def _icons(folder):
    """Small arrows and a tick, drawn once at start-up (style sheets need files)."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QPainter, QPen, QPixmap, QPolygonF
    d = folder / "icons"; d.mkdir(exist_ok=True); out = {}
    for n, col, pts in (("up", MUTED, ((2, 7), (5, 4), (8, 7))), ("down", MUTED, ((2, 4), (5, 7), (8, 4))), ("tick", DEEP, ((2, 5), (4.3, 7.5), (8.2, 2.5)))):
        pm = QPixmap(40, 40); pm.fill(Qt.transparent); p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing); p.scale(4, 4)
        p.setPen(QPen(QColor(col), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)); p.drawPolyline(QPolygonF([QPointF(*q) for q in pts])); p.end()
        pm.save(str(d / f"{n}.png")); out[n] = (d / f"{n}.png").as_posix()
    return f"""
QAbstractSpinBox {{ padding-right: 22px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ subcontrol-origin: border; width: 20px; border: none; background: transparent; }}
QAbstractSpinBox::up-button {{ subcontrol-position: top right; }} QAbstractSpinBox::down-button {{ subcontrol-position: bottom right; }}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background: {SECOND}; border-radius: 4px; }}
QAbstractSpinBox::up-arrow {{ image: url("{out['up']}"); width: 10px; height: 10px; }}
QAbstractSpinBox::down-arrow {{ image: url("{out['down']}"); width: 10px; height: 10px; }}
QComboBox::drop-down {{ border: none; width: 24px; }} QComboBox::down-arrow {{ image: url("{out['down']}"); width: 11px; height: 11px; }}
QCheckBox::indicator:checked {{ image: url("{out['tick']}"); }}
QPushButton::menu-indicator {{ image: url("{out['down']}"); width: 10px; height: 10px; subcontrol-position: center right; right: 6px; }}
"""


def apply(app, folder):
    app.setStyle("Fusion")
    want = {"win32": ["Segoe UI"], "darwin": []}.get(sys.platform, ["Noto Sans", "Ubuntu", "DejaVu Sans"])
    have = set(QFontDatabase.families()); f = QFont(app.font())
    for n in want:
        if n in have: f.setFamily(n); break
    app.setFont(f); p = QPalette()
    for r, c in ((QPalette.Window, BG), (QPalette.Base, PANEL), (QPalette.Button, SECOND), (QPalette.Text, TEXT),
                 (QPalette.WindowText, TEXT), (QPalette.ButtonText, TEXT), (QPalette.Highlight, SEL),
                 (QPalette.HighlightedText, TEXT), (QPalette.PlaceholderText, "#8B96A1"), (QPalette.ToolTipBase, DEEP),
                 (QPalette.ToolTipText, TEXT)): p.setColor(r, QColor(c))
    app.setPalette(p); app.setStyleSheet(QSS + _icons(folder))
