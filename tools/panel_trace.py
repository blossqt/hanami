"""Temporary: run Hanami from source, logging each edge panel opening frame by frame (not for merging).
python tools/panel_trace.py <log file>"""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'app'))
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from hanami.ui import panel  # noqa: E402
from hanami.ui import suitetheme as st  # noqa: E402

LOG = open(sys.argv[1], 'a')
sys.argv = sys.argv[:1]
opened = [0]


def frame(p, n, t0, k):
    g = p.frameGeometry()
    scr = QGuiApplication.screenAt(g.center()) or QGuiApplication.primaryScreen()
    a = scr.geometry()
    shot = scr.grabWindow(0, g.x() - a.x(), g.y() - a.y(), g.width(), g.height()).toImage()
    d = shot.devicePixelRatio()
    vals = [shot.pixelColor(round((3 + i) * d), round((40 + j) * d)) for i in range(6) for j in range(0, 60, 4)]
    glass = [round(sum(getattr(c, ch)() for c in vals) / max(1, len(vals))) for ch in ('red', 'green', 'blue')]
    lens = getattr(p, '_suite_lens', None)
    rec = dict(open=n, k=k, t=round(time.monotonic() - t0, 3), glass=glass, opacity=round(p.windowOpacity(), 3),
               visible=p.isVisible(), size=[p.width(), p.height()], pos=[g.x(), g.y()],
               tone=[round(v, 3) for v in (getattr(p, '_suite_tone', None) or [])], tint=st._frost_tint(p),
               shot=getattr(p, '_suite_shot', None) is not None, lens=lens is not None and not lens.isNull(),
               gliding=getattr(p, '_suite_gliding', False), live=st._live(p), quiet=st.quiet_now(),
               glass_on=st.glass_on(), look=st.look(), dark=st.is_dark(), clear=st.glass_clear(),
               fold=p.fold.isVisible(), screens=p.screens.isVisible())
    print(json.dumps(rec), file=LOG, flush=True)


original = panel.EdgePanel.slide_out


def slide_out(self, screen):
    opened[0] += 1
    n, t0 = opened[0], time.monotonic()
    frame(self, n, t0, -1)
    original(self, screen)
    for k, ms in enumerate([0, 30, 60, 100, 150, 200, 280, 380, 500, 650, 800, 1000, 1250, 1500, 1800, 2200, 2700]):
        QTimer.singleShot(ms, lambda k=k: frame(self, n, t0, k))


panel.EdgePanel.slide_out = slide_out
os.environ.setdefault('HANAMI_TRACE', '1')
from hanami.app import main  # noqa: E402

sys.exit(main())
