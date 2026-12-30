"""Hanami's settings: starting with Windows, the edge panel (its edge, its tab, what is pinned to
it), the suite's appearance (light or dark), the sound-output hotkey, noise suppression, updates,
and about Hanami.

The appearance is the whole suite's: what is chosen here is kept for every suite app
(suitetheme.set_mode), and each one running takes it within seconds.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame,
                               QGridLayout, QHBoxLayout, QKeySequenceEdit, QLabel, QLineEdit, QProgressBar,
                               QPushButton, QSizePolicy, QSlider, QVBoxLayout, QWidget)

from .. import __version__, voice
from ..catalog import SUITE
from . import icons, suitesettings, theme
from .suitebloom import Blossom
from .suitesettings import glyph_font  # noqa: F401 - the icon font, read once in the warm-up (app.py)

SOURCE = 'https://github.com/blossqt/hanami'

UPDATE_CHOICES = {'install': 'Install', 'tell': 'Notify', 'off': 'Off'}
UPDATE_LINES = {
    'install': 'Apps update automatically when closed.',
    'tell': 'Hanami notifies you when updates are available.',
    'off': 'Updates are checked only on request. Hanami does not update itself.',
}


_label, _section, _switch, _indent, _Nav = (suitesettings.label, suitesettings.section, suitesettings.switch,
                                            suitesettings.indent, suitesettings.Nav)


class _Elided(QLabel):
    """A line cut with an ellipsis to the room it has, never pushing what is beside it out of view."""

    def __init__(self, text: str, where=Qt.ElideRight, least: int = 48, **look):
        super().__init__()
        self._whole, self._where, self._least = text, where, least
        self.setTextFormat(Qt.PlainText)
        self.setFont(theme.font(look.get('size', suitesettings.BODY)))
        if look.get('role'):
            self.setProperty('role', look['role'])
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        self.setAccessibleName(text)
        self.setToolTip(text)
        self._cut()

    def sizeHint(self) -> QSize:
        return QSize(self.fontMetrics().horizontalAdvance(self._whole) + 2, super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:
        return QSize(min(self._least, self.sizeHint().width()), super().minimumSizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._cut()

    def _cut(self) -> None:
        self.setText(self.fontMetrics().elidedText(self._whole, self._where, max(self._least, self.width())))


class SettingsWindow(QWidget):
    startup_changed = Signal(bool, list)
    updates_changed = Signal(bool, bool, bool)      # look by itself, tell me, install by itself (one choice)
    hanami_updates_changed = Signal(bool)           # Hanami updates itself
    sound_changed = Signal(bool, str)               # the hotkey on, the hotkey
    window_sound_changed = Signal(bool)             # the switch at the top of Hanami's window: shown or not
    text_changed = Signal(bool, str)                # copying text from the screen: the hotkey on, the hotkey
    output_chosen = Signal(str, str, str)           # 'speakers' or 'headphones', the output's id ('' for none), its name
    panel_changed = Signal(str)                     # the edge the panel slides out at: 'right', 'left' or '' (off)
    tab_changed = Signal(int, int, int)             # the panel's tab: its length and thickness (px), opacity at rest (%)
    sensitivity_changed = Signal(int)               # how readily resting at the edge brings the panel out (%)
    pins_changed = Signal(list)                     # the panel's shortcuts: [pins.Pin]
    pages_changed = Signal(list)                    # the panel's pages: names from panel.PAGES, in order
    panel_apps_changed = Signal(list)               # the suite's apps left off the panel's apps page
    sensors_asked = Signal(str)                     # Hanami Sensors: '--install' (or update) or '--uninstall'
    brightness_changed = Signal(bool)               # the panel's brightness sliders: on or off
    buttons_changed = Signal(list)                  # the panel's buttons: names from panel.BUTTONS
    voice_toggled = Signal(bool)                    # noise suppression: on or off
    voice_mic_chosen = Signal(str, str)             # its microphone: the endpoint's id ('' for Windows' default), its name
    voice_level_chosen = Signal(int)                # how much noise it takes out: 0 Maximum, 1 Balanced, 2 Light
    voice_wanted = Signal()                         # every second while the page is in sight: its status, please
    cable_asked = Signal(str)                       # VB-CABLE: 'install', 'remove' or 'rename' (its devices)
    voice_module_asked = Signal(str)                # the noise suppression module: 'install', 'remove', 'check' or 'update'
    check_now = Signal()
    review_update = Signal(str)
    update_closed = Signal()
    update_hanami_now = Signal()                    # put the newer Hanami in now, restarting it
    show_page = Signal(str)
    open_url = Signal(str)

    PAGES = [('gear', 'General'), ('sidebar', 'Edge panel'), ('palette', 'Appearance'), ('speaker', 'Sound'),
             ('mic', 'Noise suppression'), ('scan', 'Screen text'), ('refresh', 'Updates'), ('info', 'About')]

    def __init__(self, start_with: list[str], starts_with_windows: bool, updates: tuple[bool, bool, bool],
                 sound: tuple[bool, str] = (True, ''), panel_edge: str = 'right',
                 tab: tuple[int, int, int] | None = None, pinned: list | None = None,
                 panel_pages: list[str] | None = None, brightness_on: bool = True,
                 text: tuple[bool, str] = (True, ''), panel_buttons: list[str] | None = None,
                 window_sound: bool = True, panel_hidden: list[str] | None = None,
                 apps: list[str] | None = None, panel_sensitivity: int | None = None,
                 voice: tuple[bool, str, int] = (False, '', 0), *, embedded: bool = False):
        super().__init__()
        # the apps it has ticks for: all, but for one shown only once it is on this PC
        self._apps = [app for app in SUITE if apps is None or app.name in apps]
        self.setWindowTitle('Hanami settings')
        self.setWindowIcon(icons.app_icon())
        if not embedded:
            theme.frost(self)
            self.blossom = Blossom(self, theme.BLOSSOM, corner=(1, 0), strength=(0.95, 0.62))
            theme.closes_on_escape(self)
        frame = suitesettings.SettingsFrame(self, icons.render_app_icon(28))
        theme.restyle(self, lambda: suitesettings.style() + theme.glass_buttons())
        self.nav, self.pages = frame.nav, frame.pages
        frame.picker.view().setAccessibleName(frame.picker.accessibleName())
        if embedded:
            self.layout().setContentsMargins(0, 0, 0, 0)
            self.setMinimumSize(0, 0)
            self.setProperty('pageMinimum', QSize(560, 400))
        else:
            self.pages.currentChanged.connect(self.blossom.turned)
        made = [self._general(start_with, starts_with_windows),
                self._edge_panel(panel_edge, tab, list(pinned or []), panel_pages, brightness_on,
                                 panel_buttons, panel_hidden or [], panel_sensitivity),
                self._appearance(), self._sound(*sound, window_sound), self._noise(*voice),
                self._screen_text(*text),
                self._updates(*updates), self._about()]
        # Every page scrolls, as the other apps' do: one that didn't gave the window a least height
        # for each width, and Qt trimmed resizing drags to it.
        for (mark, title), widget in zip(self.PAGES, made):
            frame.add_widget(mark, title, self._scrolled(widget))
        theme.on_restyle(self._appearance_changed)
        # The noise suppression's status, from the engine's memory, every second while its page is in sight
        self._voice_page = self.pages.widget([title for _, title in self.PAGES].index('Noise suppression'))
        self._voice_tick = QTimer(self, interval=1000)
        self._voice_tick.timeout.connect(self._voice_ticked)
        self.pages.currentChanged.connect(lambda _: self._voice_ticked())

    def showEvent(self, event):
        super().showEvent(event)
        self._voice_tick.start()
        self._voice_ticked()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._voice_tick.stop()

    def voice_page_shown(self) -> bool:
        return self.isVisible() and self.pages.currentWidget() is self._voice_page

    def _voice_ticked(self) -> None:
        if self.voice_page_shown():
            self.voice_wanted.emit()

    def open_page(self, name: str) -> None:
        for index, (_, title) in enumerate(self.PAGES):
            if title.lower() == name.lower():
                self.nav.choose(index)

    # ------------------------------------------------------------------ pages

    _page = staticmethod(suitesettings.page)
    _scrolled = staticmethod(suitesettings.scrolled)

    def _general(self, start_with: list[str], starts_with_windows: bool) -> QWidget:
        page, layout = self._page('General', '')
        frame, box = _section('Starting up')
        holder, self.startup = _switch('Start Hanami when I sign in to Windows',
                                       'Hanami starts in the tray.',
                                       starts_with_windows)
        box.addWidget(holder)
        group, choices = suitesettings.group('Start with Hanami in the background')
        box.addWidget(group)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(8)
        self.start_with: dict[str, QCheckBox] = {}
        for index, app in enumerate(self._apps):
            check = QCheckBox(app.name)
            check.setChecked(app.name in start_with)
            check.setCursor(Qt.PointingHandCursor)
            check.toggled.connect(self._startup_edited)
            self.start_with[app.name] = check
            grid.addWidget(check, index // 2, index % 2)
        grid.setColumnStretch(2, 1)
        choices.addLayout(grid)
        self.startup.toggled.connect(self._startup_edited)
        layout.addWidget(frame)
        layout.addStretch(1)
        return page

    def _edge_panel(self, panel_edge: str, tab: tuple[int, int, int] | None, pinned: list,
                    panel_pages: list[str] | None = None, brightness_on: bool = True,
                    panel_buttons: list[str] | None = None, panel_hidden: list[str] = (),
                    sensitivity: int | None = None) -> QWidget:
        from .panel import BUTTONS, PAGES, SENSITIVITY, SENSITIVITY_LIMITS, TAB_LIMITS, TAB_LOOK     # (the panel's sound switch is drawn from here)
        page, layout = self._page('Edge panel', '')
        frame, box = _section('')
        holder, self.panel_on = _switch('Slide out a panel at the edge of the screen',
                                        'It stays closed over games and full-screen windows.',
                                        bool(panel_edge))
        self.panel_on.toggled.connect(self._panel_edited)
        box.addWidget(holder)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(_label('Edge'))
        self.panel_edges = QButtonGroup(self)
        self.edge_buttons: dict[str, QPushButton] = {}
        for name, title in (('left', 'Left'), ('right', 'Right')):
            button = QPushButton(title)
            button.setCheckable(True)
            button.setChecked((panel_edge or 'right') == name)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(self._panel_edited)
            self.panel_edges.addButton(button)
            self.edge_buttons[name] = button
        row.addWidget(suitesettings.Segmented(list(self.edge_buttons.values())))
        row.addStretch(1)
        box.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(12)
        value = SENSITIVITY if sensitivity is None else sensitivity
        self.sensitivity_slider = QSlider(Qt.Horizontal)
        self.sensitivity_slider.setRange(*SENSITIVITY_LIMITS)
        self.sensitivity_slider.setValue(value)
        self.sensitivity_slider.setCursor(Qt.PointingHandCursor)
        self.sensitivity_slider.setAccessibleName('Edge sensitivity')
        self.sensitivity_shown = _label(f'{value}%', role='dim')
        self.sensitivity_shown.setMinimumWidth(48)
        self.sensitivity_slider.valueChanged.connect(self._sensitivity_edited)
        # pressed, before it moves: the box showing where it opens from, already
        self.sensitivity_slider.sliderPressed.connect(lambda: self._sensitivity_edited(self.sensitivity_slider.value()))
        row.addWidget(_label('Sensitivity'))
        row.addWidget(self.sensitivity_slider, 1)
        row.addWidget(self.sensitivity_shown)
        box.addLayout(row)
        self.sensitivity_note = _label('Higher opens it from further in, along more of the edge, and sooner. '
                                       'A box shows where while you choose.', suitesettings.SMALL, role='dim',
                                       wrap=True)
        box.addWidget(self.sensitivity_note)
        layout.addWidget(frame)
        frame, box = _section('Pages')
        chosen = panel_pages if panel_pages else list(PAGES)
        self.page_switches: dict[str, QCheckBox] = {}
        for name, title, about in (
                ('apps', 'Hanami suite', ''), ('pinned', 'Shortcuts', ''),
                ('stats', 'Stats', 'GPU load, memory and temperature require an NVIDIA graphics card.')):
            holder, check = _switch(title, about, name in chosen)
            check.toggled.connect(self._pages_edited)
            box.addWidget(holder)
            self.page_switches[name] = check
            if name == 'apps':                      # which of the suite's apps that page shows
                box.addWidget(self._panel_apps(panel_hidden))
        layout.addWidget(frame)
        frame, box = _section('Buttons')
        shown = list(BUTTONS) if panel_buttons is None else panel_buttons
        self.button_switches: dict[str, QCheckBox] = {}
        for name, title, about in (
                ('levels', 'Volume and brightness', ''),
                ('output', 'Sound output', 'Switches between the speakers and headphones chosen under Sound.'),
                ('mic', 'Microphone', '')):
            holder, check = _switch(title, about, name in shown)
            check.toggled.connect(self._buttons_edited)
            box.addWidget(holder)
            self.button_switches[name] = check
        layout.addWidget(frame)
        frame, box = _section('Brightness')
        holder, self.brightness_switch = _switch('Monitor brightness', 'Requires DDC/CI, turned on in each '
                                                 'monitor’s own menu.',
                                                 brightness_on)
        self.brightness_switch.toggled.connect(self.brightness_changed)
        box.addWidget(holder)
        self.monitors_found = _label('Looking for monitors…', suitesettings.SMALL, role='dim', wrap=True)
        _indent(self.monitors_found)
        self.monitors_found.setVisible(brightness_on)
        self.brightness_switch.toggled.connect(self.monitors_found.setVisible)
        box.addWidget(self.monitors_found)
        layout.addWidget(frame)
        frame, box = _section('CPU temperature')
        box.addWidget(_label('Requires the Hanami Sensors service. Installing it requires administrator '
                             'permission.', suitesettings.SMALL, role='dim',
                             wrap=True))
        row = QHBoxLayout()
        row.setSpacing(8)
        self.sensors_status = _label('', wrap=True)
        row.addWidget(self.sensors_status, 1)
        self.sensors_install = QPushButton('Install')
        self.sensors_install.clicked.connect(lambda: self.sensors_asked.emit('--install'))
        self.sensors_remove = QPushButton('Remove')
        self.sensors_remove.clicked.connect(lambda: self.sensors_asked.emit('--uninstall'))
        for button in (self.sensors_install, self.sensors_remove):
            button.setCursor(Qt.PointingHandCursor)
            row.addWidget(button)
        box.addLayout(row)
        self.sensors_problem = _label('', suitesettings.SMALL, role='dim', wrap=True)
        self.sensors_problem.hide()
        box.addWidget(self.sensors_problem)
        layout.addWidget(frame)
        frame, box = _section('Tab')
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(suitesettings.ITEMS)
        self.tab_sliders: dict[str, QSlider] = {}
        for index, (name, title, unit, value, (least, most)) in enumerate(zip(
                ('length', 'thickness', 'opacity'), ('Tab length', 'Tab thickness', 'Tab opacity'),
                (' px', ' px', '%'), tab or TAB_LOOK, TAB_LIMITS)):
            slider = QSlider(Qt.Horizontal)
            slider.setRange(least, most)
            slider.setValue(value)
            slider.setCursor(Qt.PointingHandCursor)
            slider.setAccessibleName(title)
            shown = _label(f'{value}{unit}', role='dim')
            shown.setMinimumWidth(48)
            slider.valueChanged.connect(lambda v, shown=shown, unit=unit: (shown.setText(f'{v}{unit}'),
                                                                           self._tab_edited()))
            grid.addWidget(_label(title), index, 0)
            grid.addWidget(slider, index, 1)
            grid.addWidget(shown, index, 2)
            self.tab_sliders[name] = slider
        grid.setColumnStretch(1, 1)
        box.addLayout(grid)
        layout.addWidget(frame)
        frame, box = _section('Shortcuts')
        self.pinned = pinned
        self._pin_rows = QVBoxLayout()
        self._pin_rows.setSpacing(8)
        box.addLayout(self._pin_rows)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.add_file = QPushButton('Add a program or file…')
        self.add_file.clicked.connect(self._choose_file)
        self.add_folder = QPushButton('Add a folder…')
        self.add_folder.clicked.connect(self._choose_folder)
        for button in (self.add_file, self.add_folder):
            button.setCursor(Qt.PointingHandCursor)
            row.addWidget(button)
        row.addStretch(1)
        box.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.address = QLineEdit()
        self.address.setPlaceholderText('Website address')
        self.address.setAccessibleName('Website address')
        self.address.returnPressed.connect(self._add_website)
        self.add_site = QPushButton('Add website')
        self.add_site.setCursor(Qt.PointingHandCursor)
        self.add_site.clicked.connect(self._add_website)
        row.addWidget(self.address, 1)
        row.addWidget(self.add_site)
        box.addLayout(row)
        self.pin_note = _label('', suitesettings.SMALL, role='dim', wrap=True)
        box.addWidget(self.pin_note)
        self._show_pinned()
        self._panel_edited(emit=False)
        layout.addWidget(frame)
        layout.addStretch(1)
        return page

    def _appearance(self) -> QWidget:
        page, layout = self._page('Appearance', 'Applies to every app in the suite.')
        frame, box = _section('Light or dark')
        row = QHBoxLayout()
        row.setSpacing(8)
        self.modes = QButtonGroup(self)
        self.mode_buttons: dict[str, QPushButton] = {}
        for name, title in theme.MODES.items():
            button = QPushButton(title)
            button.setCheckable(True)
            button.setChecked(theme.mode() == name)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _, n=name: theme.set_mode(n))
            self.modes.addButton(button)
            self.mode_buttons[name] = button
        row.addWidget(suitesettings.Segmented(list(self.mode_buttons.values())))
        row.addStretch(1)
        box.addLayout(row)
        layout.addWidget(frame)

        # The glass is always as clear as it goes (theme.glass_clear): no slider since 2026-12-04.
        if not theme.glass_on():
            frame, box = _section('Glass')
            box.addWidget(_label('Glass needs Windows 11 with transparency effects on (Settings > Personalisation > '
                                 'Colours).', suitesettings.SMALL, role='dim', wrap=True))
            layout.addWidget(frame)

        layout.addStretch(1)
        return page

    @staticmethod
    def _shortcut(row, action, hotkey):
        """A keyboard shortcut to choose, in a row of its own under its switch."""
        label = _label('Keyboard shortcut')
        row.addWidget(label)
        editor = QKeySequenceEdit(QKeySequence(hotkey))
        editor.setMaximumSequenceLength(1)
        editor.setClearButtonEnabled(True)
        editor.setMinimumWidth(120)
        editor.setMaximumWidth(200)
        label.setBuddy(editor)
        name = f'{action}: keyboard shortcut'
        editor.setAccessibleName(name)
        # Qt delegates editing to an internal line edit. Name both focus targets.
        line = editor.findChild(QLineEdit)
        if line is not None:
            line.setAccessibleName(name)
        return editor

    @staticmethod
    def _device_choice(title):
        combo = QComboBox()
        combo.setAccessibleName(title)
        combo.view().setAccessibleName(title)       # its open list takes the keyboard itself
        combo.setCursor(Qt.PointingHandCursor)
        combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(14)
        combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        combo.setMaximumWidth(360)
        combo.currentTextChanged.connect(combo.setToolTip)
        return combo

    def _sound(self, on: bool, hotkey: str, window_sound: bool = True) -> QWidget:
        page, layout = self._page('Sound', '')
        frame, box = _section('Sound output')
        grid = suitesettings.form()
        grid.setRowWrapPolicy(grid.RowWrapPolicy.WrapLongRows)
        self.output_choices: dict[str, QComboBox] = {}
        for which, title in (('speakers', 'Speakers'), ('headphones', 'Headphones')):
            combo = self._device_choice(title)
            combo.currentIndexChanged.connect(lambda _, w=which: self._output_edited(w))
            self.output_choices[which] = combo
            label = _label(title)
            label.setBuddy(combo)
            grid.addRow(label, combo)
        box.addLayout(grid)
        holder, self.window_sound = _switch('Show the switch in Hanami’s window', '', window_sound)
        self.window_sound.toggled.connect(self.window_sound_changed)
        box.addWidget(holder)
        holder, self.sound_on = _switch('Switch between them with a keyboard shortcut', '', on)
        self.sound_on.toggled.connect(self._sound_edited)
        box.addWidget(holder)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.sound_key = self._shortcut(row, 'Switch the sound output', hotkey)
        self.sound_key.editingFinished.connect(self._sound_edited)
        # Its clear button empties it without editingFinished: the hotkey stayed until Hanami restarted.
        self.sound_key.keySequenceChanged.connect(lambda keys: keys.isEmpty() and self._sound_edited())
        row.addWidget(self.sound_key)
        row.addStretch(1)
        box.addLayout(row)
        self.sound_problem = _label('', suitesettings.SMALL, role='error', wrap=True)
        self.sound_problem.hide()
        box.addWidget(self.sound_problem)
        layout.addWidget(frame)
        layout.addStretch(1)
        return page

    def _noise(self, on: bool, mic: str, level: int) -> QWidget:
        """Noise suppression - a module Hanami downloads (app.py, catalog.VOICE). Not installed, the page
        is only its status and Install; installed, the switch (its status under its name) and its
        choices, then Setup: the module and VB-CABLE, each a status with its buttons (show_module)."""
        page, layout = self._page('Noise suppression', '')
        self.voice_section, self._voice_box = _section('')
        box = self._voice_box
        self.voice_controls = QWidget()             # shown once the module is installed
        controls = QVBoxLayout(self.voice_controls)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(box.spacing())
        # its status is the line under its name, as a setting's line about it (show_voice)
        holder, self.voice_on = _switch('Noise suppression', ' ', on)
        self.voice_on.toggled.connect(self.voice_toggled)
        self.voice_status = holder.findChild(QLabel, 'about')
        self.voice_status.setText('')
        controls.addWidget(holder)
        grid = suitesettings.form()
        grid.setRowWrapPolicy(grid.RowWrapPolicy.WrapLongRows)
        self.voice_mic = self._device_choice('Microphone')
        self.voice_mic.addItem('Default microphone', ('', ''))
        if mic:
            self.voice_mic.addItem(mic, (mic, ''))  # its name once the microphones are listed (show_microphones)
            self.voice_mic.setCurrentIndex(1)
        self.voice_mic.currentIndexChanged.connect(self._voice_mic_edited)
        label = _label('Microphone')
        label.setBuddy(self.voice_mic)
        grid.addRow(label, self.voice_mic)
        self.voice_levels = QButtonGroup(self)
        self.level_buttons: list[QPushButton] = []
        for index, title in enumerate(('Maximum', 'Balanced', 'Light')):
            button = QPushButton(title)
            button.setCheckable(True)
            button.setChecked(index == (level if level in (0, 1, 2) else 0))
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _, i=index: self.voice_level_chosen.emit(i))
            self.voice_levels.addButton(button)
            self.level_buttons.append(button)
        grid.addRow(_label('Noise reduction'), suitesettings.Segmented(self.level_buttons))
        controls.addLayout(grid)
        box.addWidget(self.voice_controls)
        # The module: its status and Install (not installed: on its own in the first section), or
        # Remove (installed by Hanami: in Setup, over VB-CABLE, as VB-CABLE's own row is)
        self.module_block = QWidget()
        block = QVBoxLayout(self.module_block)
        block.setContentsMargins(0, 0, 0, 0)
        block.setSpacing(box.spacing())
        row = QHBoxLayout()
        row.setSpacing(8)
        self.module_status = _label('', wrap=True)
        row.addWidget(self.module_status, 1)
        self.module_install = QPushButton('Install')
        self.module_install.setProperty('role', 'primary')
        self.module_install.clicked.connect(lambda: self.voice_module_asked.emit('install'))
        # installed: Check for updates, which becomes Update once a newer release is known
        self.module_update = QPushButton('Check for updates')
        self.module_update.clicked.connect(
            lambda: self.voice_module_asked.emit('update' if self.module_update.property('role') else 'check'))
        self.module_remove = QPushButton('Remove')
        self.module_remove.setAccessibleName('Remove noise suppression')
        self.module_remove.clicked.connect(lambda: self.voice_module_asked.emit('remove'))
        for button in (self.module_install, self.module_update, self.module_remove):
            button.setCursor(Qt.PointingHandCursor)
            row.addWidget(button, 0, Qt.AlignRight)     # (at the right, with the status hidden too)
        block.addLayout(row)
        # installed: what the last look at its releases found (a newer version, up to date)
        self.module_note = _label('', suitesettings.SMALL, role='dim', wrap=True)
        block.addWidget(self.module_note)
        # what it is, while it isn't installed: the page had only "not installed" to go on
        self.module_about = _label(voice.ABOUT, suitesettings.SMALL, role='dim', wrap=True)
        block.addWidget(self.module_about)
        self.module_progress = QProgressBar()
        self.module_progress.setTextVisible(False)
        self.module_progress.setFixedHeight(6)
        block.addWidget(self.module_progress)
        self.module_problem = _label('', suitesettings.SMALL, role='error', wrap=True)
        block.addWidget(self.module_problem)
        box.addWidget(self.module_block)
        layout.addWidget(self.voice_section)
        self.cable_section, self._setup_box = _section('Setup')
        box = self._setup_box
        row = QHBoxLayout()
        row.setSpacing(8)
        self.cable_status = _label('', wrap=True)
        box.addWidget(self.cable_status)
        row.addStretch(1)
        self.cable_install = QPushButton('Install VB-CABLE')
        self.cable_install.setProperty('role', 'primary')   # the step left before the switch turns on
        self.cable_install.clicked.connect(lambda: self.cable_asked.emit('install'))
        self.cable_rename = QPushButton('Rename VB-CABLE devices')
        self.cable_rename.clicked.connect(lambda: self.cable_asked.emit('rename'))
        self.cable_remove = QPushButton('Remove VB-CABLE')
        self.cable_remove.clicked.connect(lambda: self.cable_asked.emit('remove'))
        for button in (self.cable_install, self.cable_rename, self.cable_remove):
            button.setCursor(Qt.PointingHandCursor)
            button.hide()                           # until VB-CABLE's state is known (show_cable)
            row.addWidget(button)
        box.addLayout(row)
        self.cable_problem = _label('', suitesettings.SMALL, role='error', wrap=True)
        self.cable_problem.hide()
        box.addWidget(self.cable_problem)
        # VB-CABLE's licence: its origin, and that it is donationware (vb-audio.com/Services/licensing.htm)
        self.cable_credit = _label('', suitesettings.SMALL, role='dim', wrap=True)
        self.cable_credit.setTextFormat(Qt.RichText)
        self.cable_credit.setOpenExternalLinks(True)
        self._show_cable_credit()
        box.addWidget(self.cable_credit)
        layout.addWidget(self.cable_section)

        layout.addStretch(1)
        self.show_module(voice.installed())
        return page

    def show_module(self, installed: bool, busy: str = '', fraction: float | None = None, problem: str = '',
                    removable: bool = False, cable_busy: bool = False, version: str = '', newer: str = '',
                    checking: bool = False, latest: bool = False) -> None:
        """The noise suppression module as it is: installed or not; while it is installed, updated or
        removed, what is happening (busy) and how far (fraction, None if unknown); what went wrong.
        removable: Hanami installed it (a build of its own on this PC is not removed from here).
        version: the copy's own ('' if not told); newer: a newer release's, if one is known; checking:
        GitHub is being asked now; latest: it was asked, and this copy is the newest."""
        self.voice_controls.setVisible(installed)
        self.cable_section.setVisible(installed)
        # installed, its row is the first in Setup; not, it is all the first section holds
        home = self._setup_box if installed else self._voice_box
        if home.indexOf(self.module_block) < 0:
            home.insertWidget(0 if installed else home.count(), self.module_block)
        if busy:
            text = busy
        elif not installed:
            text = voice.NOT_INSTALLED
        else:
            text = voice.installed_line(version)
        self.module_status.setText(text)
        note = voice.update_line(version, newer, checking, latest) if installed and not busy else ''
        self.module_note.setText(note)
        self.module_note.setVisible(bool(note))
        self.module_install.setVisible(not installed and not busy)
        self.module_about.setVisible(not installed and not busy)
        self.module_remove.setVisible(installed and removable and not busy)
        self.module_remove.setEnabled(not cable_busy)
        update = self.module_update
        update.setVisible(installed and not busy)
        update.setText('Update' if newer else 'Check for updates')
        update.setAccessibleName('Update noise suppression' if newer else 'Check noise suppression for updates')
        if (update.property('role') or '') != ('primary' if newer else ''):
            update.setProperty('role', 'primary' if newer else '')
            update.style().unpolish(update)
            update.style().polish(update)
        update.setEnabled(not checking and not cable_busy)
        self.module_progress.setVisible(bool(busy))
        if busy:
            self.module_progress.setRange(0, 1000 if fraction is not None else 0)
            if fraction is not None:
                self.module_progress.setValue(int(1000 * max(0.0, min(1.0, fraction))))
        self.module_problem.setText(problem)
        self.module_problem.setVisible(bool(problem) and not busy)

    def _voice_mic_edited(self, *_) -> None:
        if self.voice_mic.signalsBlocked():
            return
        mic_id, name = self.voice_mic.currentData() or ('', '')
        self.voice_mic_chosen.emit(mic_id, name)

    def show_microphones(self, mics: list, chosen: tuple[str, str]) -> None:
        """The microphones plugged in now (audio.Output), with the one chosen ((id, name); ('', '')
        for Windows' default) - one chosen but not plugged in is still there."""
        combo, (chosen_id, chosen_name) = self.voice_mic, chosen
        combo.blockSignals(True)
        combo.clear()
        combo.addItem('Default microphone', ('', ''))
        for mic in mics:
            combo.addItem(mic.name, (mic.id, mic.name))
        if chosen_id and chosen_id not in {mic.id for mic in mics}:
            combo.addItem(f'{chosen_name or chosen_id} (not connected)', (chosen_id, chosen_name))
        combo.setCurrentIndex(next((i for i in range(combo.count()) if combo.itemData(i)[0] == chosen_id), 0))
        combo.setToolTip(combo.currentText())
        combo.blockSignals(False)

    def show_cable(self, cable, busy: str = '', problem: str = '') -> None:
        """VB-CABLE as it is (voice.Cable): installed or not, carried by the module or not, waiting
        for a restart of Windows, its devices renamed or not - and, while its helper runs, that
        (busy); what went wrong, if it did."""
        install, rename, remove = self.cable_install, self.cable_rename, self.cable_remove
        waiting = bool(cable.pending)
        install.setVisible(not cable.installed and not waiting)
        rename.setVisible(cable.installed and not waiting and cable.rename and not cable.renamed)
        remove.setVisible(cable.installed and not waiting)
        if busy:
            text = busy
        elif cable.pending == 'install':
            text = voice.RESTART_INSTALL
        elif cable.pending == 'remove':
            text = voice.RESTART_REMOVE
        elif cable.installed and cable.rename and not cable.renamed:
            text = 'VB-CABLE is installed. Its devices were not renamed.'
        elif cable.installed:
            text = 'VB-CABLE is installed.'
        elif not cable.bundled:
            text = 'VB-CABLE is not included in this build of noise suppression.'
        else:
            text = 'VB-CABLE is not installed.'
        self.cable_status.setText(text)
        for button in (install, rename, remove):
            button.setEnabled(cable.bundled and not busy)
        self.cable_problem.setText(problem)
        self.cable_problem.setVisible(bool(problem))

    def show_voice(self, line: str, usable: bool) -> None:
        """The noise suppression's status line - and its switch, which turns it on only once there is
        VB-CABLE to send it to and the module is installed (usable). It can always be turned off."""
        self.voice_status.setText(line)
        self.voice_on.setEnabled(usable or self.voice_on.isChecked())

    def show_start_with_windows(self, on: bool | None) -> None:
        """Whether Hanami starts at sign-in, as Windows has it - None while that isn't known yet,
        and the switch waits."""
        self.startup.blockSignals(True)
        self.startup.setChecked(bool(on))
        self.startup.blockSignals(False)
        self.startup.setEnabled(on is not None)

    def set_voice_on(self, on: bool) -> None:
        """Turned on or off elsewhere (off as VB-CABLE is removed): the switch shows it."""
        self.voice_on.blockSignals(True)
        self.voice_on.setChecked(on)
        self.voice_on.blockSignals(False)

    def _show_cable_credit(self) -> None:
        link = f'style="color:{theme.ink()}; text-decoration:none"'
        self.cable_credit.setText(f'VB-CABLE by VB-Audio Software (<a href="https://www.vb-cable.com" {link}>'
                                  f'www.vb-cable.com</a>) is donationware. Donations are welcome.')

    def _screen_text(self, on: bool, hotkey: str) -> QWidget:
        page, layout = self._page('Screen text', '')
        frame, box = _section('Copy text from the screen')
        holder, self.text_on = _switch('Open with a keyboard shortcut', '', on)
        self.text_on.toggled.connect(self._text_edited)
        box.addWidget(holder)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.text_key = self._shortcut(row, 'Copy text from the screen', hotkey)
        self.text_key.editingFinished.connect(self._text_edited)
        self.text_key.keySequenceChanged.connect(lambda keys: keys.isEmpty() and self._text_edited())
        row.addWidget(self.text_key)
        row.addStretch(1)
        box.addLayout(row)
        self.text_problem = _label('', suitesettings.SMALL, role='error', wrap=True)
        self.text_problem.hide()
        box.addWidget(self.text_problem)
        layout.addWidget(frame)
        layout.addStretch(1)
        return page

    def show_text_problem(self, problem: str) -> None:
        self.text_problem.setText(problem)
        self.text_problem.setVisible(bool(problem))

    def _text_edited(self, *_) -> None:
        keys = self.text_key.keySequence()
        hotkey = keys.toString(QKeySequence.PortableText) if not keys.isEmpty() else ''
        self.text_changed.emit(self.text_on.isChecked(), hotkey)

    def show_outputs(self, outputs: list, chosen: dict) -> None:
        """The sound outputs plugged in now, with the ones chosen as speakers and headphones
        ({'speakers': (id, name) or None, ...}) - one chosen but not plugged in is still there."""
        for which, combo in self.output_choices.items():
            picked = chosen.get(which)
            combo.blockSignals(True)
            combo.clear()
            combo.addItem('None', ('', ''))
            for output in outputs:
                combo.addItem(output.name, (output.id, output.name))
            if picked and picked[0] not in {output.id for output in outputs}:
                combo.addItem(f'{picked[1]} (not connected)', tuple(picked))
            index = next((i for i in range(combo.count()) if picked and combo.itemData(i)[0] == picked[0]), 0)
            combo.setCurrentIndex(index)
            combo.setToolTip(combo.currentText())
            combo.blockSignals(False)

    def show_sound_problem(self, problem: str) -> None:
        self.sound_problem.setText(problem)
        self.sound_problem.setVisible(bool(problem))

    def _updates(self, check: bool, notify: bool, auto: bool, hanami: bool = True) -> QWidget:
        page, layout = self._page('Updates', '')
        frame, box = _section('')
        # One choice where there were three switches: telling or installing needs looking, and
        # an app that installs by itself needs no telling.
        group, choices = suitesettings.group('When an app has an update')
        box.addWidget(group)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.update_choice = QButtonGroup(self)
        self.update_buttons: dict[str, QPushButton] = {}
        chosen = 'off' if not check else 'install' if auto else 'tell'
        for name, title in UPDATE_CHOICES.items():
            button = QPushButton(title)
            button.setCheckable(True)
            button.setChecked(name == chosen)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _, n=name: self._updates_edited(n))
            self.update_choice.addButton(button)
            self.update_buttons[name] = button
        row.addWidget(suitesettings.Segmented(list(self.update_buttons.values())))
        row.addStretch(1)
        choices.addLayout(row)
        self.update_line = _label('', suitesettings.SMALL, role='dim', wrap=True)
        choices.addWidget(self.update_line)
        holder, self.hanami_auto = _switch('Update Hanami automatically', 'Hanami restarts to update.', hanami)
        self.hanami_auto.toggled.connect(self.hanami_updates_changed)
        box.addWidget(holder)
        self._show_update_choice(chosen)
        layout.addWidget(frame)

        frame, box = _section('Update status')
        # The status can span several lines. Never let it push either action
        # past the right edge of a vertically scrolling page.
        self.checked = _label('', suitesettings.SMALL, role='dim', wrap=True)
        box.addWidget(self.checked)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.check_button = QPushButton('Check for updates')
        self.check_button.setCursor(Qt.PointingHandCursor)
        self.check_button.clicked.connect(self.check_now)
        row.addWidget(self.check_button)
        row.addStretch(1)
        self.update_now = QPushButton('Update Hanami')
        self.update_now.setProperty('role', 'primary')
        self.update_now.setCursor(Qt.PointingHandCursor)
        self.update_now.clicked.connect(self.update_hanami_now)
        self.update_now.hide()                      # until there is a newer Hanami to put in
        row.addWidget(self.update_now)
        box.addLayout(row)
        layout.addWidget(frame)

        self.available, rows = _section('Available updates')
        self.available.hide()
        self.update_rows = {}
        for name in [app.name for app in SUITE] + ['Noise suppression', 'Hanami']:
            holder = QWidget()
            line = QHBoxLayout(holder)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(12)
            label = _label('', wrap=True)
            label.setTextFormat(Qt.PlainText)
            line.addWidget(label, 1)
            if name != 'Hanami':
                review = QPushButton('Review')
                review.setAccessibleName(f'Review {name} update')
                review.setCursor(Qt.PointingHandCursor)
                if name == 'Noise suppression':
                    review.clicked.connect(lambda: self.open_page('Noise suppression'))
                else:
                    review.clicked.connect(lambda _, n=name: self.review_update.emit(n))
                line.addWidget(review)
            holder.hide()
            rows.addWidget(holder)
            self.update_rows[name] = holder, label
        self.update_apps = QPushButton('Update closed apps')
        self.update_apps.setCursor(Qt.PointingHandCursor)
        self.update_apps.setToolTip('Update available apps without closing any running programs.')
        self.update_apps.clicked.connect(self.update_closed)
        rows.addWidget(self.update_apps, 0, Qt.AlignRight)
        layout.addWidget(self.available)
        layout.addStretch(1)
        return page

    def _about(self) -> QWidget:
        page, layout = self._page('About', '')
        frame, box = _section('')
        row = QHBoxLayout()
        row.setSpacing(16)
        logo = theme.Label()
        logo.setPixmap(icons.render_app_icon(64))
        row.addWidget(logo, 0, Qt.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(16)                        # title, text and buttons evenly apart, as on the cards
        words.addWidget(suitesettings.heading(f'Hanami {__version__}', 17))
        words.addWidget(_label('Hanami opens, installs and updates the suite’s apps.', suitesettings.SMALL, role='dim', wrap=True))
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        notes = QPushButton('Release notes')
        notes.clicked.connect(lambda: self.show_page.emit('Hanami'))
        source = QPushButton('Source code')
        source.clicked.connect(lambda: self.open_url.emit(SOURCE))
        for button in (notes, source):
            button.setCursor(Qt.PointingHandCursor)
            buttons.addWidget(button)
        buttons.addStretch(1)
        words.addLayout(buttons)
        row.addLayout(words, 1)
        box.addLayout(row)
        layout.addWidget(frame)
        frame, box = _section('Thanks')
        box.addWidget(_label('MIT licence · made by blossqt', suitesettings.SMALL, role='dim'))
        layout.addWidget(frame)
        layout.addStretch(1)
        return page

    # ------------------------------------------------------------------ changes

    def _startup_edited(self, *_, emit: bool = True) -> None:
        if emit:
            self.startup_changed.emit(self.startup.isChecked(),
                                      [name for name, check in self.start_with.items() if check.isChecked()])

    def _panel_edited(self, *_, emit: bool = True) -> None:
        on = self.panel_on.isChecked()
        for button in [*self.edge_buttons.values(), *self.tab_sliders.values(), *self.button_switches.values(),
                       self.sensitivity_slider]:
            button.setEnabled(on)
        self._buttons_edited(emit=False)
        if hasattr(self, 'pin_note'):
            self._show_pinned(self.pin_note.text() if self.pin_note.isVisible() else '')
        if hasattr(self, 'page_switches'):
            self._pages_edited(emit=False)
        edge = next((name for name, button in self.edge_buttons.items() if button.isChecked()), 'right')
        if emit:
            self.panel_changed.emit(edge if on else '')

    def show_sensors(self, state, busy: str = '', problem: str = '') -> None:
        """Hanami Sensors as it is (sensors.State): installed or not, up to date or not, what it
        needs - and, while its setup runs, that (busy); what went wrong, if it did."""
        install, remove = self.sensors_install, self.sensors_remove
        install.setText('Update' if state.outdated else 'Install')
        install.setVisible(not state.installed or state.outdated)
        remove.setVisible(bool(state.installed))
        ready = bool(state.bundled) and state.pawnio and state.dotnet
        if busy:
            text = busy
        elif not state.bundled:
            text = 'Not in this build of Hanami.'
        elif state.installed and state.outdated:
            text = f'Version {state.installed} is installed. Version {state.bundled} is available.'
        elif state.installed:
            text = 'Installed.'
        elif not state.pawnio:
            text = 'Requires PawnIO, which is not installed (pawnio.eu).'
        elif not state.dotnet:
            text = 'Requires the Microsoft .NET 10 Runtime.'
        else:
            text = 'Not installed.'
        self.sensors_status.setText(text)
        install.setEnabled(ready and not busy)
        remove.setEnabled(not busy)
        self.sensors_problem.setText(problem)
        self.sensors_problem.setVisible(bool(problem))

    def show_monitors(self, names: list[str] | None) -> None:
        """The monitors with a brightness to set, by name - None while they are still being looked for."""
        if names is None:
            text = 'Looking for monitors…'
        elif names:
            text = 'Found: ' + ', '.join(names) + '.'
        else:
            text = 'No monitor has DDC/CI turned on.'
        self.monitors_found.setText(text)

    def _panel_apps(self, hidden) -> QWidget:
        """A tick for each of the suite's apps, two by two, as under Starting up."""
        group, choices = suitesettings.group('Apps')
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(8)
        self.panel_app_checks: dict[str, QCheckBox] = {}
        for index, app in enumerate(self._apps):
            check = QCheckBox(app.name)
            check.setChecked(app.name not in hidden)
            check.setCursor(Qt.PointingHandCursor)
            check.toggled.connect(self._panel_apps_edited)
            self.panel_app_checks[app.name] = check
            grid.addWidget(check, index // 2, index % 2)
        grid.setColumnStretch(2, 1)
        choices.addLayout(grid)
        return group

    def _panel_apps_edited(self, *_) -> None:
        self.panel_apps_changed.emit([name for name, check in self.panel_app_checks.items() if not check.isChecked()])

    def _pages_edited(self, *_, emit: bool = True) -> None:
        """The panel's pages: at least one stays - the last one on can't be turned off. The apps
        page's apps are chosen only while it is on."""
        names = [name for name, check in self.page_switches.items() if check.isChecked()]
        on = self.panel_on.isChecked()
        for check in self.page_switches.values():
            check.setEnabled(on and not (check.isChecked() and len(names) == 1))
        for check in self.panel_app_checks.values():
            check.setEnabled(on and 'apps' in names)
        if emit and names:
            self.pages_changed.emit(names)

    def _buttons_edited(self, *_, emit: bool = True) -> None:
        """The panel's buttons. The brightness sliders are in the volume and brightness drop-down,
        so they have nothing to choose without it."""
        names = [name for name, check in self.button_switches.items() if check.isChecked()]
        self.brightness_switch.setEnabled(self.panel_on.isChecked() and 'levels' in names)
        if emit:
            self.buttons_changed.emit(names)

    def _sensitivity_edited(self, value: int) -> None:
        self.sensitivity_shown.setText(f'{value}%')
        self.sensitivity_changed.emit(value)

    def _tab_edited(self) -> None:
        s = self.tab_sliders
        self.tab_changed.emit(s['length'].value(), s['thickness'].value(), s['opacity'].value())

    # ------------------------------------------------------------------ what is pinned

    def _show_pinned(self, note: str = '') -> None:
        """The list of what is pinned - each with its icon, where it is and a button to unpin it -
        and the buttons to pin more, while there is room."""
        from . import pins
        while self._pin_rows.count():
            item = self._pin_rows.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()                # at once: deleted only once Qt next gets round to it
                item.widget().deleteLater()
        ratio = self.devicePixelRatioF()
        for index, pin in enumerate(self.pinned):
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(12)
            icon = theme.Label()
            icon.setPixmap(pins.icon(pin, 20, ratio))
            line.addWidget(icon)
            line.addWidget(_Elided(pin.name, least=150))
            line.addWidget(_Elided(pin.target, Qt.ElideMiddle, size=suitesettings.SMALL, role='dim'))
            line.addStretch(1)
            remove = QPushButton('Remove')
            remove.setCursor(Qt.PointingHandCursor)
            remove.setAccessibleName(f'Remove {pin.name}')
            remove.clicked.connect(lambda _=False, i=index: self._remove_pin(i))
            line.addWidget(remove)
            self._pin_rows.addWidget(row)
        if not self.pinned:
            self._pin_rows.addWidget(_label('No shortcuts yet.', suitesettings.SMALL, role='dim'))
        room = len(self.pinned) < pins.MOST
        for widget in (self.add_file, self.add_folder, self.address, self.add_site):
            widget.setEnabled(room and self.panel_on.isChecked())
        self.pin_note.setText(note or ('' if room else f'The panel holds up to {pins.MOST} shortcuts.'))
        self.pin_note.setVisible(bool(self.pin_note.text()))

    def _pin(self, pin) -> None:
        from . import pins
        if any(p.kind == pin.kind and p.target.lower() == pin.target.lower() for p in self.pinned):
            self._show_pinned(f'{pin.name} is already pinned.')
            return
        if len(self.pinned) >= pins.MOST:
            return
        self.pinned = self.pinned + [pin]
        self.pins_changed.emit(list(self.pinned))
        self._show_pinned()

    def _remove_pin(self, index: int) -> None:
        self.pinned = [pin for i, pin in enumerate(self.pinned) if i != index]
        self.pins_changed.emit(list(self.pinned))
        self._show_pinned()

    def _choose_file(self) -> None:
        from . import pins
        # A shortcut stays a shortcut: Discord's, say, starts it through its updater.
        path, _ = QFileDialog.getOpenFileName(self, 'Add a program or file', str(Path.home() / 'Desktop'),
                                              'All files (*)', options=QFileDialog.DontResolveSymlinks)
        if path:
            self._pin(pins.for_path(path))

    def _choose_folder(self) -> None:
        from . import pins
        path = QFileDialog.getExistingDirectory(self, 'Add a folder', str(Path.home()))
        if path:
            self._pin(pins.for_path(path))

    def _add_website(self) -> None:
        from . import pins
        pin = pins.for_address(self.address.text())
        if pin is None:
            self._show_pinned('That is not a website address.' if self.address.text().strip() else '')
            return
        self.address.clear()
        self._pin(pin)

    def _sound_edited(self, *_) -> None:
        keys = self.sound_key.keySequence()
        hotkey = keys.toString(QKeySequence.PortableText) if not keys.isEmpty() else ''
        self.sound_changed.emit(self.sound_on.isChecked(), hotkey)

    def _output_edited(self, which: str) -> None:
        combo = self.output_choices[which]
        if combo.signalsBlocked():
            return
        output_id, name = combo.currentData() or ('', '')
        self.output_chosen.emit(which, output_id, name)

    def _updates_edited(self, choice: str) -> None:
        self._show_update_choice(choice)
        self.updates_changed.emit(choice != 'off', choice != 'off', choice == 'install')

    def _show_update_choice(self, choice: str) -> None:
        self.update_line.setText(UPDATE_LINES[choice])
        self.update_line.setVisible(bool(UPDATE_LINES[choice]))
        self.hanami_auto.setEnabled(choice != 'off')        # it finds its own updates the same way

    def show_hanami_update(self, version: str, updating: bool) -> None:
        """The button to update Hanami now: with a newer one (version) to put in - and, once
        asked, what it is doing until Hanami restarts."""
        self.update_now.setVisible(bool(version))
        self.update_now.setEnabled(not updating)
        self.update_now.setText(f'Updating to {version}…' if updating else f'Update Hanami to {version}')

    def show_available(self, updates: dict[str, str], statuses: dict[str, str] | None = None) -> None:
        statuses = statuses or {}
        for name, (row, label) in self.update_rows.items():
            version = updates.get(name)
            row.setVisible(bool(version))
            if version:
                suffix = f'  \u00b7  {statuses[name]}' if statuses.get(name) else ''
                label.setText(f'{name}  {version}{suffix}')
        self.update_apps.setVisible(any(not status for status in statuses.values()))
        self.available.setVisible(bool(updates))

    def show_checked(self, text: str, checking: bool) -> None:
        self.checked.setText(text)
        self.check_button.setEnabled(not checking)

    def _appearance_changed(self) -> None:
        """The look, or light or dark, changed (here, or in another copy): the choices show it."""
        try:
            for name, button in self.mode_buttons.items():
                button.setChecked(theme.mode() == name)
            for line in self.findChildren(QLabel, 'about'):
                _indent(line)
            self._show_cable_credit()
            self.nav.update()
        except RuntimeError:                                # the window has gone
            pass
