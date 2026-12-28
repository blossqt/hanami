r"""The petals behind the cards of Hanami's window: when they fall, and what they repaint - offscreen.

    %LOCALAPPDATA%\HanamiBuild\venv\Scripts\python.exe tests\test_petals.py
"""

import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

WORK = Path(tempfile.mkdtemp(prefix='hanami-petals-'))
os.environ.update(QT_QPA_PLATFORM='offscreen', HANAMI_SETTINGS=str(WORK / 'hanami.ini'),
                  HANAMI_FEEL_LOG=str(WORK / 'feel.log'), SUITE_MOTION='1')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

from PySide6.QtCore import QEventLoop, QPoint, QPointF, QRect, QTimer  # noqa: E402
from PySide6.QtGui import QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

qt = QApplication.instance() or QApplication([])

from hanami.ui import petals, suitetheme, theme  # noqa: E402
from hanami.ui.launcher import LauncherWindow  # noqa: E402

IN_FRONT = petals.win32.in_front    # the real one, stood in for below


def run(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class PetalsTest(unittest.TestCase):
    def setUp(self):
        self.battery, self.motion, self.used, self.front = False, True, True, True
        for owner, name, stand_in in ((petals.win32, 'on_battery', lambda: self.battery),
                                      (petals.win32, 'in_front', lambda hwnd: self.front),
                                      (theme, 'motion_on', lambda: self.motion)):
            self.addCleanup(setattr, owner, name, getattr(owner, name))
            setattr(owner, name, stand_in)
        self.window = LauncherWindow()
        self.addCleanup(self.window.close)
        self.petals = self.window.petals
        shown = self.petals._in_use
        # which window is in use, said here: offscreen, that is up to the platform
        self.window.isActiveWindow = lambda: self.used
        self.assertFalse(shown(), 'not shown yet')
        self.window.resize(760, 560)
        self.window.show()
        run(50)

    def places(self):
        return [p.shown for p in self.petals._petals]

    def moved(self, ms=500):
        before = self.places()
        run(ms)
        return self.places() != before

    def test_they_fall_while_the_window_is_in_use(self):
        self.assertTrue(self.petals.falling())
        self.assertTrue(self.moved())

    def test_they_hang_still_while_another_window_is(self):
        self.used = False
        self.petals._check()
        self.assertFalse(self.petals._timer.isActive(), 'nothing runs')
        self.assertFalse(self.moved())
        self.assertTrue(all(self.places()), 'and they are still there')
        self.used = True
        self.petals._check()
        self.assertTrue(self.moved())

    def test_nothing_runs_in_the_tray(self):
        self.window.hide()
        run(50)
        self.assertFalse(self.petals._timer.isActive())
        self.window.show()
        run(50)
        self.assertTrue(self.petals.falling())

    def test_on_battery_they_wait_for_mains(self):
        self.battery = True
        run(250)
        self.assertFalse(self.petals.falling())
        self.assertEqual(self.petals._timer.interval(), petals.WAIT_MS)
        self.assertFalse(self.moved())
        self.battery = False
        self.petals._tick()                 # the next look, without waiting for it
        self.assertTrue(self.petals.falling())
        self.assertTrue(self.moved())

    def test_active_to_qt_but_not_in_front(self):
        """Opened without the focus, Qt still had the window as active (seen on Windows)."""
        self.front = False
        run(250)
        self.assertFalse(self.petals.falling())
        self.assertFalse(self.moved())
        self.front = True
        self.petals._tick()
        self.assertTrue(self.moved())

    def test_animations_off_in_windows(self):
        self.motion = False
        run(250)
        self.assertFalse(self.moved())

    def test_a_long_pause_is_no_leap(self):
        petal = self.petals._petals[0]
        petal.down = 10.0
        before, self.petals._last = petal.down, time.perf_counter() - 60
        self.petals._tick()
        self.assertLess(petal.down - before, petal.speed * 0.3)

    def _one_petal(self, at):
        self.petals._timer.stop()
        petal = self.petals._petals[0]
        self.petals._petals = [petal]
        petal.pose = lambda age: (0, 0, 0, 0)
        petal.across = (at.x() + petals._ROOM) / (self.window.width() + 2 * petals._ROOM)
        petal.down = at.y() + petals._ROOM
        self.petals.place()
        return petal

    def test_an_invisible_petal_repaints_only_as_it_leaves(self):
        petal = self._one_petal(QPoint(150, 40))
        before = petal.box
        with mock.patch.object(self.window, 'update') as update:
            petal.down = 0
            self.petals.place(repaint=True)
            update.assert_called_once_with(before)
            update.reset_mock()
            for y in (1, 2, self.window.height() + petals._ROOM, self.window.height() + petals._ROOM + 1):
                petal.down = y
                self.petals.place(repaint=True)
                self.assertTrue(petal.box.isEmpty())
            update.assert_not_called()

    def test_cached_art_repaints_only_the_ink_at_fractional_scales(self):
        petal = self._one_petal(QPoint(150, 40))
        for ratio in (1.0, 1.25, 1.5, 2.0):
            self.window.devicePixelRatioF = lambda: ratio
            self.petals.place()
            self.window.grab()
            self.petals.place()
            x, y, drawing, _ = petal.shown
            picture = self.petals._art[drawing]
            self.assertLess(petal.box.width(), petals._BOX)
            for opacity in (1, 1 / 16):          # fully visible, then the last step of the fade
                images = []
                for clipped in (False, True):
                    image = QImage(360, 160, QImage.Format_ARGB32_Premultiplied)
                    image.setDevicePixelRatio(ratio)
                    image.fill(0)
                    painter = QPainter(image)
                    if clipped:
                        painter.setClipRect(petal.box)
                    painter.setOpacity(opacity)
                    painter.drawPixmap(QPointF(x / ratio, y / ratio), picture)
                    painter.end()
                    images.append(image)
                self.assertTrue(any(images[0].constBits()))
                self.assertEqual(images[0], images[1], (ratio, opacity))

    def test_only_opaque_cards_can_hide_a_repaint(self):
        self.window.library()                   # the cards are on this page
        QApplication.processEvents()
        self.window.morph.finish()
        card = next(c for c in self.window.cards.values() if c.isVisible())
        petal = self._one_petal(card.mapTo(self.window, card.rect().center()))
        with mock.patch.object(self.window, 'update') as update, \
                mock.patch.object(theme, 'glass_on', return_value=False) as glass:
            petal.down += 2
            self.petals.place(repaint=True)
            update.assert_not_called()
            glass.return_value = True
            petal.down += 2
            self.petals.place(repaint=True)
            update.assert_called_once()
            glass.return_value = False
            with mock.patch.object(self.window.morph, 'isVisible', return_value=True):
                self.assertEqual(self.petals._covered(), [])

    def test_a_step_repaints_little(self):
        """Only where petals were and are, not the window: that is what keeps them cheap."""
        self.petals._timer.stop()
        self.petals.place()
        most = 0
        for _ in range(100):
            asked = []
            self.window.update = lambda rect: asked.append(rect)
            self.petals.step(0.05)
            self.petals.place(repaint=True)
            del self.window.update
            most = max(most, sum(r.width() * r.height() for r in asked))
        self.assertGreater(most, 0)
        self.assertLess(most, 0.05 * self.window.width() * self.window.height())

    def test_none_appears_or_vanishes_in_sight(self):
        """However long they fall, each moves on by a little, or is out of sight when it is moved
        (the user: "it should loop seamlessly")."""
        self.petals._timer.stop()
        window, side = self.window.rect(), petals._BOX + 4
        self.petals.place()
        ratio = self.petals._ratio
        came_back = 0
        for _ in range(4000):                                   # 200 s of it
            before = self.places()
            self.petals.step(0.05)
            self.petals.place()
            for old, new in zip(before, self.places()):
                if abs(new[0] - old[0]) > 9 * ratio or abs(new[1] - old[1]) > 4 * ratio:
                    came_back += 1
                    for x, y, _, opacity in (old, new):
                        box = QRect(int(x / ratio), int(y / ratio), side, side)
                        self.assertFalse(opacity and window.intersects(box), (old, new))
                elif window.intersects(QRect(int(new[0] / ratio), int(new[1] / ratio), side, side)):
                    self.assertLess(abs(new[3] - old[3]), 0.13, 'no blink')
        self.assertGreater(came_back, petals.COUNT)

    def test_petals_come_in_every_shape_and_way_of_turning(self):
        self.assertEqual({p.shape for p in self.petals._petals}, set(petals._SHAPES))
        self.assertEqual({p.way for p in self.petals._petals}, {'tumble', 'spin', 'glide', 'flutter'})
        self.petals._timer.stop()
        seen = {i: set() for i in range(petals.COUNT)}
        for _ in range(400):
            self.petals.step(0.05)
            self.petals.place()
            for i, place in enumerate(self.places()):
                seen[i].add(place[2])
        self.assertGreater(min(len(drawings) for drawings in seen.values()), 4)

    def test_a_drawing_keeps_within_its_box(self):
        for ratio in (1.0, 1.25, 1.5, 2.0):
            for shape in petals._SHAPES:
                for lean in range(petals._LEANS):
                    art = petals._drawn(shape, 0, lean, 'petal', petals._DARK, ratio).toImage()
                    last = art.width() - 1
                    for i in range(art.width()):
                        for x, y in ((i, 0), (i, last), (0, i), (last, i)):
                            self.assertEqual(art.pixelColor(x, y).alpha(), 0, (ratio, shape, lean, 'cut off'))

    def test_they_stay_spread_when_the_window_grows(self):
        self.window.resize(1200, 1100)
        run(50)
        lowest = max(y for _, y, _, _ in self.places()) / self.window.devicePixelRatioF()
        self.assertGreater(lowest, 800)

    def test_hanging_still_they_follow_a_change_of_scale(self):
        """Dragged to a screen of another scale on battery: still spread over the window."""
        self.battery = True
        run(250)
        self.window.devicePixelRatioF = lambda: 1.5
        self.window.grab()
        across = [x / 1.5 for x, _, _, _ in self.places()]
        down = [y / 1.5 for _, y, _, _ in self.places()]
        self.assertEqual(self.petals._ratio, 1.5)
        self.assertGreater(max(down), 400)
        self.assertGreater(max(across), 300)

    def test_battery_is_read(self):
        self.assertIsInstance(petals.win32.on_battery(), bool)

    def test_a_window_that_is_not_there_is_not_in_front(self):
        self.assertFalse(IN_FRONT(1))

    def test_on_glass_home_is_see_through(self):
        """The flower shows through the pinned apps, the search box and the plain buttons."""
        with mock.patch.object(theme, 'glass_on', lambda: True), \
                mock.patch.object(suitetheme, 'glass_on', lambda: True):
            for dark in (False, True):
                with mock.patch.object(theme, 'is_dark', lambda: dark), \
                        mock.patch.object(suitetheme, 'is_dark', lambda: dark):
                    sheet = self.window._style()
                for part in ('QLineEdit#search', 'QPushButton#favorite', 'QPushButton'):
                    fills = re.findall(re.escape(part) + r' \{\s*background: (?:rgba\([^)]*,\s*(\d+)\)|#(\w\w)\w{6};)', sheet)
                    self.assertTrue(fills, (part, dark))
                    alpha = int(fills[-1][0] or str(int(fills[-1][1], 16)))
                    self.assertLess(alpha, 128, (part, dark))
        self.assertEqual(theme.glass_buttons(), '')


if __name__ == '__main__':
    unittest.main(verbosity=2)
