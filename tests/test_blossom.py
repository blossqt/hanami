r"""The cherry blossom behind the cards of Hanami's window: when it moves, what it repaints, its
drawings, and where it lies - offscreen.

    %LOCALAPPDATA%\HanamiBuild\venv\Scripts\python.exe tests\test_blossom.py
"""

import os
import sys
import tempfile
import unittest
import weakref
from pathlib import Path

WORK = Path(tempfile.mkdtemp(prefix='hanami-blossom-'))
os.environ.update(QT_QPA_PLATFORM='offscreen', HANAMI_SETTINGS=str(WORK / 'hanami.ini'),
                  HANAMI_FEEL_LOG=str(WORK / 'feel.log'), SUITE_MOTION='1')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

from PySide6.QtCore import QEventLoop, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QPainter, QPixmap, QRegion  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

qt = QApplication.instance() or QApplication([])

from hanami.stats import Stats  # noqa: E402
from hanami.ui import suitebloom, theme  # noqa: E402
from hanami.ui.launcher import LauncherWindow  # noqa: E402
from hanami.ui.panel import EdgePanel  # noqa: E402
from hanami.ui.settings import SettingsWindow  # noqa: E402


def run(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class SourceTest(unittest.TestCase):
    def test_open_windows_share_only_the_packed_art(self):
        first = suitebloom.QWidget()
        second = suitebloom.QWidget()
        launcher = suitebloom.Blossom(first, theme.BLOSSOM, bed=False)
        settings = suitebloom.Blossom(second, theme.BLOSSOM, bed=False)
        self.assertIs(launcher.drawings, settings.drawings)
        launcher.step()
        self.assertEqual(settings.at, 0)
        self.assertIsNot(launcher._regions, settings._regions)

    def test_replaced_or_unused_art_does_not_stay_cached(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'copy.bloom'
            file.write_bytes(Path(theme.BLOSSOM).read_bytes())
            source = suitebloom._drawings(str(file))
            self.assertIs(source, suitebloom._drawings(str(file)))
            file.write_bytes(b'bad file')
            with self.assertRaises(ValueError):
                suitebloom._drawings(str(file))
            old = weakref.ref(source)
            del source
            self.assertIsNone(old())

    def test_changes_join_adjacent_tiles_and_clip_the_bottom_right_corner(self):
        source = suitebloom._Drawings.__new__(suitebloom._Drawings)
        source.width, source.height, source._tile = 54, 20, 16
        source._squares = bytes([0, 0b11001011])
        self.assertEqual(source.changes(0), [])
        boxes = [rect.getRect() for rect in source.changes(1)]
        self.assertEqual(boxes, [(0, 0, 32, 16), (48, 0, 6, 16), (32, 16, 22, 4)])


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
        self.window.update = lambda area: asked.append((QRegion(area).boundingRect(),))
        for _ in range(30):
            self.blossom.step()
        del self.window.update
        self.assertGreaterEqual(len(asked), 30)
        place = self.blossom.rect()
        self.assertTrue(all(place.adjusted(-1, -1, 1, 1).contains(rect) for rect, in asked), asked[:3])
        self.assertTrue(all(rect.height() < 0.7 * place.height() for rect, in asked[:20]), 'not the branch, which is still')

    def test_a_step_leaves_what_the_whole_frame_drawn_again_would(self):
        self.blossom._timer.stop()
        place = self.blossom.rect()
        for ratio in (1.0, 1.25, 1.5, 2.0):
            self.blossom._picture_key = None
            for at in range(8):
                self.blossom.at = at
                stepped = self.blossom._frame(place, ratio).toImage()
                self.blossom._picture_key = None
                self.assertEqual(stepped, self.blossom._frame(place, ratio).toImage(), (ratio, at))

    def test_it_lies_in_the_middle_and_its_branch_reaches_the_edges(self):
        for width, height in ((600, 420), (950, 610), (1536, 864), (2560, 1400)):
            self.window.resize(width, height)
            run(20)
            place, (x, y) = self.blossom.rect(), self.blossom.drawings.middle
            self.assertGreaterEqual(place.x() + place.width(), self.window.width() - 1)
            self.assertLessEqual(place.y(), 0)
            if width < 1500:
                cell = place.width() / self.blossom.drawings.width
                self.assertAlmostEqual(place.x() + x * cell, self.window.width() / 2, delta=2)
                self.assertAlmostEqual(place.y() + y * cell, self.window.height() / 2, delta=2)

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
            frames = []
            for at in range(count):
                image = drawings.image('loop', at, dark)        # named, so that its memory is there to be read
                frames.append(bytes(image.constBits())[::11])

            def apart(a, b):
                return sum(map(abs, map(int.__sub__, frames[a], frames[b]))) / len(frames[a])

            steps = [apart(at, at + 1) for at in range(count - 1)]
            self.assertLessEqual(apart(count - 1, 0), 1.25 * max(steps), dark)

    def test_the_petals_paint_after_the_flower(self):
        drawn = []
        for owner, name in ((self.blossom, 'blossom'), (self.window.petals, 'petals')):
            real = owner.paint
            owner.paint = lambda *a, real=real, name=name: (drawn.append(name), real(*a))
        self.window.grab()
        self.assertEqual(drawn, ['blossom', 'petals'])

    def test_the_squares_said_to_change_are_those_that_do(self):
        drawings = self.blossom.drawings
        first, count = drawings.clips['loop']
        for at in range(0, count, 7):
            found = QRegion()
            for box in drawings.changes(first + at):
                found += box
            self.assertTrue(found)
            for dark in (True, False):
                was, now = drawings.image('loop', (at - 1) % count, dark), drawings.image('loop', at, dark)
                for picture in (was, now):          # with those squares left out, nothing differs
                    painter = QPainter(picture)
                    painter.setCompositionMode(QPainter.CompositionMode_Clear)
                    for box in found:
                        painter.fillRect(box, Qt.black)
                    painter.end()
                self.assertEqual(was, now, (at, dark))

    def test_card_coverage_is_applied_after_reusing_frame_damage(self):
        blossom = self.blossom
        blossom._timer.stop()
        asked = []
        self.window.update = asked.append
        self.addCleanup(delattr, self.window, 'update')
        blossom.covered = None
        blossom._show(True)
        self.assertFalse(asked[0].isEmpty())
        blossom.covered = lambda: [asked[0].boundingRect()]
        blossom._show(True)
        self.assertTrue(asked[1].isEmpty())
        blossom.covered = None
        blossom._show(True)
        self.assertEqual(asked[0], asked[2])
        self.assertTrue(blossom._regions)
        blossom._settle()
        self.assertFalse(blossom._regions)

    def test_partial_updates_match_the_whole_frame_at_each_scale(self):
        for ratio in (1.0, 1.25, 1.5, 2.0):
            self.window.devicePixelRatioF = lambda: ratio
            self.blossom._timer.stop()
            self.blossom._settle()
            place = self.blossom.rect()
            for at in range(6):
                self.blossom.at = at
                picture = self.blossom._frame(place, ratio).toImage()
            whole = self.blossom._drawn(place, ratio)
            whole.setDevicePixelRatio(ratio)
            self.assertEqual(picture.convertToFormat(whole.format()), whole, ratio)
            self.assertEqual(bool(self.blossom._squares()), ratio != 1.0)


class OtherWindowsTest(unittest.TestCase):
    """Settings and the edge panel, which had photos of blossom."""

    def setUp(self):
        self.battery = False
        for owner, name, stand_in in ((suitebloom, 'on_battery', lambda: self.battery),
                                      (suitebloom, 'in_front', lambda window: False),
                                      (suitebloom.theme, 'motion_on', lambda: True)):
            self.addCleanup(setattr, owner, name, getattr(owner, name))
            setattr(owner, name, stand_in)

    def test_settings_has_the_flower_and_dims_it_under_its_words(self):
        window = SettingsWindow([], False, (True, True, False))
        self.addCleanup(window.close)
        window.show()
        run(100)
        self.assertEqual(window.blossom._bed.geometry(), window.blossom.rect())
        self.assertTrue(window.blossom._words)
        self.assertFalse(window.blossom.moving(), 'another window is in front')

    def test_the_panel_moves_its_own_while_it_is_out_though_it_never_has_the_focus(self):
        panel = EdgePanel()
        self.addCleanup(panel.close)
        panel.isActiveWindow = lambda: False
        panel.show()
        run(50)
        self.assertTrue(panel.blossom.moving())
        before = panel.blossom.at
        run(350)
        self.assertNotEqual(panel.blossom.at, before)
        self.battery = True
        run(250)
        self.assertFalse(panel.blossom.moving())
        self.battery = False
        panel.hide()
        run(50)
        self.assertFalse(panel.blossom._timer.isActive(), 'nothing runs while it is away')

    def test_the_panels_twig_reaches_its_edge_and_stays_in_its_shape(self):
        panel = EdgePanel()
        self.addCleanup(panel.close)
        for height in (220, 314, 700):
            panel.resize(panel.width(), height)
            place = panel.blossom.rect()
            self.assertGreaterEqual(place.x() + place.width(), panel.width() - 1)
            self.assertLessEqual(abs(place.x()), 12)

    def test_it_dims_under_a_panel_page_as_soon_as_that_has_slid_in(self):
        self.battery = True                     # so that no look of its own comes in time
        panel = EdgePanel()
        self.addCleanup(panel.close)
        panel.set_pages(['apps', 'stats'])
        panel.show_apps([(f'App {n}', QPixmap(48, 48), False) for n in range(6)])      # tall, as it is in use
        panel.show_stats(Stats(20.0, (8 << 30, 32 << 30), 40.0, (3 << 30, 12 << 30), 50, 60.0))
        panel._sample = lambda: None
        panel.show()
        panel.resize(panel.sizeHint())
        run(150)
        self.assertFalse(panel.blossom._words, 'pictures only')
        panel.pages.go(1)
        run(theme.GENTLE + 200)
        self.assertTrue(panel.blossom._words)
        panel.pages.go(0)
        run(theme.GENTLE + 200)
        self.assertFalse(panel.blossom._words)

    def test_it_dims_anew_where_a_page_is_scrolled_to(self):
        self.battery = True
        window = SettingsWindow([], False, (True, True, False))
        self.addCleanup(window.close)
        window.show()
        window.open_page('Edge panel')
        run(300)
        before = window.blossom._words
        bar = window.pages.currentWidget().verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(min(90, bar.maximum()))
        run(250)
        self.assertNotEqual(window.blossom._words, before)
        self.assertEqual(window.blossom._words,
                         tuple(suitebloom.words_over(window, window.blossom.rect(), window.blossom._bed)))

    def test_no_photo_is_left(self):
        self.assertEqual(list(Path(theme.__file__).parent.glob('*.jpg')), [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
