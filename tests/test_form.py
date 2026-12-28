r"""The suite's forms (suitesettings.form): each name level with its box, however tall - offscreen.

    %LOCALAPPDATA%\HanamiBuild\venv\Scripts\python.exe tests\test_form.py
"""

import os
import subprocess
import sys
import unittest
from pathlib import Path

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import (QApplication, QCheckBox, QFormLayout, QHBoxLayout, QLineEdit,  # noqa: E402
                               QPushButton, QSpinBox, QVBoxLayout, QWidget)

qt = QApplication.instance() or QApplication([])

from hanami.ui import suitesettings as ss  # noqa: E402

HEIGHTS = (24, 27, 31, 34, 37, 40)


class FormTests(unittest.TestCase):
    def setUp(self):
        self.window = QWidget()
        column = QVBoxLayout(self.window)
        rows = self.rows = ss.form()
        column.addLayout(rows)
        column.addStretch(1)
        self.boxes, self.names = [], []

        def box(kind=QLineEdit):
            made = kind()
            self.boxes.append(made)
            return made

        def add(text, field, first):
            name = ss.label(text)
            rows.addRow(name, field)
            self.names.append((name, first))

        spin = box(QSpinBox)
        add('Most downloads at once', spin, spin)

        row, edit = QHBoxLayout(), box()
        row.addWidget(edit)
        row.addWidget(box(QPushButton))
        add('Save downloads to', row, edit)

        under, edit = QVBoxLayout(), box()
        under.addWidget(edit)
        under.addWidget(ss.note('A line about the box.\nAnd another.\nAnd a third.'))
        add('File name pattern', under, edit)

        holder, edit = QWidget(), box()
        inside = QVBoxLayout(holder)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.addWidget(edit)
        inside.addWidget(ss.note('A note in a holder of its own.\nTwo lines.'))
        add('Proxy', holder, edit)

        edit = box()
        rows.addRow('Given as a string', edit)
        self.names.append((rows.labelForField(edit), edit))

        self.hidden = box()
        add('Hidden', self.hidden, self.hidden)
        rows.setRowVisible(self.hidden, False)
        rows.addRow('', box(QCheckBox))
        rows.addRow(box(QPushButton))
        last = box()
        add('After them', last, last)
        self.window.resize(600, 800)
        self.window.show()
        self.addCleanup(self.window.close)

    def settle(self):
        for _ in range(3):
            qt.processEvents()

    def off(self, name, box) -> float:
        top, base = name.letters()
        middle = name.mapTo(self.window, QPoint(0, 0)).y() + (top + base) / 2
        return middle - (box.mapTo(self.window, QPoint(0, 0)).y() + box.height() / 2)

    def test_names_are_level_with_their_boxes(self):
        for height in HEIGHTS:
            for made in self.boxes:
                made.setFixedHeight(height)
            self.settle()
            for name, box in self.names:
                if not box.isHidden():
                    self.assertLessEqual(abs(self.off(name, box)), 1, (height, name.text()))
            self.assertEqual(ss.misaligned(self.window), [], height)

    def test_a_string_name_is_a_label_like_the_others(self):
        name, box = self.names[4]
        self.assertIsInstance(name, ss.theme.Label)
        self.assertIs(name.buddy(), box)

    def test_the_check_sees_a_name_left_at_the_top(self):
        """A plain QFormLayout, as form() was: the box beside the name, in a holder, and far lower."""
        for in_holder in (False, True):
            window = QWidget()
            rows = QFormLayout(window)
            holder, edit = QWidget(), QLineEdit()
            inside = QVBoxLayout(holder)
            inside.addWidget(edit)
            edit.setFixedHeight(34)
            rows.addRow(ss.label('Proxy'), holder if in_holder else edit)
            window.resize(400, 200)
            window.show()
            self.settle()
            self.assertEqual([text for text, _, _ in ss.misaligned(window)], ['Proxy'], in_holder)
            window.close()

    @unittest.skipIf(os.environ.get('QT_SCALE_FACTOR'), 'already scaled')
    def test_at_125_percent(self):
        done = subprocess.run([sys.executable, __file__], env={**os.environ, 'QT_SCALE_FACTOR': '1.25'},
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == '__main__':
    unittest.main()
