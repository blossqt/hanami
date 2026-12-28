"""The bar along the top of the apps' windows, and the cards and question box they share.

    <Hanami's venv python> tests\\test_suitebar.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QFontMetrics, QMouseEvent  # noqa: E402
import shiboken6  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton, QWidget  # noqa: E402

app = QApplication.instance() or QApplication([])

from hanami.ui import icons, suitebar, suitesettings, suitetoast  # noqa: E402
from hanami.ui import suitetheme as theme  # noqa: E402 - the one the shared files use

theme.install(app)


class BarTests(unittest.TestCase):
    def make(self, hanami=True, **more):
        patch = mock.patch.object(suitebar, '_find_hanami', lambda: Path('Hanami.exe') if hanami else None)
        patch.start()
        self.addCleanup(patch.stop)
        bar = suitebar.TopBar('Keytap', icons.render_app_icon(30), **more)
        self.addCleanup(bar.deleteLater)
        return bar

    def test_tab_goes_left_to_right(self):
        bar = self.make()
        added = [bar.add(QPushButton('One')), bar.add(QPushButton('Two'))]
        order, at = [], bar.back_button
        for _ in range(12):
            at = at.nextInFocusChain()
            if at in added or at in (bar.hanami_button, bar.settings_button):
                order.append(at)
        self.assertEqual(order[:4], added + [bar.hanami_button, bar.settings_button])

    def test_words_are_centred_and_settings_swaps_the_buttons(self):
        bar = self.make()
        new = bar.add(QPushButton('New'))
        hidden = bar.add_tool('lock', 'Lock (Ctrl+L)')
        hidden.hide()
        line = suitesettings.label('someone', 9, role='dim')
        bar.set_under(line)
        bar.resize(600, 90)
        bar.show()
        app.processEvents()
        self.assertEqual(suitesettings.misaligned(bar), [])
        self.assertLess(new.x(), bar.hanami_button.x())
        self.assertLess(bar.hanami_button.x(), bar.settings_button.x())
        self.assertEqual(line.x(), bar.name.x())
        bar.show_back(True)
        app.processEvents()
        self.assertEqual(suitesettings.misaligned(bar), [])
        self.assertEqual(line.x(), bar.name.x(), 'Back pushes both along')
        for button in (new, hidden, bar.hanami_button, bar.settings_button):
            self.assertTrue(button.isHidden())
        bar.show_back(False)
        self.assertFalse(new.isHidden())
        self.assertTrue(hidden.isHidden(), 'one the app had hidden stays so')
        self.assertFalse(bar.hanami_button.isHidden())
        self.assertEqual(hidden.accessibleName(), 'Lock')

    def test_no_way_to_a_hanami_that_isnt_there(self):
        bar = self.make(hanami=False, with_settings=False)
        bar.show()
        self.assertTrue(bar.hanami_button.isHidden())
        self.assertTrue(bar.settings_button.isHidden())
        missing = []
        bar.hanami_missing.connect(lambda: missing.append(True))
        with mock.patch.object(suitebar, '_ask_hanami', lambda: False):
            bar.hanami_button.click()
        self.assertEqual(missing, [True])

    def test_a_running_hanami_is_asked_else_it_is_started(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / 'Hanami' / 'Hanami.exe'
            with mock.patch.dict(os.environ, {'HANAMI_PROGRAMS': folder, 'HANAMI_START_MENU': folder}), \
                    mock.patch.object(os, 'startfile', create=True) as start:
                with mock.patch.object(suitebar, '_ask_hanami', lambda: False):
                    self.assertFalse(suitebar.open_hanami())
                    exe.parent.mkdir()
                    exe.write_bytes(b'')
                    self.assertTrue(suitebar.open_hanami())
                start.assert_called_once_with(exe)
                with mock.patch.object(suitebar, '_ask_hanami', lambda: True):
                    self.assertTrue(suitebar.open_hanami())
                start.assert_called_once()

    def test_the_server_is_hanamis(self):
        """Read rather than imported: app.py needs all of Windows."""
        source = (Path(suitebar.__file__).parents[1] / 'app.py').read_text(encoding='utf-8')
        name = next(line for line in source.splitlines() if line.startswith('SERVER_NAME = ')).partition(' = ')[2]
        for env in ({'HANAMI_INSTANCE': 'hanami-test'}, {'HANAMI_INSTANCE': '', 'USERNAME': 'sakura'}):
            with mock.patch.dict(os.environ, env):
                self.assertEqual(suitebar._hanami_server(), eval(name, {'os': os}))


class CardTests(unittest.TestCase):
    def setUp(self):
        for name, value in (('_others_above', lambda: 0),):
            patch = mock.patch.object(suitetoast, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(theme, 'motion_on', lambda: False)
        patch.start()
        self.addCleanup(patch.stop)
        self.stack = suitetoast.ToastStack(icons.render_app_icon(20))
        self.addCleanup(self.stack.close_all)

    def click(self, card, at):
        card.mouseReleaseEvent(QMouseEvent(QEvent.MouseButtonRelease, QPointF(at), QPointF(at), Qt.LeftButton,
                                           Qt.NoButton, Qt.NoModifier))

    def test_what_a_click_does(self):
        done = []
        for at, expected in (('_action_rect', ['button']), ('_close_rect', []), ('body', ['card'])):
            done.clear()
            card = self.stack.show('Ready', 'photo.png', action=('Show in folder', lambda: done.append('button')),
                                   clicked=lambda: done.append('card'))
            self.click(card, QPoint(60, 40) if at == 'body' else getattr(card, at).center().toPoint())
            self.assertEqual(done, expected, at)
            self.click(card, QPoint(60, 40))
            self.assertEqual(done, expected, 'going already')

    def test_a_job_going_on_stays(self):
        job = self.stack.show('Converting')
        job.fraction = 0.1
        for n in range(8):
            self.stack.show(f'Card {n}')
        self.assertIn('Converting', self.stack.titles())
        self.assertLessEqual(len(self.stack.titles()), suitetoast.MOST)
        self.click(job, QPoint(60, 40))
        self.assertIn('Converting', self.stack.titles())

    def test_news_waits_for_the_game_to_end(self):
        quiet = [True]
        with mock.patch.object(theme, 'quiet_now', lambda: quiet[0]), \
                mock.patch.object(theme, 'on_game', lambda callback: None):
            self.assertIsNone(self.stack.later('Hanami', 'Dropshift 0.2 is out.'))
            self.assertEqual(self.stack.titles(), [])
            self.stack._game_changed(True)
            self.assertEqual(self.stack.titles(), [])
            quiet[0] = False
            self.stack._game_changed(False)
            self.assertEqual(self.stack.titles(), ['Hanami'])
            self.stack._game_changed(False)
            self.assertEqual(self.stack.titles(), ['Hanami'], 'told once')

    def test_after_a_game(self):
        with mock.patch.object(theme, 'quiet_now', lambda: True), \
                mock.patch.object(theme, 'on_game', lambda callback: None):
            self.stack.later('Grabbit', 'broken.iso failed', error=True)
            self.stack.later('Ready', 'photo.png', action=('Show in folder', lambda: None))
            for n in range(9):
                self.stack.later('Grabbit', f'file{n}.iso is done')
        self.assertTrue(self.stack.busy)
        self.stack._game_changed(False)
        cards = self.stack._toasts
        self.assertEqual([c.title for c in cards], ['and 6 more while you played', 'Grabbit', 'Ready',
                                                     'Grabbit', 'Grabbit', 'Grabbit'])
        self.assertEqual([c.detail for c in cards[3:]], [f'file{n}.iso is done' for n in (6, 7, 8)])
        self.assertIn('Grabbit: file0.iso is done', cards[0].detail)
        # only the one in front counts down; those behind start as they come to the front
        self.assertEqual([c._timer.isActive() for c in cards], [False] * 5 + [True])
        front, behind = cards[-1], cards[-2]
        front.close_toast()
        QTest.qWait(400)
        self.assertTrue(behind._timer.isActive())

    def test_busy_until_the_last_card_has_gone(self):
        idle = []
        self.stack.idle.connect(lambda: idle.append(self.stack.busy))
        self.assertFalse(self.stack.busy)
        for n in range(suitetoast.MOST + 2):            # the oldest sent away on the way: not idle
            self.stack.show(f'Card {n}')
        self.assertEqual((self.stack.busy, idle), (True, []))
        self.stack.close_all()
        self.assertEqual((self.stack.busy, idle), (False, [False]))

    def question(self, *args, press, **kwargs) -> int:
        def answer():
            press(next(w for w in app.topLevelWidgets() + app.allWidgets()
                       if isinstance(w, suitetoast.Question) and w.isVisible()))
        QTimer.singleShot(50, answer)
        return suitetoast.choose(*args, **kwargs)

    def test_enter_presses_the_button_tab_is_on(self):
        def press(box):
            self.assertEqual(box.windowModality(), Qt.ApplicationModal)
            box.buttons[1].setFocus()
            QTest.keyClick(box.buttons[1], Qt.Key_Return)
            box.reject() if box.isVisible() else None
        self.assertEqual(self.question(None, 'Delete it?', '', ['Cancel', 'Delete'], press=press), 1)

    def test_a_long_name_breaks_and_keeps_its_ending(self):
        name = 'a' * 250 + '-the-end.iso'
        short = 'b' * 90 + '.txt'

        def press(box):
            words = next(w for w in box.findChildren(QLabel) if w.accessibleName().startswith('Remove '))
            self.assertEqual(words.text(), f'Remove {name} and {short}?')
            drawn = QLabel.text(words).replace('\u200b', '')
            self.assertIn('…', drawn)
            self.assertIn('-the-end.iso and ' + short, drawn)
            self.assertLessEqual(words.minimumSizeHint().width(), suitetoast.BOX - 48)
            box.reject()
        self.question(None, 'Remove?', f'Remove {name} and {short}?', ['Cancel', 'Remove'], press=press)

    def test_the_window_destroyed_under_a_question(self):
        parent = QWidget()
        tick = QCheckBox('Also delete the files')
        answered = self.question(parent, 'Remove?', '', ['Cancel', 'Remove'], extra=tick,
                                 press=lambda box: shiboken6.delete(parent))
        self.assertEqual(answered, 0)

    def test_two_lines_fit(self):
        metrics = QFontMetrics(theme.font(9))
        for text in ('', 'short', 'word ' * 60, 'x' * 300, '  spaced \n out '):
            rows = suitetoast._two_rows(text, metrics, 280)
            self.assertLessEqual(len(rows), 2)
            for row in rows:
                self.assertLessEqual(metrics.horizontalAdvance(row), 281)
        self.assertEqual(suitetoast._two_rows('  spaced \n out ', metrics, 280), ['spaced out'])

    def test_the_question(self):
        tick = QCheckBox('Also delete the files')

        def answer(press):
            box = app.activeModalWidget() or next(w for w in app.topLevelWidgets()
                                                  if isinstance(w, suitetoast.Question) and w.isVisible())
            self.assertEqual(suitesettings.misaligned(box), [])
            words = [label.text() for label in box.findChildren(QLabel)]
            self.assertIn('<b>name</b>.txt', words)
            self.assertTrue(all(label.textFormat() == Qt.PlainText for label in box.findChildren(QLabel)))
            self.assertTrue(box.buttons[0].isDefault(), 'Enter is the safe one')
            press(box)
        for press, expected in ((lambda b: b.buttons[1].click(), True), (lambda b: b.buttons[0].click(), False),
                                (lambda b: b.close(), False), (lambda b: b.reject(), False)):
            QTimer.singleShot(50, lambda p=press: answer(p))
            self.assertIs(suitetoast.ask(None, 'Remove this?', '<b>name</b>.txt', 'Remove', extra=tick), expected)
        self.assertFalse(tick.isChecked())          # still there to read


if __name__ == '__main__':
    unittest.main(verbosity=2)
