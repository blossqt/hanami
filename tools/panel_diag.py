"""Temporary: watch the edge panel come out, frame by frame (not for merging)."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'app'))
from PySide6.QtCore import QRect, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

app = QApplication(sys.argv[:1])
from hanami.ui import icons, panel, theme  # noqa: E402
from hanami.ui import suitetheme as st  # noqa: E402

theme.install(app)
out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
log = open(out / 'log.jsonl', 'w')
print('screens', [(s.name(), s.geometry().getRect(), s.devicePixelRatio(), panel.native(s).getRect())
                  for s in QGuiApplication.screens()], file=log, flush=True)
print('glass_on', st.glass_on(), 'look', st.look(), 'motion', st.motion_on(), 'dark', st.is_dark(), file=log, flush=True)

p = panel.EdgePanel()
icon = icons.render_app_icon(48)
p.show_apps([('Keytap', icon, True), ('Grabbit', icon, False), ('Dropshift', icon, True)])
backs = []
runs = []
for colour in ('white', '#202024', 'white'):
    for how in ('dwell', 'click'):
        runs.append(('right', how, colour))
panel.pointer = lambda: p.frameGeometry().center() if p.isVisible() else QGuiApplication.primaryScreen().geometry().center()


def frame(tag, t0, k):
    g = p.frameGeometry()
    scr = QGuiApplication.screenAt(g.center()) or QGuiApplication.primaryScreen()
    a = scr.geometry()
    area = g.adjusted(-20, -20, 20, 20).intersected(a)
    shot = scr.grabWindow(0, area.x() - a.x(), area.y() - a.y(), area.width(), area.height())
    img = shot.toImage()
    d = shot.devicePixelRatio()
    cx = round((g.x() + 3 - area.x()) * d)
    vals = [img.pixelColor(cx + i, round((g.y() + 40 - area.y()) * d) + j) for i in range(0, 6) for j in range(0, 60, 4)]
    glass = [round(sum(c.red() for c in vals) / len(vals)), round(sum(c.green() for c in vals) / len(vals)), round(sum(c.blue() for c in vals) / len(vals))]
    rec = dict(glass=glass, around=getattr(p, '_suite_around', None) is not None, tag=tag, k=k, t=round(time.monotonic() - t0, 3), geo=g.getRect(), opacity=p.windowOpacity(),
               screen=scr.name(), wscreen=p.screen().name(), dpr=p.devicePixelRatioF(),
               tone=getattr(p, '_suite_tone', None), tint=st._frost_tint(p),
               shot=getattr(p, '_suite_shot', None) is not None, gliding=getattr(p, '_suite_gliding', False),
               live=st._live(p), hint=p.sizeHint().height(), dots=p.dots.geometry().getRect(),
               mic=p.mic.geometry().getRect(), fold=p.fold.geometry().getRect(), visible=p.isVisible())
    print(json.dumps(rec), file=log, flush=True)


def run(i=0):
    if i >= len(runs):
        app.quit()
        return
    edge, how, colour = runs[i]
    tag = f'{i}_{how}_{colour.strip("#")}'
    p.set_edge(edge)
    home = panel.home_screen(edge)
    print('run', tag, 'home', home.getRect() if home else None, file=log, flush=True)
    if home is None:
        QTimer.singleShot(10, lambda: run(i + 1))
        return
    back = QWidget(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
    back.setStyleSheet(f'background: {colour}')
    x = home.right() - 420 if edge == 'right' else home.left()
    back.setGeometry(QRect(x, home.top() + 60, 420, home.height() - 120))
    back.show()
    backs.append(back)

    def go():
        t0 = time.monotonic()
        if how.startswith('dwell'):
            p._prepare(home)
            QTimer.singleShot(150, lambda: p.slide_out(home))
        else:
            p.slide_out(home)
        for k, ms in enumerate([0, 80, 160, 240, 320, 450, 600, 800, 1000, 1300, 1600, 2000, 2500, 3000, 3500]):
            QTimer.singleShot(ms + (150 if how.startswith('dwell') else 0), lambda k=k: frame(tag, t0, k))

        def done():
            p.slide_away()
            QTimer.singleShot(400, lambda: (back.close(), QTimer.singleShot(600, lambda: run(i + 1))))
        QTimer.singleShot(3800, done)
    QTimer.singleShot(1200, go)


QTimer.singleShot(1500, run)
app.exec()
log.close()
