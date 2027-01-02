"""Hanami's own windows: every control has a name, the search says what it leaves out and can be worked
from the keyboard, no focus outlines, and nothing is wider than a small window. Offscreen."""

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as Bag
from unittest.mock import patch

WORK = Path(tempfile.mkdtemp(prefix='hanami-access-'))
os.environ.update(QT_QPA_PLATFORM='offscreen', HANAMI_SETTINGS=str(WORK / 'hanami.ini'),
                  HANAMI_FEEL_LOG=str(WORK / 'feel.log'))
APP = Path(__file__).resolve().parents[1] / 'app'
sys.path.insert(0, str(APP))

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QAccessible, QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QScrollArea, QToolButton, QWidget  # noqa: E402

qt = QApplication.instance() or QApplication([])

from hanami import releases  # noqa: E402
from hanami.ui import suitetheme, theme  # noqa: E402
from hanami.ui.launcher import CardState, LauncherWindow  # noqa: E402
from hanami.ui.management import AppManager  # noqa: E402
from hanami.ui.pins import Pin  # noqa: E402
from hanami.ui.settings import SettingsWindow  # noqa: E402

theme.install(qt)
EXE = Path('Example.exe')
LONG = 'A folder with a name far too long to stand beside its own Remove button in a small window'


def settle():
    for _ in range(4):
        qt.processEvents()


def unnamed(window):
    """The controls that take the keyboard and tell a screen reader nothing."""
    out = []
    for widget in window.findChildren(QWidget):
        if not widget.focusPolicy() & Qt.TabFocus or isinstance(widget, QScrollArea):
            continue
        interface = QAccessible.queryAccessibleInterface(widget)
        if not (interface and interface.text(QAccessible.Text.Name).strip()):
            out.append(f'{type(widget).__name__} {widget.objectName()} in {type(widget.parentWidget()).__name__}')
        elif isinstance(widget, QToolButton) and not widget.text() and not widget.toolTip() \
                and widget.objectName().startswith(('settings', 'more')):
            out.append(f'no tooltip: {widget.accessibleName()}')
    return out


class LauncherContrastTests(unittest.TestCase):
    """Exercise the actual Qt stylesheet, including glass normally disabled offscreen."""

    def check_text(self, panel, rect, dark, label):
        # Composite over the opposite desktop colour. Sample inside the control,
        # excluding borders and icons, and require more than a few bright specks.
        image = QImage(panel.size(), QImage.Format_RGB32)
        image.fill(Qt.white if dark else Qt.black)
        panel.render(image, QPoint())
        background = suitetheme._relative(image.pixelColor(rect.left(), rect.center().y()))
        readable = 0
        for y in range(rect.top(), rect.bottom() + 1):
            for x in range(rect.left(), rect.right() + 1):
                ink = suitetheme._relative(image.pixelColor(x, y))
                if suitetheme._contrast(ink, background) >= suitetheme.WORDS_READ:
                    readable += 1
                    if readable >= 10:
                        return
        self.fail(f'{label} has too few readable pixels against its rendered background')

    def test_library_contrast(self):
        for dark in (True, False):
            for glass in (True, False):
                with patch.object(suitetheme, '_glass', glass), patch.object(
                        suitetheme, '_system_dark', return_value=dark):
                    window = LauncherWindow()
                    try:
                        window.resize(916, 500)
                        window.show()
                        window.library('Updates')
                        settle()
                        self.assertTrue(window.empty.isVisible())
                        for child in (window.no_results, window.widen):
                            with self.subTest(dark=dark, glass=glass, label=child.text()):
                                self.check_text(window.empty, child.geometry().adjusted(4, 5, -4, -5),
                                                dark, child.text())
                        window.library('All')
                        window.search.setText('down')
                        settle()
                        rows = window.shortcuts
                        self.assertTrue(rows.isVisible())
                        self.assertEqual(rows.currentRow(), -1)
                        row = rows.visualItemRect(rows.item(0)).translated(rows.viewport().pos())
                        with self.subTest(dark=dark, glass=glass, label='Search shortcut'):
                            self.check_text(rows, row.adjusted(32, 4, -8, -4), dark, 'Search shortcut')
                    finally:
                        window.close()
                        window.deleteLater()
                        settle()

    def test_primary_button_fill_ink_and_corners(self):
        for dark in (True, False):
            for glass in (True, False):
                with self.subTest(dark=dark, glass=glass), patch.object(
                        suitetheme, '_glass', glass), patch.object(suitetheme, '_system_dark', return_value=dark):
                    window = SettingsWindow([], True, (True, True, True), embedded=True)
                    try:
                        window.resize(755, 540)
                        window.show_hanami_update('9.9.9', False)
                        window.show()
                        window.open_page('Updates')
                        settle()
                        button = window.update_now
                        image = QImage(button.size(), QImage.Format_ARGB32_Premultiplied)
                        image.fill(Qt.transparent)
                        button.render(image, QPoint(), renderFlags=QWidget.RenderFlag.DrawChildren)
                        self.assertEqual(image.pixelColor(8, image.height() // 2).name(), '#ffd1dc')
                        self.assertEqual(button.palette().buttonText().color().name(), '#701836')
                        for x in (0, image.width() - 1):
                            for y in (0, image.height() - 1):
                                self.assertEqual(image.pixelColor(x, y).alpha(), 0)
                    finally:
                        window.close()
                        window.deleteLater()
                        settle()


class AccessTests(unittest.TestCase):
    def setUp(self):
        self.window = LauncherWindow()
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close)
        self.window.cards['Keytap'].show_state(CardState(exe=EXE, version='1.0', latest='1.1', update=True))
        self.window.resize(560, 400)
        self.window.show()
        self.window.go_home()
        self.window.activateWindow()
        settle()

    def settings(self):
        made = SettingsWindow(['Keytap'], True, (True, True, False), sound=(True, 'Ctrl+Alt+S'),
                              text=(True, 'Ctrl+Alt+T'), pinned=[Pin('folder', 'D:/' + LONG, LONG)],
                              voice=(True, 'm', 1), embedded=True)
        name = 'Speakers (a sound card with a name that goes on and on)'
        made.show_outputs([Bag(id='a', name=name)], {'speakers': ('a', name)})
        made.show_available({'Keytap': '1.1', 'Dropshift': '2.0', 'Noise suppression': '1.5', 'Hanami': '9.9.9'},
                            {'Keytap': 'Running', 'Dropshift': ''})
        made.show_hanami_update('9.9.9', False)
        return made

    def test_every_control_has_a_name(self):
        manager = AppManager(self.window)
        manager.choose('Keytap')
        for window in (self.window, self.settings(), manager):
            self.assertEqual(unnamed(window), [], type(window).__name__)

    def test_settings_fit_a_small_window_with_nothing_cut_off(self):
        made = self.settings()
        self.window.show_detail(made)
        for _, title in SettingsWindow.PAGES:
            made.open_page(title)
            settle()
            self.assertEqual(self.window.size().toTuple(), (560, 400), 'opening Settings makes no window larger')
            area = made.pages.currentWidget()
            self.assertLessEqual(area.widget().width(), area.viewport().width(), title)

    def test_no_focus_outlines_of_its_own(self):
        for file in (APP / 'hanami' / 'ui').glob('*.py'):
            if not file.name.startswith('suite'):
                self.assertNotIn(':focus', file.read_text(encoding='utf-8'), file.name)

    def test_tab_shows_as_a_fill(self):
        w, seen = self.window, set()

        def corner(widget):
            at = widget.mapTo(w, widget.rect().topLeft())
            return w.grab().toImage().pixelColor(at.x() + 9, at.y() + 9).name()
        w.search.setFocus()
        for _ in range(14):
            QTest.keyClick(qt.focusWidget(), Qt.Key_Tab)
            QTest.qWait(60)
            widget = qt.focusWidget()
            if widget in (w.settings, w.sound, w.home.tiles['Keytap']) and corner(widget) == theme.keyed_face():
                seen.add(widget)
        self.assertEqual(seen, {w.settings, w.sound, w.home.tiles['Keytap']})

    def test_no_hotkeys_in_what_is_shown(self):
        made = self.settings()
        words = [getattr(w, name)() for w in made.findChildren(QWidget)
                 for name in ('text', 'accessibleName', 'toolTip') if hasattr(w, name)]
        self.assertEqual([w for w in words if re.search('hotkey', w, re.I)], [])

    # ---------------------------------------------------------------- the search
    def search(self, text, category='All'):
        self.window.library(category)
        self.window.search.setFocus()
        self.window.search.setText(text)
        settle()

    def test_a_filter_says_what_it_hides_and_offers_it(self):
        w = self.window
        self.search('key', 'Installed')
        self.assertEqual(w._arranged, ['Keytap'])
        self.assertTrue(w.hidden_matches.isVisible())
        self.assertEqual(w.hidden_note.text(), '1 more match outside Installed.')
        QTest.keyClick(w, Qt.Key_K, Qt.ControlModifier)
        w._find()
        settle()
        self.assertEqual((w.category, w.search.text()), ('All', 'key'))
        self.assertEqual(w._arranged, ['Keytap', 'Keyglow'])
        self.assertFalse(w.hidden_matches.isVisible())

    def test_nothing_found_says_what_to_do_next(self):
        w = self.window
        self.search('keyglow', 'Updates')
        self.assertEqual((w.no_results.text(), w.widen.text()), ('No matches in Updates.', 'Search all apps'))
        w.widen.click()
        self.assertEqual(w._arranged, ['Keyglow'])
        self.search('zzz')
        self.assertEqual(w.widen.text(), 'Clear search')
        w.widen.click()
        self.assertEqual((w.search.text(), len(w._arranged)), ('', len(w.catalog_names)))

    def test_the_keyboard_goes_through_the_results(self):
        w = self.window
        asked = []
        w.settings_page_requested.connect(asked.append)
        self.search('down')                             # an action, and an app that downloads
        self.assertTrue(w.shortcuts.isVisible() and w._arranged)
        QTest.keyClick(w.search, Qt.Key_Down)
        self.assertTrue(w.shortcuts.hasFocus())
        self.assertEqual(w.shortcuts.currentRow(), 0)
        QTest.keyClick(w.shortcuts, Qt.Key_Up)
        self.assertTrue(w.search.hasFocus())
        QTest.keyClick(w.search, Qt.Key_Down)
        QTest.keyClick(w.shortcuts, Qt.Key_Down)
        self.assertIs(qt.focusWidget(), w.cards[w._arranged[0]].open)
        self.search('sound')
        self.assertEqual(w.shortcuts.currentRow(), 0, 'what Enter opens is the row shown as chosen')
        QTest.keyClick(w.search, Qt.Key_Return)
        self.assertEqual(asked, ['Sound'])
        self.search('grabbit')
        QTest.keyClick(w.search, Qt.Key_Down)
        self.assertIs(qt.focusWidget(), w.cards['Grabbit'].open)

    # ---------------------------------------------------------------- Home
    def test_a_failed_check_names_only_a_cause_that_is_known(self):
        home = self.window.home
        for problem, words in ((releases.UNREACHED, releases.UNREACHED), (releases.RATE_LIMITED, releases.RATE_LIMITED),
                               ('Traceback C:\\private', 'GitHub did not answer as expected. Try again later.')):
            self.window.cards['Keyglow'].show_state(CardState(problem=problem, check_failed=True))
            home.refresh()
            self.assertEqual(home.detail.text(), words)
            self.assertEqual(home.action.text(), 'Retry')

    def test_an_update_says_what_happens_to_a_running_app(self):
        home = self.window.home
        for state, words in ((dict(), 'Version 1.1 is ready to install.'),
                             (dict(running=True, in_tray=True),
                              'Hanami closes Keytap to update it, then starts it again.'),
                             (dict(running=True), 'Close Keytap before updating.')):
            self.window.cards['Keytap'].show_state(CardState(exe=EXE, version='1.0', latest='1.1', update=True,
                                                             **state))
            home.refresh()
            self.assertEqual(home.detail.text(), words)


if __name__ == '__main__':
    unittest.main()
