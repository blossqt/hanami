"""One place to manage the apps shown in the launcher."""
from __future__ import annotations

import re

from PySide6.QtCore import QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from ..catalog import BY_NAME, SUITE
from . import suiteicons, suitesettings as ui, theme
from .launcher import CardState, _BUSY, catalog_icon


def _button(text, callback):
    button = QPushButton(text)
    button.setCursor(Qt.PointingHandCursor)
    button.setAutoDefault(False)
    button.clicked.connect(lambda: callback())
    return button


def _main_action(button, on):
    if (button.property('role') == 'primary') != on:
        button.setProperty('role', 'primary' if on else '')
        button.style().unpolish(button)
        button.style().polish(button)


def _message():
    line = ui.note('')
    line.setTextFormat(Qt.PlainText)
    line.setTextInteractionFlags(Qt.TextSelectableByMouse)
    policy = line.sizePolicy()
    policy.setHorizontalPolicy(QSizePolicy.Ignored)
    policy.setHeightForWidth(True)
    line.setSizePolicy(policy)
    return line


def _summary(notes: str) -> str:
    # Release notes may start with a Markdown download link. Keep links in the
    # dedicated GitHub action and never interpret release text as rich text.
    text = re.sub(r'(?i)^\s*\**\[Download [^\]]+\]\(https://[^)]+\)\**', '', notes)
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text).replace('**', '').strip()
    return text if len(text) <= 360 else text[:357].rstrip() + '…'


class AppManager(QWidget):
    selected = Signal(str)
    action = Signal(str, str)
    startup = Signal(str, bool)

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName('settings')
        self.setWindowTitle('Manage apps')
        self.setProperty('appManager', True)
        self.setProperty('pageMinimum', QSize(740, 520))
        self._shown = None
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(20)
        rail = QFrame()
        rail.setObjectName('sidebar')
        nav = QVBoxLayout(rail)
        nav.setContentsMargins(8, 16, 8, 8)
        nav.setSpacing(12)
        title = ui.heading('Apps', theme.TYPE['title'])
        title.setContentsMargins(12, 0, 0, 0)
        nav.addWidget(title)
        self.apps = QListWidget()
        self.apps.setAccessibleName('Apps')
        ui.sidebar(self.apps)
        self.apps.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for app in SUITE:
            self.apps.addItem(QListWidgetItem(app.name))
        theme.restyle(self, self._style)
        width = max(QFontMetrics(theme.font(10)).horizontalAdvance(app.name) for app in SUITE)
        self.apps.setFixedWidth(max(184, width + 80))
        nav.addWidget(self.apps, 1)
        self.pin = _button('Pin to Home', lambda: self.action.emit(self.name, 'pin'))
        nav.addWidget(self.pin)
        nav.addWidget(_button('Update settings', self._update_settings))
        outer.addWidget(rail)

        page = QWidget()
        content = QVBoxLayout(page)
        content.setContentsMargins(0, 4, 8, 4)
        content.setSpacing(16)
        self.area = ui.scrolled(page)
        outer.addWidget(self.area, 1)
        overview, summary = ui.section('')
        content.addWidget(overview)
        head = QHBoxLayout()
        head.setSpacing(12)
        self.logo = QLabel()
        head.addWidget(self.logo)
        labels = QVBoxLayout()
        labels.setSpacing(4)
        self.title = ui.heading('', theme.TYPE['title'])
        self.status = ui.note('')
        labels.addWidget(self.title)
        labels.addWidget(self.status)
        head.addLayout(labels, 1)
        summary.addLayout(head)
        self.description = ui.note('')
        summary.addWidget(self.description)
        self.controls = {}

        def actions(layout, *items):
            row = QHBoxLayout()
            row.setSpacing(8)
            for key, text in items:
                button = _button(text, lambda k=key: self.action.emit(self.name, k))
                self.controls[key] = button
                row.addWidget(button)
            row.addStretch()
            layout.addLayout(row)

        actions(summary, ('open', 'Open'), ('update', 'Update'), ('quit', 'Quit'), ('cancel', 'Cancel'))
        self.problem = _message()
        self.problem.setProperty('role', 'error')
        summary.addWidget(self.problem)
        self.start_row, self.start = ui.switch('Start with Hanami', 'Start this app in the background.', False)
        self.start.toggled.connect(lambda on: self.startup.emit(self.name, on))
        summary.addWidget(self.start_row)
        updates, box = ui.section('Updates')
        self.version = ui.label('', wrap=True)
        box.addWidget(self.version)
        self.notes = _message()
        box.addWidget(self.notes)
        actions(box, ('check', 'Check for updates'), ('notes', 'Release notes'))
        content.addWidget(updates)
        install, box = ui.section('Installation')
        self.location = _message()
        box.addWidget(self.location)
        actions(box, ('folder', 'Open folder'), ('locate', 'Locate program…'))
        self.explain = ui.note('')
        box.addWidget(self.explain)
        actions(box, ('repair', 'Repair…'), ('remove', 'Uninstall…'), ('windows', 'Installed apps'))
        content.addWidget(install)
        self.recent, box = ui.section('Recent activity')
        self.history = _message()
        box.addWidget(self.history)
        content.addWidget(self.recent)
        content.addStretch()
        self.apps.currentTextChanged.connect(self._select)

    def _update_settings(self):
        self.action.emit(self.name, 'settings')

    def _style(self):
        # The sidebar tints the selected glyph. The detail header keeps the full tile.
        marks = {'Keytap': 'key', 'Grabbit': 'download', 'Keyglow': 'keyboard',
                 'Homework Hub': 'clock', 'Dropshift': 'move', 'Dockline': 'grid'}
        for row in range(self.apps.count()):
            item = self.apps.item(row)
            item.setIcon(suiteicons.icon(marks.get(item.text(), 'grid'), theme.colors().dim, 16))
        return (ui.style() + theme.glass_buttons() + 'QWidget#settings { background: transparent; } '
                'QFrame#sidebar QListWidget { background: transparent; border: none; }')

    @property
    def name(self):
        item = self.apps.currentItem()
        return item.text() if item else ''

    def choose(self, name, listed=None):
        if listed is None:
            listed = list(BY_NAME)
        for row in range(self.apps.count()):
            item = self.apps.item(row)
            item.setHidden(item.text() not in listed)
        name = name or self.name
        if name not in listed:
            name = listed[0]
        self.apps.setCurrentRow(next(i for i, app in enumerate(SUITE) if app.name == name))

    def _select(self, name):
        if name:
            self.selected.emit(name)
            self.area.verticalScrollBar().setValue(0)

    def present(self, s: CardState, *, source, startup, checking, failed, notes, history):
        name = self.name
        shown = (name, s, source, startup, checking, failed, notes, history, self.devicePixelRatioF())
        if shown == self._shown:
            return
        self._shown = shown
        self.title.setText(name)
        self.description.setText(BY_NAME[name].description)
        self.logo.setPixmap(catalog_icon(name, 48, self.devicePixelRatioF()))
        here = s.exe is not None
        state = 'Running' if s.running else 'Starting…' if s.starting else 'Stopped' if here else 'Not installed'
        if s.busy:
            state = _BUSY.get(s.busy, s.busy) + '…'
            if s.total and s.busy in ('download', 'unpack'):
                state += f'  {s.done / s.total:.0%}'
        self.status.setText('  ·  '.join(filter(None, (state, s.version))))
        self.apps.currentItem().setToolTip(self.status.text())
        self.problem.setText(s.problem)
        self.problem.setVisible(bool(s.problem))
        with QSignalBlocker(self.start):
            self.start.setChecked(startup)
        self.start_row.setVisible(here or startup)
        self.start_row.setEnabled(not s.busy)
        self.start.setEnabled(not s.busy)
        self.start.setAccessibleName(f'Start {name} with Hanami')
        if checking:
            version = 'Checking for updates…'
        elif failed:
            version = 'The update check failed. Try again.'
        elif not s.latest:
            version = 'Check for updates to see the latest version.'
        elif s.version == s.latest:
            version = f'Version {s.latest} is up to date.'
        else:
            version = f'Latest version  {s.latest}'
        self.version.setText(version)
        summary = _summary(notes) if not failed and not checking else ''
        self.notes.setText(summary)
        self.notes.setVisible(bool(summary))
        self.location.setText(str(s.exe.parent) if here else 'Already installed? Locate the program on this PC.')
        self.location.setToolTip(str(s.exe or ''))
        repair = source in ('hanami', 'setup') and bool(s.version) and s.latest == s.version and not failed
        explanation = {
            'setup': 'Use Windows Settings to uninstall this app.',
            'external': 'Hanami opens this copy. Manage it from its original location.',
            'build': 'Hanami updates this local build in its current folder.',
            'hanami': 'Hanami keeps your settings and saved files when you uninstall this app.',
        }.get(source, '')
        if source in ('hanami', 'setup') and not s.busy and not repair:
            if s.update:
                explanation += ' Update to replace the current program files.'
            elif failed or not s.latest:
                explanation += ' Check for updates to enable repair.'
            elif not checking:
                explanation += ' Repair requires a matching release.'
        self.explain.setText(explanation)
        self.explain.setVisible(bool(explanation))
        buttons = self.controls
        buttons['open'].setText('Open' if s.running else 'Start' if here else 'Install')
        buttons['check'].setText('Try again' if failed else 'Check for updates')
        visible = dict(open=not s.busy, update=s.update and not s.busy, quit=s.in_tray and not s.busy,
                       cancel=s.busy in ('wait', 'download', 'unpack', 'quit'), folder=here, locate=True,
                       repair=source in ('hanami', 'setup'), remove=source == 'hanami',
                       windows=source == 'setup', check=True, notes=True)
        for key, button in buttons.items():
            button.setVisible(visible[key])
            button.setEnabled(key in ('notes', 'folder', 'cancel') or not (s.busy or s.starting))
        # One main action: the update while there is one, as this page is what an update is reviewed on.
        _main_action(buttons['update'], visible['update'])
        _main_action(buttons['open'], not visible['update'])
        buttons['check'].setEnabled(not checking and not s.busy)
        buttons['repair'].setEnabled(repair and not checking and not s.busy and not s.starting)
        self.history.setText('\n'.join(history))
        self.recent.setVisible(bool(history))
