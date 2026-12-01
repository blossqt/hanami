"""Temporary: four numbered openings of a test edge panel, each with one thing changed, for H to watch."""
import ctypes
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'app'))
from PySide6.QtCore import QRect, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QFont, QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

app = QApplication(sys.argv[:1])
from hanami.ui import icons, panel, theme  # noqa: E402
from hanami.ui import suitetheme as st  # noqa: E402

theme.install(app)
p = panel.EdgePanel()
icon = icons.render_app_icon(48)
p.show_apps([('Keytap', icon, True), ('Grabbit', icon, False), ('Dropshift', icon, True)])
panel.pointer = lambda: p.frameGeometry().center() if p.isVisible() else QGuiApplication.primaryScreen().geometry().center()
p.set_edge('right')
home = panel.home_screen('right')
apply_glass, motion = st._apply_glass, panel.theme.motion_on


def variant(n):
    st._apply_glass = apply_glass
    panel.theme.motion_on = motion
    if n == 2:                                   # no Windows (DWM) glass settings on the panel
        st._apply_glass = lambda w: None if w is p else apply_glass(w)
    elif n == 3:                                 # Windows' own show/hide animation off
        ctypes.windll.dwmapi.DwmSetWindowAttribute(int(p.winId()), 3, ctypes.byref(ctypes.c_int(1)), 4)
    elif n == 4:                                 # no slide or fade: just appears
        panel.theme.motion_on = lambda: False


back = QLabel()
back.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
back.setStyleSheet('background: white; color: black')
back.setFont(QFont('Segoe UI', 120, QFont.Bold))
back.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
back.setIndent(30)
back.setGeometry(QRect(home.right() - 520, home.top() + 60, 520, home.height() - 120))


def run(n=1):
    if n > 4:
        back.close()
        p.set_edge('')
        QTimer.singleShot(500, app.quit)
        return
    back.setText(str(n))
    back.show()
    variant(n)
    QTimer.singleShot(1500, lambda: p.slide_out(home))
    QTimer.singleShot(5500, p.slide_away)
    QTimer.singleShot(7000, lambda: run(n + 1))


QTimer.singleShot(1000, run)
app.exec()
