r"""The cherry blossom behind the cards of Hanami's window: when it moves, what it repaints, its
drawings, and the words over it - offscreen.

    %LOCALAPPDATA%\HanamiBuild\venv\Scripts\python.exe tests\test_blossom.py
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

WORK = Path(tempfile.mkdtemp(prefix='hanami-blossom-'))
os.environ.update(QT_QPA_PLATFORM='offscreen', HANAMI_SETTINGS=str(WORK / 'hanami.ini'),
                  HANAMI_FEEL_LOG=str(WORK / 'feel.log'), SUITE_MOTION='1')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

from PySide6.QtCore import QEventLoop, QPoint, QRect, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

qt = QApplication.instance() or QApplication([])

from hanami.ui import suitebloom, theme  # noqa: E402
from hanami.ui.launcher import LauncherWindow  # noqa: E402


def run(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class BlossomTest(unittest.TestCase):
    def setUp(self):
        self.battery, self.motion, self.used, self.front = False, True, True, True
        for owner, name, stand_in in ((suitebloom, 'on_battery', lambda: self.battery),
                                      (suitebloom, 'in_front', lambda window: self.front),
                                      (suitebloom.theme, 'motion_on', lambda: self.motion)):
            self.addCleanup(setattr, owner, name, getattr(owner, name))
            setattr(owner, name, stand_in)
        self.window = LauncherWindow()
        self.addCleanup(self.window.close)
        self.blossom = self.window.blossom
        # which window is in use, said here: offscreen, that is up to the platform
        self.window.isActiveWindow = lambda: self.used
        self.window.resize(760, 640)
        self.window.show()
        run(50)

    def moved(self, ms=500):
        before = self.blossom.at
        run(ms)
        return self.blossom.at != before

    def test_it_moves_while_the_window_is_in_use(self):
        self.assertTrue(self.blossom.moving())
        self.assertTrue(self.moved())

    def test_it_holds_still_while_another_window_is(self):
        self.used = False
        self.blossom._check()
        self.assertFalse(self.blossom._timer.isActive(), 'nothing runs')
        self.assertFalse(self.moved())
        self.used = True
        self.blossom._check()
        self.assertTrue(self.moved())

    def test_not_in_front(self):
        self.front = False
        run(250)
        self.assertFalse(self.blossom.moving())
        self.assertFalse(self.moved())

    def test_on_battery_it_waits_for_mains(self):
        self.battery = True
        run(250)
        self.assertFalse(self.blossom.moving())
        self.assertEqual(self.blossom._timer.interval(), suitebloom.WAIT_MS)
        self.assertFalse(self.moved())
        self.battery = False
        self.blossom._tick()                # the next look, without waiting for it
        self.assertTrue(self.moved())

    def test_animations_off_in_windows(self):
        self.motion = False
        run(250)
        self.assertFalse(self.blossom.moving())
        self.assertFalse(self.moved())

    def test_nothing_runs_in_the_tray(self):
        self.window.hide()
        run(50)
        self.assertFalse(self.blossom._timer.isActive())
        self.window.show()
        run(50)
        self.assertTrue(self.blossom.moving())

    def test_a_step_repaints_only_its_place(self):
        self.blossom._timer.stop()
        self.window.petals._timer.stop()
        asked = []
        self.window.update = lambda *rect: asked.append(rect)
        for _ in range(30):
            self.blossom.step()
        del self.window.update
        self.assertGreaterEqual(len(asked), 30)
        place = self.blossom.rect()
        self.assertTrue(all(rect == (place,) for rect in asked), asked[:3])
        self.assertLess(place.width() * place.height(), self.window.width() * self.window.height())

    def test_every_frame_decodes(self):
        drawings = self.blossom.drawings
        self.assertIn('loop', drawings.clips)
        for clip, (_, count) in drawings.clips.items():
            for at in range(count):
                for dark in (True, False):
                    image = drawings.image(clip, at, dark)
                    self.assertFalse(image.isNull(), (clip, at, dark))
                    self.assertEqual((image.width(), image.height()), (drawings.width, drawings.height))

    def test_the_loop_has_no_jump_at_its_seam(self):
        drawings = self.blossom.drawings
        count = drawings.clips['loop'][1]
        for dark in (True, False):
            frames = [bytes(drawings.image('loop', at, dark).constBits()) for at in range(count)]

            def apart(a, b):
                return sum(map(abs, map(int.__sub__, frames[a], frames[b]))) / len(frames[a])

            steps = [apart(at, at + 1) for at in range(count - 1)]
            self.assertLessEqual(apart(count - 1, 0), 1.25 * max(steps), dark)

    def test_it_dims_under_a_cards_description(self):
        self.blossom._timer.stop()
        self.assertTrue(any(card.about.isVisible() for card in self.window.cards.values()), 'cards in full')
        place = self.blossom.rect()
        over = []
        for card in self.window.cards.values():
            about = card.about
            if about.isVisible() and not about.visibleRegion().isEmpty():
                box = QRect(about.mapTo(self.window, QPoint(0, 0)), about.size())
                if box.intersects(place):
                    over.append(box)
        self.assertTrue(over, 'a description runs over the flower')
        self.blossom._find_words()
        words = suitebloom.words_over(self.window, place)
        self.assertTrue(any(found.intersects(box) for found in words for box in over), (words, over))

        def alpha():
            self.blossom._picture_key = None
            image = self.blossom._frame(place, self.window.devicePixelRatioF()).toImage()
            total = 0
            for box in over:
                box = box.intersected(place).translated(-place.topLeft())
                total += sum(image.pixelColor(x, y).alpha() for x in range(box.left(), box.right() + 1)
                             for y in range(box.top(), box.bottom() + 1))
            return total

        dimmed = alpha()
        self.blossom._words = ()
        self.assertLess(dimmed, 0.8 * alpha())

    def test_the_petals_paint_after_the_flower(self):
        drawn = []
        for owner, name in ((self.blossom, 'blossom'), (self.window.petals, 'petals')):
            real = owner.paint
            owner.paint = lambda *a, real=real, name=name: (drawn.append(name), real(*a))
        self.window.grab()
        self.assertEqual(drawn, ['blossom', 'petals'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
