r"""The suite's shared look (app/hanami/ui/suitetheme.py), offscreen.

    %LOCALAPPDATA%\HanamiBuild\venv\Scripts\python.exe tests\test_suitetheme.py

Choosing a look goes through a throwaway registry key, never the real one.
Glass itself needs a real window on Windows 11, so here it is off - as it is
in every offscreen test - and the animations run without it.
"""

import itertools
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import winreg
from pathlib import Path
from unittest import mock

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
for name in ('SUITE_LOOK', 'SUITE_MODE', 'SUITE_MOTION'):
    os.environ.pop(name, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

from PySide6.QtCore import QEventLoop, QPoint, QRect, QRectF, QSize, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QIcon, QImage, QPainter, QPixmap, QScreen  # noqa: E402
from PySide6.QtWidgets import (QApplication, QCheckBox, QFrame, QLabel, QLineEdit, QPushButton, QStyle,  # noqa: E402
                               QToolButton, QVBoxLayout, QWidget)

app = QApplication.instance() or QApplication([])

from hanami.ui import suitetheme  # noqa: E402

TEST_KEY = r'Software\blossqt\SuiteThemeTest'
# A game really in front would quiet the glass under these tests: none is, here (GameTests stands in its own).
suitetheme.game_in_front = lambda: False


class FieldWidthTests(unittest.TestCase):
    def test_field_inset_preserves_native_text_width(self):
        from PySide6.QtWidgets import QComboBox, QSpinBox, QStyleOptionComboBox, QStyleOptionSpinBox
        style = suitetheme.SuiteStyle()
        for field, option, kind, control, part in (
                (QComboBox(), QStyleOptionComboBox(), QStyle.CT_ComboBox,
                 QStyle.CC_ComboBox, QStyle.SC_ComboBoxEditField),
                (QSpinBox(), QStyleOptionSpinBox(), QStyle.CT_SpinBox,
                 QStyle.CC_SpinBox, QStyle.SC_SpinBoxEditField)):
            field.initStyleOption(option)
            def available(renderer):
                size = renderer.sizeFromContents(kind, option, QSize(110, 24), field)
                option.rect.setSize(size)
                return renderer.subControlRect(control, option, part, field).width()
            self.assertGreaterEqual(available(style), available(style.baseStyle()))


class FormLayoutTests(unittest.TestCase):
    def test_label_is_level_with_a_tall_field(self):
        from hanami.ui import suitesettings
        panel = QWidget()
        form = suitesettings.form()
        label = suitetheme.Label('Language')
        field = QLineEdit()
        field.setFixedHeight(38)
        form.addRow(label, field)
        panel.setLayout(form)
        panel.resize(400, 80)
        form.activate()
        self.assertLessEqual(abs(label.geometry().center().y() - field.geometry().center().y()), 1)


class CentredTextTests(unittest.TestCase):
    """One line of text is centred by its letters, top to baseline, its descenders hanging below:
    not by its line's box (a pixel or two off by font) or its ink (a g lifted it) - the user,
    2026-11-27, of "Settings" by its icon: "text not centered man check all the text"."""

    @staticmethod
    def ink_rows(paint, size=(160, 48)):
        image = QPixmap(*size).toImage()
        image.fill(Qt.white)
        p = QPainter(image)
        p.setPen(Qt.black)
        paint(p)
        p.end()
        rows = [y for y in range(image.height())
                if any(QColor(image.pixel(x, y)).lightness() < 128 for x in range(image.width()))]
        return rows[0], rows[-1]

    def test_a_line_drawn_centred_has_its_letters_in_the_middle(self):
        for f in (suitetheme.font(10.5), suitetheme.serif(17), suitetheme.font(9, QFont.DemiBold)):
            def draw(text):
                def paint(p):
                    p.setFont(f)
                    suitetheme.draw_line(p, QRectF(0, 0, 160, 48), Qt.AlignLeft, text)
                return paint
            top, bottom = self.ink_rows(draw('HHHH'))
            self.assertLessEqual(abs((top + bottom + 1) / 2 - 24), 1, f.family())
            self.assertEqual(self.ink_rows(draw('Hgyp'))[0], top, 'a descender lifts nothing')

    def test_a_label_by_something_taller_centres_its_letters(self):
        for f in (suitetheme.font(10.5), suitetheme.serif(17)):
            tops = []
            for text in ('HHHH', 'Settings'):
                line = suitetheme.Label(text)
                line.setFont(f)
                line.setFixedSize(160, max(44, line.centring_height()))
                tops.append(self.ink_rows(lambda p: line.render(p, QPoint(0, 0)), (160, line.height()))[0] -
                            (line.height() - 44) // 2)
                letters = line.letters()
                self.assertLessEqual(abs(sum(letters) / 2 - line.height() / 2), 1, text)
            self.assertLessEqual(abs(tops[0] - tops[1]), 1, 'a g lifts nothing')

    def test_a_buttons_words_are_centred_by_their_letters(self):
        style = suitetheme.SuiteStyle()
        for words in ('OK', 'Settings'):
            def paint(p):
                p.setFont(suitetheme.font(10.5))
                style.drawItemText(p, QRect(0, 0, 160, 32), int(Qt.AlignCenter), app.palette(), True, words)
            top, _ = self.ink_rows(paint, (160, 32))
            base = suitetheme.baseline(QFontMetricsF(suitetheme.font(10.5)), words, 0, 32)
            rise = suitetheme.rise(QFontMetricsF(suitetheme.font(10.5)), words)
            self.assertLessEqual(abs(top - (base - rise)), 1, (words, top, base, rise))


class LookTests(unittest.TestCase):
    """One look: frosted. Liquid glass was removed on 2026-11-20; a PC that chose it before (its
    Look still 'liquid' in the registry) is frosted all the same."""

    def setUp(self):
        self._key = suitetheme._LOOK_KEY
        suitetheme._LOOK_KEY = TEST_KEY

    def tearDown(self):
        suitetheme._LOOK_KEY = self._key
        os.environ.pop('SUITE_LOOK', None)
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, TEST_KEY)
        except OSError:
            pass

    def test_frosted_whatever_was_chosen_before(self):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, TEST_KEY) as key:
            winreg.SetValueEx(key, 'Look', 0, winreg.REG_SZ, 'liquid')
        os.environ['SUITE_LOOK'] = 'liquid'
        suitetheme._look_changed()
        self.assertEqual(suitetheme.look(), 'frosted')
        self.assertEqual(list(suitetheme.LOOKS), ['frosted'])


class GlassOffscreenTests(unittest.TestCase):
    def test_no_glass_offscreen_and_colours_solid(self):
        self.assertFalse(suitetheme.glass_on())
        self.assertEqual(suitetheme.colors().card.alpha(), 255)

    def test_css_keeps_what_shows_through(self):
        self.assertEqual(suitetheme.css(QColor(255, 255, 255, 30)), '#1effffff')
        self.assertEqual(suitetheme.css(QColor('#ffd1dc')), '#ffd1dc')

    def test_check_boxes_tick_smoothly(self):
        window = QWidget()
        box = QCheckBox('Start with Windows')
        QVBoxLayout(window).addWidget(box)
        suitetheme.frost(window)
        window.show()
        app.processEvents()
        box.setChecked(True)
        steps = []
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            app.processEvents()
            value = box.property(suitetheme._TICK)
            if value is not None:
                steps.append(value)
            time.sleep(0.01)
        self.assertTrue(steps and min(steps) < 1.0, 'the tick went through steps')
        self.assertIsNone(box.property(suitetheme._TICK), 'and the box is plain again when done')
        window.close()


class ChoicesTests(unittest.TestCase):
    """Light or dark, and the animations, chosen in Hanami for the whole suite."""

    def setUp(self):
        self._key = suitetheme._LOOK_KEY
        suitetheme._LOOK_KEY = TEST_KEY
        suitetheme._look = suitetheme._mode = suitetheme._motion = None

    def tearDown(self):
        suitetheme._LOOK_KEY = self._key
        suitetheme._look = suitetheme._mode = suitetheme._motion = None
        suitetheme._app_mode = 'system'
        app.styleHints().setColorScheme(Qt.ColorScheme.Unknown)
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, TEST_KEY)
        except OSError:
            pass

    # (Offscreen, Qt can't show a scheme, so these check the one asked for.)

    def test_light_or_dark_for_the_suite(self):
        self.assertEqual(suitetheme.mode(), 'system')
        self.assertEqual(suitetheme._scheme(), Qt.ColorScheme.Unknown, 'as Windows is')
        suitetheme.set_mode('dark')
        self.assertEqual(suitetheme._scheme(), Qt.ColorScheme.Dark)
        suitetheme.set_mode('light')
        self.assertEqual(suitetheme._scheme(), Qt.ColorScheme.Light)

    def test_windows_dark_is_kept_when_qt_loses_it(self):
        # After a full-screen game, Qt took Windows for light and Dockline's bar went light glass
        # while Windows stayed dark (2026-12-03): as Windows is, read from its own setting, and put
        # back within a couple of seconds.
        from unittest import mock

        class Hints:
            scheme = Qt.ColorScheme.Light
            def colorScheme(self):
                return self.scheme
            def setColorScheme(self, scheme):
                self.scheme = scheme

        hints = Hints()
        fake = mock.Mock()
        fake.styleHints.return_value = hints
        fake.allWidgets.return_value = []
        with mock.patch.object(suitetheme.QGuiApplication, 'instance', return_value=fake), \
                mock.patch.object(suitetheme, '_windows_scheme', return_value=Qt.ColorScheme.Dark):
            self.assertEqual(suitetheme._scheme(), Qt.ColorScheme.Dark, 'system: as Windows says')
            suitetheme._keep_scheme()
            self.assertEqual(hints.scheme, Qt.ColorScheme.Dark)
            suitetheme.set_mode('light')                    # the suite's own choice still wins
            suitetheme._keep_scheme()
            self.assertEqual(hints.scheme, Qt.ColorScheme.Light)

    def test_an_apps_own_choice_wins(self):
        suitetheme.set_mode('light')
        suitetheme.app_mode('dark')
        self.assertEqual(suitetheme._scheme(), Qt.ColorScheme.Dark)
        suitetheme.app_mode('system')                       # back to the suite's
        self.assertEqual(suitetheme._scheme(), Qt.ColorScheme.Light)

    def test_animations_go_with_windows(self):
        suitetheme._motion = False                          # as when Windows' animation effects are off
        self.assertFalse(suitetheme.motion_on())
        window = QWidget()
        box = QCheckBox('Start with Windows')
        QVBoxLayout(window).addWidget(box)
        suitetheme.frost(window)
        window.show()
        app.processEvents()
        box.setChecked(True)
        app.processEvents()
        self.assertIsNone(box.property(suitetheme._TICK), 'no animation: the box is ticked at once')
        window.close()


class GlassClearTests(unittest.TestCase):
    """How see-through the glass is: fixed at 100 since 2026-12-04 (the slider is gone), on a scale
    whose 25 is the tint as it always was and whose 50 is what 100 was until 2026-11-26."""

    def setUp(self):
        self._key = suitetheme._LOOK_KEY
        suitetheme._LOOK_KEY = TEST_KEY
        suitetheme._clear_value = None

    def tearDown(self):
        suitetheme._LOOK_KEY = self._key
        suitetheme._clear_value = None
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, TEST_KEY)
        except OSError:
            pass

    def at(self, value):
        """The glass as though at value on the scale (only tests and screenshots can choose one)."""
        suitetheme._clear_value = value

    def test_it_is_always_the_clearest(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('SUITE_GLASS_CLEAR', None)
            self.assertEqual(suitetheme.glass_clear(), 100)
            self.assertEqual(suitetheme.CLEAR_DEFAULT, 100)
            self.assertEqual(suitetheme.veil().alpha(), 0, 'Acrylic alone')

    def test_a_saved_choice_becomes_the_clearest_for_older_copies_too(self):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, TEST_KEY) as key:
            winreg.SetValueEx(key, 'GlassTransparency', 0, winreg.REG_DWORD, 30)
            winreg.SetValueEx(key, 'GlassClear', 0, winreg.REG_DWORD, 60)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('SUITE_GLASS_CLEAR', None)
            self.assertEqual(suitetheme.glass_clear(), 100, 'what the slider saved no longer counts')
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, TEST_KEY) as key:
            self.assertEqual(winreg.QueryValueEx(key, 'GlassTransparency')[0], 100)
            self.assertEqual(winreg.QueryValueEx(key, 'GlassClear')[0], 100, 'older copies: as clear as they go')

    def test_the_scale_still_thins_and_thickens_the_tint(self):
        self.at(25)
        self.assertEqual(suitetheme._clear_scaled(100), 100, 'as it always was')
        self.at(50)
        self.assertEqual(suitetheme._clear_scaled(160), 0, 'no tint of its own')
        self.at(40)
        self.assertEqual(suitetheme._clear_scaled(160), 64)
        self.at(0)
        self.assertEqual(suitetheme._clear_scaled(160), 255, 'twice as thick, as far as it goes')

    def test_text_behind_still_tints_it_however_clear(self):
        """At 85% the user once saw the text behind a window read as clearly as the window's own:
        what text behind adds to the tint stays, mostly, however clear the glass is."""
        self.at(25)
        self.assertEqual(suitetheme._clear_scaled(40, 150, 235), 190, 'as it has always been')
        self.at(42)
        self.assertEqual(suitetheme._clear_scaled(40, 0, 235), 12, 'calm behind: clear')
        self.assertGreaterEqual(suitetheme._clear_scaled(40, 150, 235), 120, 'text behind: still tinted')
        self.at(100)
        self.assertEqual(suitetheme._clear_scaled(40, 150, 235), 75, 'at 100%: half of it')

    def test_at_the_clearest_the_panels_thin_and_framed_windows_are_acrylic_alone(self):
        """A framed window is Acrylic alone, drawn by Windows, so it stays smooth as it is dragged
        (2026-11-27)."""
        glass = mock.patch.object(suitetheme, 'glass_on', return_value=True)     # offscreen has none
        glass.start()
        self.addCleanup(glass.stop)
        self.at(50)
        panel = suitetheme.panel_fill().alpha()
        self.at(100)
        self.assertLess(suitetheme.panel_fill().alpha(), panel * 0.5)
        self.assertEqual(suitetheme.veil().alpha(), 0, 'Acrylic alone')
        window = QWidget()
        window.setWindowFlags(Qt.Window)
        self.assertFalse(suitetheme._painted(window), "a framed window doesn't draw its own glass")


class LightTests(unittest.TestCase):
    def test_parts_qt_made_itself_get_no_light(self):
        box = QLineEdit()
        box.setClearButtonEnabled(True)
        inner = box.findChildren(QToolButton)[0]
        suitetheme._light(inner)
        self.assertFalse(getattr(inner, '_suite_lit', False))
        button = QPushButton('Mine')
        suitetheme._light(button)
        self.assertTrue(button._suite_lit)


class LensTests(unittest.TestCase):
    """Glass made from a shot of the screen."""

    @staticmethod
    def shot(width, height, left='#ff0000', middle='#00ff00'):
        """Red beyond a window's left edge, green under it."""
        pixmap = QPixmap(width, height)
        pixmap.fill(QColor(middle))
        painter = QPainter(pixmap)
        painter.fillRect(0, 0, suitetheme._MARGIN, height, QColor(left))
        painter.end()
        return pixmap

    def test_a_pop_ups_glass_is_what_is_behind_it(self):
        m = suitetheme._MARGIN
        shot = self.shot(200 + 2 * m, 120 + 2 * m)
        lens = suitetheme._lens(shot, m, m, 200, 120).toImage()
        self.assertEqual(lens.size(), QSize(200, 120))
        self.assertEqual(lens.pixelColor(100, 60).name(), '#00ff00')
        self.assertEqual(lens.pixelColor(0, 60).name(), '#00ff00', 'nothing beyond its edge is bent in')

    def test_tone_tells_bright_from_dark_and_calm_from_busy(self):
        calm = QPixmap(64, 64)
        calm.fill(QColor('#ffffff'))
        busy = QPixmap(64, 64)
        busy.fill(QColor('#ffffff'))
        painter = QPainter(busy)
        for x in range(0, 64, 4):
            painter.fillRect(x, 0, 2, 64, QColor('#000000'))
        painter.end()
        bright, still, *_ = suitetheme._tone(calm, QRectF(0, 0, 64, 64))
        _, lively, *_ = suitetheme._tone(busy, QRectF(0, 0, 64, 64))
        self.assertGreater(bright, 0.95)
        self.assertLess(still, 0.01)
        self.assertGreater(lively, 0.1)
        self.assertEqual(suitetheme._tone(busy.toImage(), QRectF(0, 0, 64, 64))[1], lively,
                         'the same on the glass thread, from an image')

    def test_words_over_part_of_a_dark_window_stay_readable_however_clear(self):
        """Half a dark window and half a white page behind a pop-up: its tint goes by the dark
        part, not the average, and keeps it even with the glass chosen fully clear."""
        half = QPixmap(64, 64)
        half.fill(QColor('#ffffff'))
        painter = QPainter(half)
        painter.fillRect(0, 0, 32, 64, QColor('#202020'))
        painter.end()
        tone = suitetheme._tone(half, QRectF(0, 0, 64, 64))
        self.assertLess(tone[2], 0.2, 'its darker part is seen')
        window = QWidget()
        window._suite_tone = tone
        with mock.patch.object(suitetheme, 'is_dark', return_value=False), \
                mock.patch.object(suitetheme, 'glass_clear', return_value=suitetheme.CLEAR_FORMER_MOST):
            alpha = suitetheme._frost_tint(window) / 255
        self.assertGreater(tone[2] * (1 - alpha) + alpha, 0.5, 'the dark half is brought up behind dark words')
        calm = QPixmap(64, 64)
        calm.fill(QColor('#f4f4f4'))
        window._suite_tone = suitetheme._tone(calm, QRectF(0, 0, 64, 64))
        with mock.patch.object(suitetheme, 'is_dark', return_value=False), \
                mock.patch.object(suitetheme, 'glass_clear', return_value=100):
            self.assertLess(suitetheme._frost_tint(window), 10, 'a light, calm backdrop stays clear')

    @staticmethod
    def _behind(*colours):
        """How bright what is behind a pop-up is, half of it (or all) in each colour."""
        page = QPixmap(64, 64)
        painter = QPainter(page)
        for i, colour in enumerate(colours):
            painter.fillRect(i * 64 // len(colours), 0, 64, 64, QColor(colour))
        painter.end()
        return suitetheme._tone(page, QRectF(0, 0, 64, 64))

    def _read_worst(self, window, *colours):
        """The least contrast the window's dim words have over any of the colours behind it."""
        with suitetheme.mode_of(window):
            c, fill = suitetheme._colors(suitetheme.is_dark(), True), suitetheme._frost_fill(window)
        spots = [suitetheme._mix(QColor(colour), QColor(fill.rgb()), fill.alphaF()) for colour in colours]
        return min(suitetheme._contrast(suitetheme._relative(c.dim), suitetheme._relative(s)) for s in spots)

    def test_an_own_mode_pop_up_turns_light_or_dark_by_what_is_behind(self):
        """Keytap's picker, light, over a dark sign-in page: dark words on a dark grey (2026-12-25)."""
        for system in (False, True):
            for colours, dark in ((('#16141f',), True), (('#ffffff',), False), (('#16141f', '#ffffff'), system)):
                with self.subTest(system=system, colours=colours), \
                        mock.patch.object(suitetheme, '_system_dark', return_value=system), \
                        mock.patch.object(suitetheme, 'glass_clear', return_value=100):
                    window = QWidget()
                    suitetheme.frost(window, own_mode=True)
                    child = QWidget(window)
                    suitetheme.restyle(child, lambda: f'color: {suitetheme.colors().text.name()};')
                    window._suite_tone = self._behind(*colours)
                    suitetheme._choose_mode(window)
                    with suitetheme.mode_of(child):
                        self.assertEqual(suitetheme.is_dark(), dark)
                        self.assertIn(suitetheme.colors().text.name(), child.styleSheet(), 'styled again to match')
                    self.assertEqual(suitetheme.is_dark(), system, 'only inside mode_of')
                    self.assertGreaterEqual(self._read_worst(window, *colours), suitetheme.DIM_READ - 0.1)

    def test_a_pop_up_of_one_mode_is_readable_over_anything(self):
        for system in (False, True):
            for colours in (('#000000',), ('#777777',), ('#ffffff',), ('#000000', '#ffffff')):
                with self.subTest(system=system, colours=colours), \
                        mock.patch.object(suitetheme, '_system_dark', return_value=system), \
                        mock.patch.object(suitetheme, 'glass_clear', return_value=100):
                    window = QWidget()
                    window._suite_tone = self._behind(*colours)
                    self.assertGreaterEqual(self._read_worst(window, *colours), suitetheme.DIM_READ - 0.1)

    def test_a_pop_up_near_the_line_does_not_flicker(self):
        for system in (False, True):
            line = suitetheme._GO_LIGHT if system else suitetheme._GO_DARK
            for now in (False, True):
                for mean in (line - 0.02, line + 0.02):
                    self.assertEqual(suitetheme._mode_over(mean, system, now), now)

    def test_a_pop_up_that_paints_its_own_words_keeps_one_tint(self):
        """frost(own_words=True): the words change colour, not the glass (2026-11-30)."""
        window = QWidget()
        window.setProperty(suitetheme._OWN_WORDS, True)
        tints = set()
        for colour in ('#0c0c0e', '#ffffff', '#777777'):
            backdrop = QPixmap(64, 64)
            backdrop.fill(QColor(colour))
            window._suite_tone = suitetheme._tone(backdrop, QRectF(0, 0, 64, 64))
            with mock.patch.object(suitetheme, 'is_dark', return_value=False):
                tints.add(suitetheme._frost_tint(window))
        self.assertEqual(len(tints), 1, 'the same tint over dark, white and grey')

    def test_words_take_the_colour_that_reads_over_what_is_behind(self):
        black, white = [QColor('#0c0c0e')] * 36, [QColor('#f5f5f5')] * 36
        lifted = QColor(66, 66, 67)              # Discord's black under light glass's own tint
        for dark in (True, False):
            for behind, light in ((black, True), (white, False), ([lifted] * 36, True)):
                words = suitetheme._words_for(behind, dark)
                self.assertEqual(words.light, light, (dark, behind[0].name()))
                shades = [suitetheme._relative(spot) for spot in behind]
                self.assertGreaterEqual(min(suitetheme._contrast(suitetheme._relative(words.text), s)
                                            for s in shades), suitetheme.WORDS_READ)
                self.assertGreaterEqual(min(suitetheme._contrast(suitetheme._relative(words.dim), s)
                                            for s in shades), suitetheme.DIM_READ, 'the dim line reads too')
                self.assertIsNone(words.halo)
        split = suitetheme._words_for(black[:18] + white[:18], True)
        self.assertIsNotNone(split.halo, 'half dark, half white: no one colour reads, so a halo')

    def test_words_read_the_glass_under_their_own_line(self):
        window = QWidget()
        window.resize(200, 100)
        window.setProperty(suitetheme._FROSTED, True)
        window.setProperty(suitetheme._OWN_WORDS, True)
        shot = QPixmap(200, 100)
        shot.fill(QColor('#ffffff'))
        painter = QPainter(shot)
        painter.fillRect(0, 50, 200, 50, QColor('#101010'))      # a white page above, a dark program below
        painter.end()
        with mock.patch.object(suitetheme, 'glass_on', return_value=True), \
                mock.patch.object(suitetheme, '_lens_for', return_value=shot):
            top = suitetheme.words(window, QRectF(10, 10, 180, 20))
            bottom = suitetheme.words(window, QRectF(10, 70, 180, 20))
        self.assertFalse(top.light, 'dark words over the white page')
        self.assertTrue(bottom.light, 'light words over the dark program')

    def test_widgets_on_a_pop_up_take_colours_from_the_glass_behind_them(self):
        """A slider's name on the edge panel, over a white page, was light grey on light glass and
        all but gone (2026-12-17): a widget on an own-words window reads the glass where it is on
        that window, and every colour it paints its words and marks in follows it."""
        window = QWidget()
        window.resize(200, 100)
        window.setProperty(suitetheme._FROSTED, True)
        window.setProperty(suitetheme._OWN_WORDS, True)
        top, bottom = QWidget(window), QWidget(window)
        top.setGeometry(10, 10, 180, 30)
        bottom.setGeometry(10, 60, 180, 30)
        shot = QPixmap(200, 100)
        shot.fill(QColor('#ffffff'))
        painter = QPainter(shot)
        painter.fillRect(0, 50, 200, 50, QColor('#101010'))      # a white page above, a dark program below
        painter.end()
        plain = QWidget()                                         # on a window that paints no words of its own
        for dark in (True, False):
            with mock.patch.object(suitetheme, 'glass_on', return_value=True), \
                    mock.patch.object(suitetheme, 'is_dark', return_value=dark), \
                    mock.patch.object(suitetheme, '_lens_for', return_value=shot):
                window._suite_words = None
                self.assertFalse(suitetheme.words(top, QRectF(top.rect())).light, 'dark words over the white page')
                self.assertTrue(suitetheme.words(bottom, QRectF(bottom.rect())).light, 'light over the dark program')
                over_white, over_dark = suitetheme.colors_at(top), suitetheme.colors_at(bottom)
                self.assertEqual(suitetheme.colors_at(plain), suitetheme.colors())
            white = suitetheme._relative(QColor('#ffffff'))
            for c in (over_white,):
                self.assertGreaterEqual(suitetheme._contrast(suitetheme._relative(c.dim), white * 0.8), 3,
                                        'a dim name still reads over white')
            self.assertLess(suitetheme._relative(over_white.text), 0.1)
            self.assertGreater(suitetheme._relative(over_dark.text), 0.8)
            self.assertEqual(over_white.border.black() > 0, True)

    def test_a_shot_is_made_into_glass_the_same_on_either_thread(self):
        m = suitetheme._MARGIN
        shot = self.shot(200 + 2 * m, 120 + 2 * m)
        want = QRect(0, 0, 200 + 2 * m, 120 + 2 * m)
        cut = QRect(0, 0, 150 + 2 * m, 120 + 2 * m)                 # cut short by the screen's edge
        for got in (want, cut):
            on_window, at, tone = suitetheme._made(shot.copy(got), got, want, 2, False, True)
            on_thread, at_too, tone_too = suitetheme._made(shot.copy(got).toImage(), got, want, 2, False, True)
            self.assertEqual(on_window.size(), want.size())
            self.assertEqual(on_thread.size(), want.size())
            self.assertEqual((at, tone), (at_too, tone_too))
        self.assertIsNone(suitetheme._made(shot, want, want, 2, True, False)[2], 'no tone asked for, none gauged')

    def test_the_image_of_something_dragged_is_taken_out_of_a_shot(self):
        shot = QPixmap(120, 80)
        shot.fill(QColor('#00ff00'))
        painter = QPainter(shot)
        painter.fillRect(40, 20, 32, 32, QColor('#ff0000'))                 # a file's image, mid-drag
        painter.end()
        healed = suitetheme._heal(shot, [QRect(40, 20, 32, 32)])
        self.assertEqual(healed.size(), shot.size())
        reds = [healed.pixelColor(x, y).red() for x in range(36, 76) for y in range(16, 56)]
        self.assertLess(max(reds), 8, 'nothing of it left: what is around it, across it')
        self.assertEqual(healed.pixelColor(56, 36).green(), 255)
        made = suitetheme._made(shot, QRect(0, 0, 120, 80), QRect(0, 0, 120, 80), 1, False, False,
                                dragged=[QRect(40, 20, 32, 32)])[0]
        self.assertLess(made.pixelColor(56, 36).red(), 8, 'and the glass made from it')
        painter = QPainter(shot)
        painter.fillRect(0, 0, 16, 80, QColor('#ff0000'))                   # one at the shot's edge
        painter.end()
        at_edge = suitetheme._heal(shot, [QRect(0, 0, 16, 80)])
        self.assertEqual(at_edge.pixelColor(8, 40).name(), '#00ff00', 'from the one side it has')

    def test_a_pop_ups_own_place_in_a_shot_is_filled_in_from_its_last_clean_one(self):
        from PySide6.QtGui import QImage
        before = QImage(300, 200, QImage.Format_RGB32)
        before.fill(QColor('#00ff00'))                                     # behind it, before it opened
        shot = QImage(300, 200, QImage.Format_RGB32)
        shot.fill(QColor('#00ff00'))
        painter = QPainter(shot)
        painter.fillRect(110, 60, 80, 60, QColor('#ff0000'))               # the pop-up, caught in the shot
        painter.fillRect(0, 0, 20, 200, QColor('#0000ff'))                 # something new beside it
        painter.end()
        want = QRect(1000, 500, 300, 200)
        covered = QRect(1110, 560, 80, 60).adjusted(-suitetheme._SHADOW, -suitetheme._SHADOW,
                                                     suitetheme._SHADOW, suitetheme._SHADOW)
        for before_at in (QPoint(1000, 500), QPoint(960, 480)):           # the last one, where it was
            clean = suitetheme._clean(QImage(shot), want, want, covered=covered, before=before, before_at=before_at)
            self.assertEqual(clean.pixelColor(150, 90).name(), '#00ff00', 'none of the pop-up in it')
            self.assertEqual(clean.pixelColor(10, 100).name(), '#0000ff', 'what changed around it, as it is now')

    def test_a_kept_clear_bars_glass_keeps_what_was_behind_it_whatever_changes_around(self):
        from PySide6.QtGui import QImage
        # Dockline's docked bar fills the screen's width at its bottom edge: a window changing above
        # it made the glass heal its whole length from the row above, in streaks (0.5.47). Nothing
        # goes behind it, so it keeps what it saw there.
        want = QRect(0, 868, 1920, 212)                         # cut at the screen's bottom
        before = QImage(want.size(), QImage.Format_RGB32)
        before.fill(QColor('#203040'))                          # the wallpaper, before it came in
        shot = QImage(before)
        p = QPainter(shot)
        p.fillRect(0, 0, 300, 160, QColor('#aa00aa'))           # a window above it changed
        p.fillRect(0, 160, 1920, 52, QColor('#ff0000'))         # the bar, caught in the shot
        p.end()
        covered = QRect(0, 1028, 1920, 52).adjusted(-suitetheme._SHADOW, -suitetheme._SHADOW,
                                                    suitetheme._SHADOW, suitetheme._SHADOW)
        kept = suitetheme._clean(QImage(shot), want, want, covered=covered, before=before,
                                 before_at=want.topLeft(), kept_clear=True)
        for x in (20, 960, 1900):
            self.assertEqual(kept.pixelColor(x, 190).name(), '#203040', x)
        self.assertEqual(kept.pixelColor(20, 20).name(), '#aa00aa', 'above it, as it is now')

    def test_no_window_is_ever_left_out_of_captures(self):
        # With one left out (SetWindowDisplayAffinity), NVIDIA's desktop recording stops altogether.
        source = Path(suitetheme.__file__).read_text(encoding='utf-8')
        self.assertNotIn('SetWindowDisplayAffinity(', source)

    def test_a_pop_ups_shot_reaches_further_than_a_windows(self):
        popup = QWidget(None, Qt.FramelessWindowHint | Qt.Tool)
        popup.setGeometry(400, 300, 200, 120)
        window = QWidget()
        window.setGeometry(400, 300, 200, 120)
        for widget, margin in ((popup, suitetheme._MARGIN_FRAMELESS), (window, suitetheme._MARGIN)):
            where = suitetheme._where(widget)
            if where is not None:
                self.assertEqual(where[3], margin)
                self.assertEqual(where[2], widget.frameGeometry().adjusted(-margin, -margin, margin, margin))

    def test_a_pop_up_at_the_screens_edge_is_cleaned_before_the_edge_is_filled_out(self):
        from PySide6.QtGui import QImage
        # The edge panel sits 10 px from the screen's right edge, so want reaches 150 px past got.
        # Filling want out before taking the panel out stretched the panel itself past the edge,
        # which made _scene_changed think what was behind it had changed on every frame and heal
        # any text above it ("View dashboard") into vertical stripes down the glass.
        want = QRect(1610, 100, 460, 300)
        got = QRect(1610, 100, 310, 300)                        # the screen ends at x = 1920
        panel = QRect(1770, 160, 140, 180)
        covered = panel.adjusted(-suitetheme._SHADOW, -suitetheme._SHADOW,
                                 suitetheme._SHADOW, suitetheme._SHADOW)
        first = QImage(got.size(), QImage.Format_RGB32)
        first.fill(QColor('#00ff00'))
        p = QPainter(first)
        for x in range(150, 220, 4):                            # fine text above the panel, inside covered's x
            p.fillRect(x, 30, 2, 6, QColor('#0044ff'))
        p.end()
        before = suitetheme._clean(first, got, want)            # taken before the panel was on screen
        later = QImage(first)
        p = QPainter(later)
        p.fillRect(covered.translated(-got.topLeft()).intersected(later.rect()), QColor('#005500'))     # its shadow
        p.fillRect(panel.translated(-got.topLeft()), QColor('#ff0000'))                                 # the panel
        p.end()
        clean = suitetheme._clean(later, got, want, covered=covered, before=before, before_at=want.topLeft())
        self.assertEqual(clean.size(), want.size())
        self.assertEqual(clean.pixelColor(200, 150).name(), '#00ff00', 'the panel taken out, from before')
        self.assertEqual(clean.pixelColor(360, 150).name(), '#00ff00', 'beyond the screen edge: no stretched panel')

    def test_watching_around_a_still_pop_up_leaves_its_own_shadow_out(self):
        self.assertGreaterEqual(suitetheme._AROUND[0], suitetheme._SHADOW,
                                'what _watch_around looks at lies outside the pop-up’s own shadow')

    def test_healing_a_changed_scene_blends_smoothly_without_stripes(self):
        from PySide6.QtGui import QImage
        shot = QImage(200, 200, QImage.Format_RGB32)
        shot.fill(QColor('#ffffff'))
        p = QPainter(shot)
        for x in range(40, 120, 4):                             # sharp dark letters just above the healed part
            p.fillRect(x, 26, 2, 3, QColor('#000000'))
        p.fillRect(30, 30, 140, 140, QColor('#ff0000'))
        p.end()
        healed = suitetheme._heal(shot, [QRect(30, 30, 140, 140)])
        row = [healed.pixelColor(x, 80).lightness() for x in range(45, 115)]
        steps = [abs(a - b) for a, b in zip(row, row[1:])]
        self.assertLess(max(steps), 10, f'smoothed across, no 1 px stripes: {steps[:12]}')

    def test_one_shot_at_a_time_for_each_window(self):
        from PySide6.QtGui import QImage
        loop, came = QEventLoop(), []
        grabber = suitetheme._grabber()
        no_screen = suitetheme._screen_image(QRect(0, 0, 4, 4)) is None
        patch = (mock.patch.object(suitetheme, '_screen_image',
                                   lambda r: QImage(r.width(), r.height(), QImage.Format_RGB32))
                 if no_screen else mock.MagicMock())
        with patch:
            self.assertTrue(grabber.take('a', QRect(0, 0, 4, 4), 1.0, lambda image: image.size(),
                                         lambda made: (came.append(made), loop.quit())))
            self.assertFalse(grabber.take('a', QRect(0, 0, 4, 4), 1.0, lambda image: None, lambda made: None))
            QTimer.singleShot(3000, loop.quit)
            loop.exec()
            self.assertEqual(came, [QSize(4, 4)], 'taken on its own thread, handed back on this one')
            self.assertTrue(grabber.take('a', QRect(0, 0, 4, 4), 1.0, lambda image: None, lambda made: None))


class PreparedGlassTests(unittest.TestCase):
    """A pop-up's glass made ahead, for where it is about to open (the edge panel, as the pointer
    rests at the edge): it opens with it, taking no shot of the screen as it shows."""

    def setUp(self):
        from PySide6.QtGui import QImage
        self.window = QWidget(None, Qt.FramelessWindowHint | Qt.Tool)
        suitetheme.frost(self.window, fade=False)
        self.frame = QRect(300, 200, 200, 120)
        red = QImage(8, 8, QImage.Format_RGB32)
        red.fill(QColor('#ff0000'))
        self.grabs = []
        self._patches = [mock.patch.object(suitetheme, 'glass_on', lambda: True),
                         mock.patch.object(suitetheme, '_screen_image', lambda r: red.scaled(r.width(), r.height())),
                         mock.patch.object(suitetheme, '_drag_images', lambda native: []),
                         mock.patch.object(QScreen, 'grabWindow', lambda screen, *a: self.grabs.append(a) or QPixmap())]
        for patch in self._patches:
            patch.start()

    def tearDown(self):
        for patch in self._patches:
            patch.stop()

    def _made_ahead(self):
        suitetheme.prepare_glass(self.window, self.frame, hidden=QRect(300, 240, 6, 40))
        loop = QEventLoop()
        timer = QTimer(interval=10)
        timer.timeout.connect(lambda: getattr(self.window, '_suite_prepared', None) is not None and loop.quit())
        timer.start()
        QTimer.singleShot(3000, loop.quit)
        loop.exec()
        timer.stop()
        self.assertIsNotNone(getattr(self.window, '_suite_prepared', None), 'made on the glass\'s thread')

    def test_it_opens_with_the_glass_made_ahead(self):
        self._made_ahead()
        self.window.setGeometry(self.frame)
        suitetheme._capture(self.window)
        self.assertEqual(self.grabs, [], 'no shot taken as it shows')
        self.assertIsNotNone(self.window._suite_shot)
        self.assertGreater(self.window._suite_shot.toImage().pixelColor(4, 4).red(), 200, 'what was behind')
        self.assertIsNone(self.window._suite_prepared, 'and let go')

    def test_made_for_somewhere_else_it_is_not_used(self):
        self._made_ahead()
        self.window.setGeometry(self.frame.translated(0, 300))
        suitetheme._capture(self.window)
        self.assertEqual(len(self.grabs), 1, 'the screen taken as it shows, as before')

    def test_made_too_long_before_it_is_not_used(self):
        self._made_ahead()
        asked, want, made = self.window._suite_prepared
        self.window._suite_prepared = (asked - suitetheme._PREPARED_FOR - 0.1, want, made)
        self.window.setGeometry(self.frame)
        suitetheme._capture(self.window)
        self.assertEqual(len(self.grabs), 1)

    def test_not_during_a_game(self):
        with mock.patch.object(suitetheme, 'quiet_now', lambda: True):
            suitetheme.prepare_glass(self.window, self.frame)
        self.assertIsNone(getattr(self.window, '_suite_prepared', None))


class RimTests(unittest.TestCase):
    """A framed window opens over glass of its own until Windows has its Acrylic up."""

    def test_a_frosted_window_opens_over_glass_of_its_own_until_windows_has_its_acrylic_up(self):
        window = QWidget()
        window.resize(200, 120)
        shot = QPixmap(200, 120)
        shot.fill(QColor('#ff0000'))
        suitetheme._bridge_from(window, shot)
        glass = window._suite_bridge.toImage()
        self.assertEqual(glass.size(), shot.size())
        self.assertLess(glass.pixelColor(100, 60).red(), 255, 'tinted, as Acrylic is')
        self.assertGreater(glass.pixelColor(100, 60).red(), glass.pixelColor(100, 60).green(), 'what is behind shows')
        loop = QEventLoop()
        QTimer.singleShot(suitetheme._BRIDGE_HOLD + suitetheme._BRIDGE_FADE + 300, loop.quit)
        loop.exec()
        self.assertIsNone(window._suite_bridge, 'gone once the Acrylic is up')

    def test_the_bridge_and_the_veil_over_it_are_drawn_as_one_picture_the_same_as_apart(self):
        # Paints of a window opening drew the bridge and then blended the veil over it, each time;
        # now one blit (2026-12-20, a laptop on battery) - the same pixels, kept while the bridge
        # is at full strength, and not at all once it fades.
        window = QWidget()
        window.resize(200, 120)
        shot = QPixmap(200, 120)
        shot.fill(QColor('#ff0000'))
        painter = QPainter(shot)
        painter.fillRect(20, 10, 90, 60, QColor('#00aa44'))
        painter.end()
        with mock.patch.object(suitetheme, 'motion_on', lambda: False):
            suitetheme._bridge_from(window, shot)
        tint = QColor(10, 10, 12, 112)

        def drawn(together):
            image = QPixmap(200, 120).toImage()
            image.fill(QColor('#ff00ff'))
            p = QPainter(image)
            if together:
                self.assertTrue(suitetheme._paint_veiled_bridge(p, window, tint))
            else:
                suitetheme._paint_bridge(p, window)
                p.fillRect(QRect(0, 0, 200, 120), tint)
            p.end()
            return image
        self.assertEqual(drawn(True), drawn(False), 'the same pixels')
        first = window._suite_veiled
        drawn(True)
        self.assertIs(window._suite_veiled, first, 'made once, kept for the next paint')
        self.assertEqual(drawn(True), drawn(False))
        scratch = QPixmap(200, 120).toImage()
        p = QPainter(scratch)
        suitetheme._paint_veiled_bridge(p, window, QColor(250, 250, 252, 64))
        self.assertIsNot(window._suite_veiled, first, 'a new tint is a new picture')
        window._suite_bridge_opacity = 0.5
        self.assertFalse(suitetheme._paint_veiled_bridge(p, window, tint), 'fading: drawn apart, as ever')
        p.end()
        suitetheme._let_go(window)
        self.assertIsNone(getattr(window, '_suite_veiled', None))

    def test_a_saved_tall_window_fits_its_monitor(self):
        from PySide6.QtCore import QRect
        window = QWidget()
        window.setGeometry(-1550, -80, 1040, 1020)
        area = QRect(-1600, 20, 1600, 820)
        suitetheme._fit_saved_height(window, area)
        self.assertEqual(window.width(), 1040)
        self.assertEqual(window.frameGeometry().top(), area.top())
        self.assertLessEqual(window.frameGeometry().bottom(), area.bottom())
        before = window.geometry()
        suitetheme._fit_saved_height(window, area)
        self.assertEqual(window.geometry(), before)

    def test_reopening_releases_the_temporary_glass_sooner(self):
        window = QWidget()
        shot = QPixmap(120, 80)
        shot.fill(QColor('#334455'))
        with mock.patch.object(suitetheme.QTimer, 'singleShot') as later:
            suitetheme._bridge_from(window, shot)
            cold = later.call_args.args[0]
            suitetheme._let_go(window)
            suitetheme._bridge_from(window, shot)
            self.assertLess(later.call_args.args[0], cold)
            self.assertLessEqual(later.call_args.args[0], 100)

    def test_its_glass_while_it_opens_comes_from_its_rims_shot(self):
        window = QWidget()
        window.setGeometry(300, 200, 200, 120)
        m = suitetheme._MARGIN
        shot = QPixmap(200 + 2 * m, 120 + 2 * m)
        shot.fill(QColor('#0000ff'))
        painter = QPainter(shot)
        painter.fillRect(m, m, 200, 120, QColor('#ff0000'))                 # what is behind the window
        painter.end()
        window._suite_shot, window._suite_shot_at = shot, window.geometry().topLeft() - QPoint(m, m)
        suitetheme._bridge(window)
        glass = window._suite_bridge.toImage()
        self.assertEqual(glass.size(), QSize(200, 120))
        middle = glass.pixelColor(100, 60)
        self.assertGreater(middle.red(), middle.blue(), 'what is behind the window, not beside it')

    def test_a_framed_window_takes_what_is_behind_it_as_it_opens(self):
        window = QWidget()
        suitetheme.frost(window)
        with mock.patch.object(suitetheme, 'glass_on', lambda: True):
            self.assertTrue(suitetheme._screen_glass(window), 'for the glass it opens over')
        self.assertFalse(suitetheme._screen_glass(window), 'no glass, nothing taken from the screen')


class ScreenLooksTests(unittest.TestCase):
    """How often a window looks at the screen: a framed one once, as it opens (_bridge) - Windows'
    Acrylic is its glass, and what later looks made was shown by nothing, at 7% of a processor
    core over a wallpaper that moves (2026-12-27). A pop-up, whose glass is the screen, goes on."""

    windows: list = []

    def setUp(self):
        self.shots, self.grabs = [], []
        looks = itertools.count()

        def shot(rect):                                     # a screen that is never the same twice
            self.shots.append(rect)
            image = QImage(rect.width(), rect.height(), QImage.Format_RGB32)
            image.fill(QColor('#ffffff' if next(looks) % 2 else '#101010'))
            return image

        def grab(screen, window, x, y, width, height):
            self.grabs.append(QRect(x, y, width, height))
            pixmap = QPixmap(width, height)
            pixmap.fill(QColor('#ff0000'))
            return pixmap
        for patch in (mock.patch.object(suitetheme, 'glass_on', lambda: True),
                      mock.patch.object(suitetheme, '_screen_image', shot),
                      mock.patch.object(suitetheme, '_drag_images', lambda native: []),
                      mock.patch.object(suitetheme, '_logical_window', lambda *a: None),
                      mock.patch.object(suitetheme, '_button_down', lambda: False),
                      mock.patch.object(suitetheme, '_apply_glass', lambda window: None),
                      mock.patch.object(suitetheme, '_WATCH_MS', 60),
                      mock.patch.object(suitetheme, '_SETTLE', 0.1),
                      mock.patch.object(QScreen, 'grabWindow', grab)):
            patch.start()
            self.addCleanup(patch.stop)

    def _open(self, flags):
        window = QWidget(None, flags)
        self.windows.append(window)     # kept, as the apps keep theirs: one let go of while its glass still
        self.addCleanup(window.close)   # fades (_keep) can take the process with it
        window.setGeometry(200, 150, 300, 200)
        suitetheme.frost(window, fade=False)
        window.show()
        return window

    def test_a_framed_window_looks_once_as_it_opens(self):
        window = self._open(Qt.Window)
        self.assertEqual(len(self.grabs), 1)
        self.assertIsNotNone(window._suite_bridge, 'the glass it opens over is made from it')
        _wait(500)
        self.assertEqual(self.shots, [], 'not at what is around it, still')
        window.move(230, 170)
        window.resize(340, 230)
        _wait(300)
        self.assertEqual(self.shots, [], 'nor as it moves and changes size')
        suitetheme._refrost_all()                           # as when the look, or light and dark, change
        _wait(300)
        self.assertEqual(self.shots, [], 'nothing of it is drawn from the screen again')
        self.assertIsNone(window._suite_shot, 'so that one shot, 5 MB of a large window, is not kept')
        window.hide()
        window.show()
        self.assertEqual(len(self.grabs), 2, 'opened again, what is behind it now')
        self.assertIsNotNone(window._suite_bridge)
        self.assertEqual(self.shots, [])

    def test_a_window_back_from_the_taskbar_is_not_in_its_own_glass(self):
        """Restored, it is on screen before Qt hears of it: its glass was a blur of itself for over a second."""
        from PySide6.QtGui import QShowEvent

        class Restored(QShowEvent):
            def spontaneous(self):
                return True
        window = self._open(Qt.Window)
        suitetheme._let_go(window)                          # as it was minimised
        with mock.patch.object(suitetheme, '_apply_glass') as glass:
            suitetheme._frosting_filter.eventFilter(window, Restored())
            glass.assert_called_once_with(window)
        self.assertEqual(len(self.grabs), 1, 'the screen is left alone')
        self.assertIsNone(window._suite_bridge)

    def test_a_pop_up_goes_on_looking(self):
        window = self._open(Qt.FramelessWindowHint | Qt.Tool)
        self.assertEqual(len(self.grabs), 1)
        _wait(500)
        self.assertGreater(len(self.shots), 1, 'what is around it changes')
        self.assertIsNotNone(window._suite_shot, 'its glass')
        before = len(self.shots)
        window.move(230, 170)
        _wait(200)
        self.assertGreater(len(self.shots), before, 'and as it moves')


class SmoothResizeTests(unittest.TestCase):
    def test_a_stack_of_pages_answers_for_its_page_in_sight_only(self):
        pages = suitetheme.Pages()
        tall, short = QWidget(), QWidget()
        for page, height in ((tall, 900), (short, 100)):
            QVBoxLayout(page).addWidget(_Tall(height))
            pages.addWidget(page)
        pages.setCurrentWidget(short)
        own = short.layout().totalHeightForWidth(300)               # its words and its margins
        self.assertLess(own, 200)
        self.assertEqual(pages.layout().heightForWidth(300), own, 'the hidden tall page left out')
        self.assertEqual(tall.heightForWidth(300), -1)
        pages.setCurrentWidget(tall)
        self.assertGreater(pages.layout().heightForWidth(300), 900)

    def test_colours_are_kept_not_made_on_every_ask(self):
        self.assertIs(suitetheme.colors(), suitetheme.colors())


class _Tall(QWidget):
    def __init__(self, height: int):
        super().__init__()
        self._height = height
        policy = self.sizePolicy()
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._height


def _wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class GameTests(unittest.TestCase):
    """Keeping quiet while a full-screen game is in front. No game is ever really in front here:
    which window is, is a stand-in."""

    def setUp(self):
        self._key = suitetheme._LOOK_KEY
        suitetheme._LOOK_KEY = TEST_KEY
        self.in_front = False
        self._patch = mock.patch.object(suitetheme, 'game_in_front', lambda: self.in_front)
        self._patch.start()
        suitetheme._check_game()

    def tearDown(self):
        self._patch.stop()
        suitetheme._game_callbacks.clear()
        suitetheme._LOOK_KEY = self._key
        suitetheme._game_quiet = False
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, TEST_KEY)
        except OSError:
            pass

    def test_apps_hear_when_a_game_comes_and_goes(self):
        heard = []
        suitetheme.on_game(heard.append)
        self.assertFalse(suitetheme.quiet_now())
        self.in_front = True
        suitetheme._check_game()
        self.assertTrue(suitetheme.quiet_now())
        suitetheme._check_game()                                # still there: said once
        self.in_front = False
        suitetheme._check_game()
        self.assertEqual(heard, [True, False])

    def test_always_quiet_for_a_game(self):
        suitetheme._set_suite_value('GameQuiet', winreg.REG_DWORD, 0)  # chosen off before the page went
        self.in_front = True
        suitetheme._check_game()
        self.assertTrue(suitetheme.quiet_now(), 'no longer a choice')

    def test_grabbits_downloads_always_slow_down(self):
        suitetheme._set_suite_value('GameDownloads', winreg.REG_SZ, 'pause')
        self.assertEqual(suitetheme.game_downloads(), 'slow')

    def test_the_retired_choices_are_taken_away(self):
        suitetheme._set_suite_value('Motion', winreg.REG_DWORD, 0)
        suitetheme._set_suite_value('GameQuiet', winreg.REG_DWORD, 0)
        suitetheme._set_suite_value('GameDownloads', winreg.REG_SZ, 'keep')
        suitetheme._set_suite_value('Mode', winreg.REG_SZ, 'dark')
        suitetheme.forget_retired_choices()
        for name in ('Motion', 'GameQuiet', 'GameDownloads'):
            self.assertIsNone(suitetheme._suite_value(name), name)
        self.assertEqual(suitetheme._suite_value('Mode'), 'dark', 'what is still chosen stays')
        suitetheme.forget_retired_choices()                     # nothing left to take: fine

    def test_the_glass_takes_no_shots_of_a_game(self):
        window = QWidget()
        window.resize(200, 120)
        self.in_front = True
        suitetheme._check_game()
        with mock.patch.object(suitetheme, '_where', lambda w: self.fail('looked at the screen')):
            suitetheme._capture(window)
            self.assertTrue(suitetheme._capture_later(window, final=True))

    def test_games_are_the_ones_windows_knows(self):
        games = suitetheme._known_games()
        self.assertTrue(all(path == os.path.normcase(path) for path in games))
        self.assertIsInstance(suitetheme._program_of(os.getpid()), str)


class MotionTests(unittest.TestCase):
    """The animations that came with 2026-10-24: parts rising into place, pop-ups fading out and
    progress gliding."""

    def setUp(self):
        self._key = suitetheme._LOOK_KEY
        suitetheme._LOOK_KEY = TEST_KEY
        suitetheme._motion = None

    def tearDown(self):
        suitetheme._LOOK_KEY = self._key
        suitetheme._motion = None
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, TEST_KEY)
        except OSError:
            pass

    def test_they_move_on_once_a_frame_on_the_fastest_screen(self):
        from PySide6.QtCore import QVariantAnimation

        class Screen:
            def __init__(self, rate):
                self.refreshRate = lambda: rate
        with mock.patch.object(suitetheme.QGuiApplication, 'screens', lambda: [Screen(100.0), Screen(280.0)]):
            self.assertEqual(suitetheme.frame_interval(), 3)
        with mock.patch.object(suitetheme.QGuiApplication, 'screens', lambda: [Screen(59.94)]):
            self.assertEqual(suitetheme.frame_interval(), 16, 'as Qt has it')

        def ticks(ms):
            animation = QVariantAnimation()
            animation.setDuration(ms)
            animation.setStartValue(0.0)
            animation.setEndValue(1.0)
            count = [0]
            animation.valueChanged.connect(lambda _: count.__setitem__(0, count[0] + 1))
            loop = QEventLoop()
            animation.finished.connect(loop.quit)
            animation.start()
            loop.exec()
            return count[0]
        suitetheme._honour_timers()             # as install() does: no window here is ever in sight
        try:
            with mock.patch.object(suitetheme, 'frame_interval', lambda: 4):
                suitetheme._frame_rate()
                self.assertGreater(ticks(400), 400 / 16 * 1.6, 'Qt really ticks faster than 60 a second')
        finally:
            suitetheme._frame_rate()

    def test_settings_wheel_never_edits_a_value(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QSlider, QSpinBox
        if not isinstance(app.style(), suitetheme.SuiteStyle):
            suitetheme.install(app)
        window = QWidget()
        page = QWidget()
        page.setObjectName('settings')
        QVBoxLayout(window).addWidget(page)
        self.addCleanup(window.close)
        layout = QVBoxLayout(page)
        controls = [QSlider(Qt.Horizontal), QSpinBox(), QDoubleSpinBox(), QComboBox()]
        for control in controls:
            layout.addWidget(control)
            if isinstance(control, QComboBox):
                control.addItems(['First', 'Second', 'Third'])
                control.setCurrentIndex(1)
            else:
                control.setValue(10)
        window.show()
        app.processEvents()
        for control in controls:
            value = control.currentIndex if isinstance(control, QComboBox) else control.value
            before = value()
            control.setFocus()
            for motion in (True, False):
                for delta, pixels in ((120, 0), (-120, 0), (-15, -8)):
                    with self.subTest(control=type(control).__name__, motion=motion, delta=delta), \
                            mock.patch.object(suitetheme, 'motion_on', return_value=motion):
                        wheel = QWheelEvent(QPointF(5, 5), QPointF(control.mapToGlobal(QPoint(5, 5))),
                                            QPoint(0, pixels), QPoint(0, delta), Qt.NoButton, Qt.NoModifier,
                                            Qt.NoScrollPhase, False)
                        QApplication.sendEvent(control, wheel)
                        self.assertEqual(value(), before)
                        self.assertFalse(wheel.isAccepted(), 'the page must be allowed to scroll')

    def test_the_wheel_leaves_values_alone_on_any_page_that_scrolls(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtWidgets import QScrollArea, QSpinBox
        if not isinstance(app.style(), suitetheme.SuiteStyle):
            suitetheme.install(app)
        for tall, changes in ((2000, False), (40, True)):      # with nothing to scroll, the wheel is the control's
            with self.subTest(tall=tall):
                area = QScrollArea()
                self.addCleanup(area.close)
                page = QWidget()
                page.setFixedSize(150, tall)
                number = QSpinBox(page)
                number.setValue(10)
                area.setWidget(page)
                area.resize(200, 200)
                area.show()
                app.processEvents()
                number.setFocus()
                wheel = QWheelEvent(QPointF(5, 5), QPointF(number.mapToGlobal(QPoint(5, 5))), QPoint(), QPoint(0, 120),
                                    Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
                QApplication.sendEvent(number, wheel)
                self.assertEqual(number.value() != 10, changes)

    def test_the_wheel_glides(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtWidgets import QListWidget, QScrollArea
        suitetheme.install(app) if suitetheme._wheels_filter is None else None
        area = QScrollArea()
        inside = QWidget()
        inside.setFixedSize(300, 3000)
        area.setWidget(inside)
        area.resize(320, 300)
        area.show()
        app.processEvents()
        bar = area.verticalScrollBar()

        def wheel(widget, y=-120, pixels=QPoint(0, 0), modifiers=Qt.NoModifier):
            event = QWheelEvent(QPointF(20, 20), QPointF(20, 20), pixels, QPoint(0, y), Qt.NoButton,
                                modifiers, Qt.NoScrollPhase, False)
            QApplication.sendEvent(widget, event)
            return event
        step = QApplication.wheelScrollLines() * bar.singleStep()
        wheel(area.viewport())
        self.assertLess(bar.value(), step, 'not there at once')
        _wait(suitetheme.SCROLL_MS // 3)
        self.assertTrue(0 < bar.value() < step, 'on its way')
        wheel(area.viewport())                      # a second notch, while the first glides
        _wait(suitetheme.SCROLL_MS + 120)
        self.assertEqual(bar.value(), 2 * step, 'both notches, as Qt goes: no further, no less')
        bar.setValue(0)
        wheel(area.viewport(), pixels=QPoint(0, -40), y=-40)
        self.assertGreater(bar.value(), 0, "a touchpad's own smooth scrolling: Qt's, at once")
        bar.setValue(0)
        wheel(area.viewport(), y=120)
        _wait(60)
        self.assertEqual(bar.value(), 0, 'at the top, up: nothing, and the wheel goes on to what holds it')
        wheel(area.viewport())
        _wait(40)
        bar.setValue(1000)                          # moved meanwhile (a jump to an item, say)
        _wait(suitetheme.SCROLL_MS)
        self.assertEqual(bar.value(), 1000, 'the glide gives way')
        rows = QListWidget()
        rows.addItems([f'Row {n}' for n in range(200)])
        rows.resize(200, 200)
        rows.show()
        app.processEvents()
        wheel(rows.viewport())
        _wait(suitetheme.SCROLL_MS + 120)
        self.assertEqual(rows.verticalScrollMode(), rows.ScrollMode.ScrollPerPixel, 'a list by the pixel')
        self.assertEqual(rows.verticalScrollBar().value(), QApplication.wheelScrollLines() * rows.sizeHintForRow(0),
                         'three rows a notch, as before - from the first notch on')
        with mock.patch.object(suitetheme, 'motion_on', lambda: False):
            bar.setValue(0)
            wheel(area.viewport())
            self.assertEqual(bar.value(), step, 'animations off: at once, as Qt does it')
        area.close()
        rows.close()

    def test_a_button_brightens_under_the_pointer_in_frosted(self):
        from PySide6.QtCore import QEvent, QPointF
        from PySide6.QtGui import QEnterEvent
        with mock.patch.object(suitetheme, 'motion_on', lambda: True):
            window = QWidget()
            button = QPushButton('Open', window)
            button.resize(100, 32)
            suitetheme.frost(window)
            window.show()
            app.processEvents()
            plain = button.grab().toImage()
            from PySide6.QtGui import QHoverEvent
            QApplication.sendEvent(button, QHoverEvent(QEvent.HoverEnter, QPointF(50, 16), QPointF(50, 16), QPointF(-1, -1)))
            state = getattr(button, suitetheme._LIGHT)
            self.assertLess(state['hover'], 0.5, 'not at once')
            _wait(250)
            self.assertAlmostEqual(state['hover'], 1.0, places=2)
            self.assertNotEqual(button.grab().toImage(), plain, 'drawn lighter')
            QApplication.sendEvent(button, QHoverEvent(QEvent.HoverLeave, QPointF(-1, -1), QPointF(-1, -1), QPointF(50, 16)))
            _wait(400)
            self.assertLess(state['hover'], 0.01, 'and back')
            window.close()

    def test_menus_and_lists_slide_open_with_animations_on(self):
        with mock.patch.object(suitetheme, 'motion_on', lambda: True):
            suitetheme._ui_effects()
            self.assertTrue(QApplication.isEffectEnabled(Qt.UI_AnimateCombo))
            self.assertTrue(QApplication.isEffectEnabled(Qt.UI_FadeMenu))
        with mock.patch.object(suitetheme, 'motion_on', lambda: False):
            suitetheme._ui_effects()
            self.assertFalse(QApplication.isEffectEnabled(Qt.UI_AnimateMenu))
        suitetheme._ui_effects()

    def test_a_windows_parts_rise_into_place_one_after_another(self):
        window = QWidget()
        layout = QVBoxLayout(window)
        parts = [QPushButton(f'Part {n}') for n in range(3)]
        for part in parts:
            layout.addWidget(part)
        suitetheme.frost(window)
        window.show()
        app.processEvents()
        effects = [part.graphicsEffect() for part in parts]
        self.assertTrue(all(isinstance(e, suitetheme._Rise) for e in effects), 'each comes in')
        _wait(80)
        self.assertGreater(effects[0].step, effects[2].step, 'the first is further along')
        where = [part.pos() for part in parts]
        _wait(500)
        self.assertEqual([part.graphicsEffect() for part in parts], [None] * 3, 'and is left as it was')
        self.assertEqual([part.pos() for part in parts], where, 'drawn so, never moved')
        window.close()

    def test_a_pages_sections_rise_as_it_comes_up(self):
        from PySide6.QtWidgets import QFrame, QStackedWidget
        window = QWidget()
        stack = QStackedWidget()
        QVBoxLayout(window).addWidget(stack)
        stack.addWidget(QWidget())
        page = QWidget()
        sections = []
        for _ in range(2):
            frame = QFrame()
            frame.setObjectName('section')
            QVBoxLayout(page).addWidget(frame) if not sections else page.layout().addWidget(frame)
            sections.append(frame)
        stack.addWidget(page)
        suitetheme.frost(window)
        window.show()
        _wait(500)
        stack.setCurrentIndex(1)
        self.assertTrue(all(isinstance(s.graphicsEffect(), suitetheme._Rise) for s in sections))
        window.close()

    def test_a_rising_part_is_drawn_lower_and_fainter(self):
        window = QWidget()
        window.resize(60, 70)
        window.setStyleSheet('background: white')
        part = QWidget(window)
        part.setGeometry(0, 0, 40, 40)
        part.setStyleSheet('background: red')
        effect = suitetheme._Rise(part, 10)
        part.setGraphicsEffect(effect)
        effect.step = 0.5
        window.show()
        app.processEvents()
        picture = window.grab().toImage()
        self.assertEqual(picture.pixelColor(20, 2), QColor('white'), 'its top is lower')
        faint = picture.pixelColor(20, 25)
        self.assertTrue(faint.red() == 255 and 100 < faint.green() < 160, f'half there: {faint.name()}')
        window.close()

    def test_a_pop_up_fades_out_then_closes(self):
        window = QWidget(None, Qt.FramelessWindowHint | Qt.Tool)
        window.resize(100, 60)
        window.show()
        app.processEvents()
        closed = []
        suitetheme.fade_out(window, lambda: (closed.append(True), window.hide()))
        suitetheme.fade_out(window)                             # asked again meanwhile: once is enough
        self.assertTrue(window.isVisible(), 'still there, fading')
        _wait(300)
        self.assertEqual(closed, [True])
        self.assertFalse(window.isVisible())
        self.assertEqual(window.windowOpacity(), 1.0, 'ready to be shown again')

    def test_at_once_with_animations_off(self):
        suitetheme._motion = False                          # Windows' animation effects off
        window = QWidget(None, Qt.FramelessWindowHint | Qt.Tool)
        window.show()
        app.processEvents()
        suitetheme.fade_out(window)
        self.assertFalse(window.isVisible())

    def test_progress_glides_forward_and_jumps_back(self):
        from PySide6.QtWidgets import QProgressBar
        window = QWidget()
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(0)
        QVBoxLayout(window).addWidget(bar)
        suitetheme.frost(window)
        window.show()
        app.processEvents()
        bar.setValue(80)
        app.processEvents()
        self.assertLess(bar.value(), 80, 'on its way')
        _wait(450)
        self.assertEqual(bar.value(), 80, 'and there')
        bar.setValue(10)
        self.assertEqual(bar.value(), 10, 'going back is at once')
        window.close()



class SerifTests(unittest.TestCase):
    def test_headings_are_geist_serif(self):
        self.assertEqual(suitetheme.serif(20).family(), 'Geist Serif')
        self.assertEqual(suitetheme.serif(20).pointSizeF(), 20)

    def test_without_the_file_headings_are_segoe(self):
        with mock.patch.object(suitetheme, '_serif', ['']):
            self.assertEqual(suitetheme.serif(17).weight(), QFont.DemiBold)


class ScaleTests(unittest.TestCase):
    """The suite's one scale of text, gaps and timings (2026-11-01)."""

    def test_roles(self):
        self.assertEqual(suitetheme.text('body').pointSizeF(), suitetheme.TYPE['body'])
        self.assertEqual(suitetheme.text('title').family(), 'Geist Serif')
        self.assertNotEqual(suitetheme.text('caption').family(), 'Geist Serif')
        self.assertLess(suitetheme.QUICK, suitetheme.STEADY)
        self.assertLess(suitetheme.STEADY, suitetheme.GENTLE)
        self.assertTrue(all(step % 4 == 0 for step in suitetheme.SPACE))

    def test_figures_are_one_width(self):
        from PySide6.QtGui import QFontMetricsF
        metrics = QFontMetricsF(suitetheme.font(9.5))
        self.assertEqual({round(metrics.horizontalAdvance(d), 2) for d in '0123456789'}.__len__(), 1)


class WallTests(unittest.TestCase):
    def test_tint_leans_to_the_wallpaper(self):
        with mock.patch.object(suitetheme, '_wall', None):
            self.assertEqual(suitetheme.walled(QColor(255, 255, 255, 80)), QColor(255, 255, 255, 80))
        with mock.patch.object(suitetheme, '_wall', QColor('#3366cc')):
            tinted = suitetheme.walled(QColor(255, 255, 255, 80))
            self.assertEqual(tinted.alpha(), 80)
            self.assertGreater(tinted.blue(), tinted.red())       # blue-ish, still nearly white
            self.assertGreater(tinted.lightnessF(), 0.9)
            dark = suitetheme.walled(QColor(10, 10, 12, 112))
            self.assertLess(dark.lightnessF(), 0.15)

    def test_no_wallpaper_read_offscreen(self):
        with mock.patch.object(suitetheme, '_wall', None), mock.patch.object(suitetheme, '_suite_changed') as changed:
            suitetheme._look_at_wall()
            changed.assert_not_called()


class WallReadTests(unittest.TestCase):
    def test_a_pictures_colour_whatever_its_format(self):
        folder = Path(tempfile.mkdtemp(prefix='suite-wall-'))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        picture = QImage(640, 400, QImage.Format_RGB32)
        picture.fill(QColor('#3366cc'))
        for name in ('wall.png', 'wall.jpg', 'wall.bmp'):       # JPEG decodes small; the others don't
            self.assertTrue(picture.save(str(folder / name)))
            colour = suitetheme._wall_colour(str(folder / name))
            for have, want in zip(colour.getRgb()[:3], (0x33, 0x66, 0xcc)):
                self.assertLessEqual(abs(have - want), 3, name)
        self.assertIsNone(suitetheme._wall_colour(str(folder / 'gone.png')))

    def test_read_off_the_windows_thread_and_a_late_older_answer_is_dropped(self):
        with mock.patch.object(suitetheme, '_wall', None), mock.patch.object(suitetheme, '_wall_asked', 2), \
                mock.patch.object(suitetheme, '_suite_changed') as changed:
            reader = suitetheme._WallReader()
            thread = threading.Thread(target=reader.read, args=(1, 'no such file'))
            suitetheme._set_wall(2, QColor('red'))
            thread.start()
            thread.join()
            _wait(50)
            self.assertEqual(suitetheme._wall, QColor('red'))
            changed.assert_called_once()


class NoOutlineTests(unittest.TestCase):
    def test_no_focus_rectangle_is_drawn(self):
        from unittest.mock import MagicMock
        from PySide6.QtWidgets import QStyle, QStyleOption
        painter = MagicMock()
        suitetheme.SuiteStyle().drawPrimitive(QStyle.PE_FrameFocusRect, QStyleOption(), painter)
        painter.assert_not_called()

    def test_nothing_rings_what_the_keyboard_reaches(self):
        self.assertFalse(hasattr(suitetheme, '_Focus'))
        self.assertFalse(hasattr(suitetheme, '_Ring'))


class PopupTests(unittest.TestCase):
    """A box's list of choices on a glass window is solid: the see-through colours of the window's
    boxes came out black in the list, which Windows draws no glass under (Dropshift's video
    editor, 2026-11-28: every dropdown a tall black box)."""

    def test_a_box_on_glass_opens_a_solid_readable_list(self):
        from PySide6.QtWidgets import QAbstractItemView, QComboBox
        suitetheme.install(app) if suitetheme._wheels_filter is None else None
        for dark in (False, True):
            with mock.patch.object(suitetheme, 'glass_on', lambda: True), \
                    mock.patch.object(suitetheme, 'is_dark', lambda: dark):
                window = QWidget()
                window.setPalette(suitetheme._glass_palette(window.palette()))
                box = QComboBox(window)
                box.addItems(['Off', 'Free', '16:9'])
                window.show()
                self.assertLess(box.palette().color(suitetheme.QPalette.Base).alpha(), 255)   # see-through on glass
                popup = box.view().window()
                # solid before it opens: Qt's slide-open is a picture of the list taken before it shows
                for widget in (popup, box.view()):
                    self.assertEqual(widget.palette().color(suitetheme.QPalette.Base).alpha(), 255)
                box.setPalette(suitetheme._glass_palette(box.palette()))      # the box hands it its own again
                self.assertEqual(popup.palette().color(suitetheme.QPalette.Base).alpha(), 255)
                self.assertEqual(popup.grab().toImage().pixelColor(popup.width() // 2, 2).alpha(), 255)
                box.showPopup()
                app.processEvents()
                popup = box.view().window()
                self.assertTrue(popup.isVisible())
                for widget in (popup, box.view()):
                    palette = widget.palette()
                    ground, words = palette.color(palette.ColorRole.Base), palette.color(palette.ColorRole.Text)
                    self.assertEqual(ground.alpha(), 255)
                    self.assertEqual(palette.color(palette.ColorRole.Window).alpha(), 255)
                    self.assertGreater(abs(ground.lightness() - words.lightness()), 120)
                box.hidePopup()
                window.close()


class PressTests(unittest.TestCase):
    def test_a_pressed_button_gives_and_keeps_its_words(self):
        window = QWidget()
        window.setStyleSheet('QWidget { background: #3a5560; } QPushButton { color: white; }')
        layout = QVBoxLayout(window)
        button = QPushButton('Press')
        button.setFixedSize(120, 34)
        layout.addWidget(button)
        window.resize(160, 60)
        button.installEventFilter(suitetheme._lights())
        state = suitetheme._Light._state(button)
        plain = button.grab().toImage()
        with mock.patch.object(suitetheme, 'motion_on', return_value=True):
            state['press'] = 1.0
            suitetheme._sink(button, True)
            effect = button.graphicsEffect()
            self.assertIsInstance(effect, suitetheme._Sink)
            self.assertLess(effect.scale(), 1.0)
            self.assertGreater(effect.scale(), 0.95)
            pressed = window.grab().toImage()
            # its words are still drawn (0.1.52 lost them): light pixels in the button's middle
            centre = button.geometry().center()
            self.assertTrue(any(QColor(pressed.pixel(x, centre.y())).lightness() > 180
                                for x in range(centre.x() - 20, centre.x() + 20)))
            state['press'] = 0.0
            suitetheme._sink(button, False)
            self.assertIsNone(button.graphicsEffect())
        self.assertFalse(plain.isNull())
        window.close()

    def test_a_menu_button_lets_go_once_its_menu_closes(self):
        """A ⋯ button opens its menu as it is pressed, so its release goes to the menu: it stayed
        shaded and lit after the menu closed, with the pointer long gone."""
        from PySide6.QtCore import QEvent, QPoint, QPointF
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtWidgets import QMenu
        window = QWidget()
        button = QToolButton(window)
        button.resize(28, 20)
        menu = QMenu(button)
        menu.addAction('Release notes')
        button.setMenu(menu)
        button.installEventFilter(suitetheme._lights())
        window.show()
        app.processEvents()
        elsewhere = button.mapToGlobal(QPoint(400, 400))
        with mock.patch.object(suitetheme, 'motion_on', return_value=True), \
                mock.patch.object(suitetheme.QCursor, 'pos', return_value=elsewhere):
            state = suitetheme._Light._state(button)
            state['hover'] = 1.0
            button.setAttribute(Qt.WA_UnderMouse, True)
            press = QMouseEvent(QEvent.MouseButtonPress, QPointF(14, 10), QPointF(14, 10), Qt.LeftButton,
                                Qt.LeftButton, Qt.NoModifier)
            suitetheme._lights().eventFilter(button, press)     # as the press opens the menu
            _wait(200)
            self.assertGreater(state['press'], 0.5)
            menu.aboutToHide.emit()                             # the menu closes: no release ever comes
            _wait(600)
            self.assertLess(state['press'], 0.01, 'eased back as if let go')
            self.assertLess(state['hover'], 0.01, 'and no longer lit, the pointer being elsewhere')
            self.assertFalse(button.testAttribute(Qt.WA_UnderMouse))
        window.close()


class GlideTests(unittest.TestCase):
    def test_a_gliding_window_cuts_one_glass_until_it_rests(self):
        """The edge panel is not repainted as it slides, so every part of it repainted on the way (an
        icon, the dots) has to get the same glass as the rest: cut for each place as it went, they
        showed as bands of other glass across it (Hanami 0.1.90)."""
        from PySide6.QtCore import QPoint
        window = QWidget(None, Qt.FramelessWindowHint | Qt.Tool)
        window.resize(140, 380)
        window.move(600, 200)
        window.show()
        app.processEvents()
        shot = QPixmap(460, 700)
        shot.fill(QColor('#808080'))
        painter = QPainter(shot)
        for y in range(0, 700, 20):
            painter.fillRect(0, y, 460, 10, QColor('#202020'))
        painter.end()
        suitetheme._took(window, shot, window.mapToGlobal(QPoint(-160, -160)), None)   # taken where it rests
        resting = suitetheme._lens_for(window).toImage()
        window._suite_gliding = True
        window.move(700, 211)                   # part way through its slide
        app.processEvents()
        self.assertEqual(suitetheme._lens_for(window).toImage(), resting, 'the glass it will have at rest')
        window._suite_gliding = False
        self.assertNotEqual(suitetheme._lens_for(window).toImage(), resting, 'and its own place once it stops')
        window.close()


class MemoryTests(unittest.TestCase):
    def test_a_hidden_window_keeps_no_glass_pictures(self):
        """A settings window, card or panel put away let go of the screen behind it, its cut glass,
        its bridge and its scaled backdrop - each taken or made again as it shows."""
        window = QWidget()
        suitetheme.frost(window)
        window.show()
        app.processEvents()
        for name in suitetheme._HELD_PICTURES:
            setattr(window, name, QPixmap(400, 300))
        window.hide()
        app.processEvents()
        for name in suitetheme._HELD_PICTURES:
            self.assertIsNone(getattr(window, name), name)
        window.show()                                   # and it shows again as it was
        app.processEvents()
        self.assertTrue(window.isVisible())
        window.close()


class IconTests(unittest.TestCase):
    def test_one_set(self):
        from hanami.ui import suiteicons
        for name in ('gear', 'speaker', 'headphones', 'mic', 'mic_off', 'sliders', 'check', 'info', 'trash'):
            self.assertFalse(suiteicons.pixmap(name, '#c2255c', 18).isNull(), name)
        self.assertTrue(suiteicons.pixmap('no such icon', '#000000').isNull())


class PlaceTests(unittest.TestCase):
    def test_offscreen_windows_keep_no_place(self):
        self.assertIsNone(suitetheme._place_name(QWidget()))      # tests never write the person's registry


class RestTests(unittest.TestCase):
    """An app none of whose windows are in use, and whose windows stay as they are, gives its unused
    memory back after _REST_AFTER, and again only every _REST_AGAIN; any use starts the wait over."""

    class App:
        def __init__(self):
            self.active, self.shown = None, []

        def activeWindow(self):
            return self.active

        def activePopupWidget(self):
            return None

        def topLevelWidgets(self):
            return self.shown

    def test_gives_back_after_rest_only(self):
        from unittest import mock
        from hanami.ui import suitetheme as theme
        app = self.App()
        theme._rest_state.update(seen=None, since=0.0, trimmed=0.0)
        with mock.patch.object(theme, 'give_back_memory') as give:
            self.assertFalse(theme._rest_tick(app, 100.0))            # first look: the wait starts
            self.assertFalse(theme._rest_tick(app, 120.0))
            self.assertTrue(theme._rest_tick(app, 131.0))
            self.assertFalse(theme._rest_tick(app, 200.0))            # given back already
            self.assertTrue(theme._rest_tick(app, 131.0 + theme._REST_AGAIN))
            app.active = object()                                     # a window in use: nothing
            self.assertFalse(theme._rest_tick(app, 2000.0))
            self.assertFalse(theme._rest_tick(app, 2100.0))
            app.active = None
            self.assertFalse(theme._rest_tick(app, 2110.0))
            self.assertTrue(theme._rest_tick(app, 2141.0))
            self.assertEqual(give.call_count, 3)


class RestyledFontTests(unittest.TestCase):
    def test_words_keep_their_size_when_styled_again(self):
        """Two seconds after each start all words shrank from the window's 10 pt to the app's 9 (2026-12-28)."""
        window = QWidget()
        self.addCleanup(window.close)
        own, large = suitetheme.font(app.font().pointSizeF() + 1), suitetheme.font(app.font().pointSizeF() + 6)
        window.setFont(own)
        card = QFrame(window)
        rows = QVBoxLayout(card)
        parts = [QPushButton('Browse apps'), QPushButton('All apps'), QLabel('Pinned'), QCheckBox('Start'), QLabel('Title')]
        for part in parts:
            rows.addWidget(part)
        parts[0].setProperty('role', 'primary')
        parts[4].setFont(large)
        color = ['red']
        suitetheme.restyle(window, lambda: 'QLabel { color: %s; } QPushButton[role="primary"] { font-weight: 600; }' % color[0])
        window.show()
        app.processEvents()

        def fonts():
            return [(part.font().families(), part.font().pointSizeF(), part.font().weight()) for part in (card, *parts)]
        shown = fonts()
        self.assertEqual([size for _, size, _ in shown], [own.pointSizeF()] * 5 + [large.pointSizeF()])
        self.assertEqual(shown[1][2], QFont.DemiBold)
        for color[0] in ('blue', 'green', 'green'):
            suitetheme._restyle_now(window)
            app.processEvents()
            self.assertEqual(fonts(), shown)
        parts[0].setProperty('role', None)              # no longer the main one: no longer bold
        suitetheme._restyle_now(window)
        self.assertEqual(parts[0].font().weight(), QFont.Normal)


class PictureTile(QPushButton):
    def __init__(self, parent):
        super().__init__(parent)
        self.icon = self.menu = self.text = QLabel('part', self)


class KeptDrawingTests(unittest.TestCase):
    """Words laid out once and buttons and cards drawn from kept pictures (draw_text, _paint_once): what they
    come to is what Qt draws, pixel for pixel, as the flower under a window has them drawn ten times a second."""

    def test_words_are_drawn_as_qt_draws_them(self):
        fonts = [suitetheme.font(size, weight) for size in (9, 9.75, 13) for weight in (QFont.Normal, QFont.DemiBold)]
        texts = ('Chosen folder', 'Chosen folder ', 'A longer line that has to wrap somewhere, twice maybe', 'one\ntwo is longer\n3',
                 '', 'R&D && more', '\u05e9\u05dc\u05d5\u05dd world', 'tab\there', 'file \U0001f338.pdf')
        ways = [int(across | down) | int(more) for across in (Qt.AlignLeft, Qt.AlignHCenter, Qt.AlignRight)
                for down in (Qt.AlignTop, Qt.AlignVCenter, Qt.AlignBottom)
                for more in (0, Qt.TextWordWrap, Qt.TextSingleLine, Qt.TextShowMnemonic)]
        suitetheme._laid.clear()
        for font, text, flags in itertools.product(fonts, texts, ways):
            for room, ratio in ((QRectF(3.4, 2.3, 120, 17.4), 1.25), (QRectF(0, 0, 200, 60), 1)):
                drawn = []
                for draw in (QPainter.drawText, suitetheme.draw_text, suitetheme.draw_text):      # laid out, then kept
                    image = QImage(int(230 * ratio), int(80 * ratio), QImage.Format_ARGB32_Premultiplied)
                    image.setDevicePixelRatio(ratio)
                    image.fill(QColor(30, 40, 50, 120))
                    painter = QPainter(image)
                    painter.setFont(font)
                    painter.setPen(QColor(240, 230, 220, 210))
                    draw(painter, room, flags, text)
                    painter.end()
                    drawn.append(image)
                self.assertTrue(drawn[0] == drawn[1] == drawn[2], (text, hex(flags), font.pointSizeF(), ratio))
        self.assertTrue(any(kept[0] is not None for kept in suitetheme._laid.values()), 'some are kept')

    SHEET = ('QFrame#card { background: rgba(255, 255, 255, 40); border: 1px solid rgba(0, 0, 0, 60); border-radius: %dpx; }'
             ' QPushButton { background: rgba(255, 209, 220, 90); border-radius: %dpx; }')

    def _window(self, bend=0):
        window = QWidget()
        window.setStyleSheet(self.SHEET % (bend, bend // 2))
        card = QFrame(window)
        card.setObjectName('card')
        card.setGeometry(11, 13, 300, 160)
        rows = QVBoxLayout(card)
        button, box = QPushButton('Open the folder'), QCheckBox('Start with Windows')
        rows.addWidget(button)
        rows.addWidget(box)
        art = QPixmap(16, 16)                       # brought to size as it is drawn, beside words in the middle
        art.fill(Qt.transparent)
        painter = QPainter(art)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor('#a61e4d'))
        painter.drawEllipse(2, 3, 12, 10)
        painter.end()
        marked = QPushButton(QIcon(art), 'Add website')
        rows.addWidget(marked)
        window._style = suitetheme.SuiteStyle()
        for part in (window, card, button, box, marked):
            part.setStyle(window._style)
        window.resize(330, 200)
        suitetheme._animate_parts(window)
        window.show()
        app.processEvents()                         # nothing is painted before
        return window, card, button, box

    def test_a_button_with_a_part_named_as_one_of_qts_methods(self):
        """Hanami's home tiles keep their picture as self.icon: calling that ended the app (2026-12-28)."""
        window, _card, _button, _box = self._window()
        self.addCleanup(window.close)
        tile = PictureTile(window)
        tile.setGeometry(20, 176, 80, 20)
        tile.setStyle(window._style)
        suitetheme._animate_parts(window)
        tile.show()
        self.assertIn(tile, self._painted_like_its_style(window, 'tile'), 'kept, as any button')

    def _painted_like_its_style(self, window, what):
        """Painted often enough to be kept, then the same picture with nothing kept."""
        for part in (window, *window.findChildren(QWidget)):
            if hasattr(part, suitetheme._ONCE):
                delattr(part, suitetheme._ONCE)
        with mock.patch.object(suitetheme, '_ONCE_AFTER', (1, -1)), mock.patch.object(suitetheme, '_ONCE_EVERY', -1):
            for _ in range(3):
                window.repaint()
            kept = window.backingStore().paintDevice().copy()
            made = [part for part in window.findChildren(QWidget) if getattr(part, suitetheme._ONCE, [None] * 4)[3]]
        with mock.patch.object(suitetheme, '_draw_once', lambda *a: ()):
            for part in window.findChildren(QWidget):
                if hasattr(part, suitetheme._ONCE):
                    delattr(part, suitetheme._ONCE)
            window.repaint()
            window.repaint()
            self.assertEqual(kept, window.backingStore().paintDevice().copy(), what)
        return made

    def test_a_button_a_box_and_a_card_look_as_their_style_draws_them(self):
        window, card, button, box = self._window()
        self.addCleanup(window.hide)
        made = self._painted_like_its_style(window, 'at rest')
        self.assertIn(card, made)
        self.assertIn(button, made)
        self.assertGreater(len(made), 2, 'the button with an icon too')
        window.setStyleSheet(self.SHEET % (14, 8))      # (at 100% Qt's round corners go over some pixels twice: not kept)
        self._painted_like_its_style(window, 'round')
        for what, change in (('other words', lambda: button.setText('Other words')), ('pressed', lambda: button.setDown(True)),
                             ('disabled', lambda: button.setEnabled(False)), ('ticked', lambda: box.setChecked(True)),
                             ('another size', lambda: card.resize(257, 131)), ('another place', lambda: card.move(20, 9)),
                             ('another sheet', lambda: window.setStyleSheet('QFrame#card { background: #806040; }'))):
            change()
            app.processEvents()
            self._painted_like_its_style(window, what)

    def test_bold_words_are_as_large_as_the_buttons_own(self):
        window, _card, button, _box = self._window()
        self.addCleanup(window.hide)
        font = QFont(app.font())
        font.setPointSizeF(font.pointSizeF() + 5)           # its own, not the app's
        button.setFont(font)
        window.setStyleSheet('QPushButton { background: rgba(255, 209, 220, 90); font-weight: 600; }')
        self.assertIn(button, self._painted_like_its_style(window, 'bold'))

    def test_a_button_of_words_alone_is_kept_too(self):
        window, _card, button, _box = self._window()
        self.addCleanup(window.hide)
        window.setStyleSheet('QPushButton { background: transparent; border: none; }')
        self.assertIn(button, self._painted_like_its_style(window, 'words alone'))

    def test_a_card_scrolled_out_of_its_window(self):
        window, card, *_ = self._window()
        self.addCleanup(window.hide)
        window.setStyleSheet(self.SHEET % (14, 8))
        with mock.patch('traceback.print_exc') as told:
            for y in (-60, -80, -150):
                card.move(11, y)
                self._painted_like_its_style(window, y)
            told.assert_not_called()

    def test_a_card_at_a_scale_of_ones_own_is_left_to_its_style(self):
        window, card, *_ = self._window()
        self.addCleanup(window.hide)
        for ratio, kept in ((1.0, True), (1.1, False), (1.35, False)):
            self.assertEqual(bool(suitetheme._draw_once(card, QFrame, ratio, 11 * ratio, 13 * ratio)), kept, ratio)

    def test_what_draws_nothing_or_fails_is_left_to_its_style(self):
        window, card, *_ = self._window()
        self.addCleanup(window.hide)
        window.setStyleSheet('')                                    # a frame with nothing to draw
        self._painted_like_its_style(window, 'bare')
        with mock.patch.object(suitetheme, '_Paper', side_effect=ValueError), mock.patch('traceback.print_exc') as told:
            window.setStyleSheet('QFrame#card { background: #806040; }')
            self._painted_like_its_style(window, 'failing')
            self.assertTrue(told.called)


if __name__ == '__main__':
    unittest.main(verbosity=2)
