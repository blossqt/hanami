"""Offscreen accessibility, navigation and reflow checks for all Qt settings frames."""

import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QAccessible, QPixmap, QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton, QVBoxLayout, QWidget  # noqa: E402

from hanami.ui import suitesettings as ui, suitetheme as theme  # noqa: E402

app = QApplication.instance() or QApplication([])
theme.install(app)
PAGES = ['General', 'Edge panel', 'Appearance', 'Sound', 'Noise suppression',
         'Screen text', 'Updates', 'About']


class NavTests(unittest.TestCase):
    def setUp(self):
        self.window = QWidget()
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.hide)
        self.frame = ui.SettingsFrame(self.window, QPixmap(28, 28))
        self.window.setMinimumSize(0, 0)     # an embedded settings page
        self.nav = self.frame.nav
        self.picker = self.frame.picker
        self.pages = self.frame.pages
        for title in PAGES:
            self.frame.add('gear', title, 'Help text')
        self.window.resize(840, 670)
        self.window.show()
        app.processEvents()
        self.nav.setFocus()
        app.processEvents()

    def check_selection(self, index):
        self.assertEqual(self.nav.current(), index)
        self.assertEqual(self.pages.currentIndex(), index)
        self.assertEqual(self.picker.currentIndex(), index)
        self.assertEqual(self.picker.currentText(), PAGES[index])

    def test_accessible_pages_and_keyboard(self):
        self.assertTrue(self.nav.isVisible())
        self.assertEqual(self.nav.width(), 196)
        self.assertEqual(self.nav.verticalScrollBar().maximum(), 0)
        acc = QAccessible.queryAccessibleInterface(self.nav)
        self.assertEqual(acc.role(), QAccessible.Role.List)
        self.assertEqual(acc.text(QAccessible.Text.Name), 'Settings pages')
        self.assertEqual(acc.childCount(), len(PAGES))
        self.assertEqual([acc.child(i).text(QAccessible.Text.Name) for i in range(len(PAGES))], PAGES)
        self.assertTrue(acc.child(0).state().selected)
        for key, index in ((Qt.Key_Down, 1), (Qt.Key_Right, 2), (Qt.Key_Left, 1), (Qt.Key_Up, 0),
                           (Qt.Key_End, 7), (Qt.Key_Home, 0)):
            QTest.keyClick(self.nav, key)
            self.check_selection(index)
            self.assertTrue(acc.child(index).state().selected)
        self.assertFalse(acc.child(7).state().selected)

    def test_modified_click_cannot_deselect_the_active_page(self):
        pos = self.nav.visualItemRect(self.nav.item(1)).center()
        for modifier in (Qt.NoModifier, Qt.ControlModifier):
            QTest.mouseClick(self.nav.viewport(), Qt.LeftButton, modifier, pos)
            self.check_selection(1)
            self.assertEqual(self.nav.selectedItems(), [self.nav.item(1)])
        QTest.keyClick(self.nav, Qt.Key_Down, Qt.ControlModifier)
        self.check_selection(2)
        self.assertEqual(self.nav.selectedItems(), [self.nav.item(2)])

    def test_compact_page_selection_and_focus(self):
        self.frame.open_page('sound')
        self.window.resize(560, 400)
        app.processEvents()
        self.assertTrue(self.picker.isVisible())
        self.assertEqual(self.picker.accessibleName(), 'Settings page')
        self.assertFalse(self.nav.isVisible())
        self.assertTrue(self.picker.hasFocus())
        self.assertGreaterEqual(self.pages.width(), 450)
        self.assertFalse(self.pages.currentWidget().findChild(ui._PageTitle).isVisible())
        self.check_selection(3)
        event = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(), QPoint(0, -120),
                            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        app.sendEvent(self.picker, event)
        self.check_selection(3)
        QTest.keyClick(self.picker, Qt.Key_Down)
        self.check_selection(4)
        self.frame.open_page('updates')
        self.check_selection(6)
        self.window.resize(910, 670)
        app.processEvents()
        self.assertTrue(self.nav.isVisible())
        self.assertTrue(self.nav.hasFocus())
        self.assertTrue(self.pages.currentWidget().findChild(ui._PageTitle).isVisible())
        self.assertFalse(self.picker.isVisible())
        self.check_selection(6)

    def test_short_window_and_reduced_motion(self):
        self.window.resize(940, 350)
        app.processEvents()
        self.assertTrue(self.picker.isVisible())
        with patch.object(theme, 'motion_on', return_value=False):
            self.nav.choose(4)
            self.check_selection(4)
            self.window.resize(940, 700)
            app.processEvents()
            self.assertFalse(self.nav.grab().isNull())
            self.assertTrue(self.nav.isVisible())
            self.check_selection(4)

    def test_device_list_changes_are_silent(self):
        devices = [('keyboard', 'Keyboard'), ('mouse', 'Mouse'), ('memory', 'Memory')]
        nav = ui.Nav(devices)
        self.addCleanup(nav.deleteLater)
        self.addCleanup(nav.hide)
        nav.show()
        seen = []
        nav.chosen.connect(seen.append)
        nav.choose(1)
        nav.set_items([('sync', 'RGB Sync'), *devices], 'Mouse')
        self.assertEqual(nav.current(), 2)
        self.assertEqual(nav.titles(), ['RGB Sync', 'Keyboard', 'Mouse', 'Memory'])
        acc = QAccessible.queryAccessibleInterface(nav)
        self.assertEqual(acc.childCount(), 4)
        self.assertTrue(acc.child(2).state().selected)
        nav.set_items(devices, 'Mouse')
        self.assertEqual(acc.childCount(), 3)
        self.assertTrue(acc.child(1).state().selected)
        self.assertEqual(nav.current(), 1)
        self.assertEqual(seen, [1])


class KeyboardPlaceTests(unittest.TestCase):
    """Where the keyboard is shows as a deeper fill, never an outline, and only when Tab brought it there."""

    def setUp(self):
        self.window = QWidget()
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.hide)
        rows = QVBoxLayout(self.window)
        self.first, self.second = QPushButton('First'), QPushButton('Second')
        rows.addWidget(self.first)
        rows.addWidget(self.second)
        self.window.setStyleSheet(theme.card_style())
        self.window.show()
        self.window.activateWindow()
        app.processEvents()

    def test_tab_marks_and_leaving_clears(self):
        self.first.setFocus()
        QTest.keyClick(self.first, Qt.Key_Tab)
        self.assertIs(app.focusWidget(), self.second)
        self.assertTrue(self.second.property(theme.KEYED))
        QTest.keyClick(self.second, Qt.Key_Backtab)
        self.assertFalse(self.second.property(theme.KEYED))
        self.assertTrue(self.first.property(theme.KEYED))

    def test_a_click_marks_nothing(self):
        QTest.mouseClick(self.second, Qt.LeftButton)
        self.assertFalse(self.second.property(theme.KEYED))

    def test_no_button_has_an_outline_for_the_keyboard(self):
        self.assertNotRegex(theme.card_style(), r'Q(Push|Tool)Button[^{}]*:focus[^{}]*\{[^}]*border')


if __name__ == '__main__':
    unittest.main()
