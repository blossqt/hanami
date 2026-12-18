r"""Hanami's settings for starting up, and the apps that start with it - offscreen.

    %LOCALAPPDATA%\HanamiBuild\venv\Scripts\python.exe tests\test_settings.py

Hanami runs here under names of its own (its settings file, its local socket,
its tray link), never the real ones, and starts no app: what it would start is
written down instead.
"""

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

WORK = Path(tempfile.mkdtemp(prefix='hanami-settings-'))
os.environ.update(QT_QPA_PLATFORM='offscreen', HANAMI_SETTINGS=str(WORK / 'hanami.ini'), HANAMI_FEEL_LOG=str(WORK / 'feel.log'),
                  HANAMI_INSTANCE='hanami-settings-test', HANAMI_PIPE='hanami-tray-settings-test',
                  HANAMI_VOICE_MEMORY=f'Local\\HanamiVoiceSettingsTest-{os.getpid()}')
os.environ.pop('HANAMI_DEV', None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QSlider  # noqa: E402

qt = QApplication.instance() or QApplication([])

from hanami import app as hanami  # noqa: E402
from hanami.ui.settings import SettingsWindow  # noqa: E402

# The sign-in switch, stood in for: the real one makes and asks about this PC's own sign-in task
# (schtasks, through subprocess, which some tests stand in for too).
SIGN_IN = {'on': False}
hanami.win32.starts_with_windows = lambda: SIGN_IN['on']
hanami.win32.set_start_with_windows = lambda on: SIGN_IN.update(on=on)
hanami.win32.refresh_start_with_windows = lambda: None


class StartWithTests(unittest.TestCase):
    def test_the_apps_can_be_chosen_whether_or_not_hanami_starts_at_sign_in(self):
        window = SettingsWindow(['Keytap'], False, (True, True, False))
        changed = []
        window.startup_changed.connect(lambda on, names: changed.append((on, names)))
        self.assertTrue(all(check.isEnabled() for check in window.start_with.values()))
        window.start_with['Dropshift'].setChecked(True)
        self.assertEqual(changed[-1], (False, ['Keytap', 'Dropshift']))

    def test_hanami_opened_by_hand_starts_them_too(self):
        hanami.Settings().start_with = ['Keytap', 'Grabbit']
        started = []
        stand_ins = {'open_app': lambda self, name, startup=False: started.append((name, startup)),
                     'show_window': lambda self: None,
                     'check_releases': lambda self: None,
                     'is_running': lambda self, name: name == 'Grabbit'}
        originals = {name: getattr(hanami.Controller, name) for name in stand_ins}
        dev, hanami.DEV = hanami.DEV, False
        for name, stand_in in stand_ins.items():
            setattr(hanami.Controller, name, stand_in)
        try:
            controller = hanami.Controller(startup=False)              # not at sign-in
            loop = QEventLoop()
            QTimer.singleShot(3500, loop.quit)
            loop.exec()
            self.assertEqual(started, [('Keytap', True)], 'in the background, and one running is left be')
            controller._server.close()
        finally:
            hanami.DEV = dev
            for name, original in originals.items():
                setattr(hanami.Controller, name, original)

    def test_a_card_says_starting_until_the_app_is_up(self):
        from hanami.ui.launcher import AppCard, CardState
        card = AppCard(hanami.catalog.BY_NAME['Dropshift'])
        here = Path(sys.executable)
        card.show_state(CardState(exe=here, starting=True))
        self.assertEqual((card.open.text(), card.open.isEnabled()), ('Starting…', False))
        card.show_state(CardState(exe=here, running=True))
        self.assertEqual((card.open.text(), card.open.isEnabled()), ('Open', True))
        card.show_state(CardState(exe=here))
        self.assertEqual(card.open.text(), 'Start')

    def test_every_chosen_app_is_started_however_qt_answers(self):
        """PySide6 6.11's startDetached answers a bare bool, which Hanami once took for a pair - and
        stopped, with a TypeError, after the first app it started. Nothing is started here: the
        process is a stand-in that writes down what it was asked."""
        settings = hanami.Settings()
        settings.start_with = ['Keytap', 'Dropshift', 'Homework Hub']
        for name in settings.start_with:
            settings.set_exe(name, sys.executable)                     # any file that is there
        asked = []

        class Process:
            answer = True

            def setProgram(self, program):
                self.args = []

            def setArguments(self, args):
                self.args = args

            def setWorkingDirectory(self, folder):
                pass

            def setProcessEnvironment(self, environment):
                pass

            def startDetached(self):
                asked.append(self.args)
                if Process.answer == 'fail' and len(asked) == 1:
                    raise OSError('could not start')
                return Process.answer

        stand_ins = {'show_window': lambda self: None, 'check_releases': lambda self: None,
                     'is_running': lambda self, name: False}
        originals = {name: getattr(hanami.Controller, name) for name in stand_ins}
        real_process = hanami.QProcess
        hanami.QProcess = Process
        for name, stand_in in stand_ins.items():
            setattr(hanami.Controller, name, stand_in)
        dev, hanami.DEV = hanami.DEV, True          # so it starts nothing by itself, later
        try:
            controller = hanami.Controller(startup=False)
            for answer in (True, (True, 4321), 'fail'):
                Process.answer, asked[:] = answer, []
                controller._start_chosen()
                self.assertEqual(asked, [['--startup'], [], ['--no-window']], f'all three, answered {answer!r}')
            Process.answer, asked[:] = True, []
            controller.open_app('Homework Hub')                         # its Open button
            self.assertEqual(asked, [[]], 'opened by hand, it opens its window')
            self.assertTrue(controller.card_state('Dropshift').starting, 'its card says "Starting…"')
            hanami.Controller.is_running = lambda self, name: True             # and now it is up
            controller._refresh()
            self.assertFalse(controller.card_state('Dropshift').starting)
            controller._server.close()
        finally:
            hanami.DEV = dev
            hanami.QProcess = real_process
            for name, original in originals.items():
                setattr(hanami.Controller, name, original)
            settings.start_with = []
            for name in ('Keytap', 'Dropshift', 'Homework Hub'):
                settings.set_exe(name, '')


class _Monitors:
    """Stands in for brightness.Monitors: no real monitor is read, nor set, in these tests."""

    def __init__(self, found):
        self.found, self.looked, self.sent = found, 0, []

    def look(self):
        self.looked += 1

    def set(self, key, percent):
        self.sent.append((key, percent))


class _Controlled(unittest.TestCase):
    """A Controller of the test's own, with nothing it would do by itself, and the suite's choices
    in a throwaway registry key."""

    def setUp(self):
        from unittest import mock
        from hanami.ui import suitetheme
        self._monitors = mock.patch.object(hanami.brightness, 'Monitors', _Monitors)
        self._monitors.start()
        self.volume_now, self.volumes_set = None, []        # never the real volume: no output, unless a test says
        self._volume = [mock.patch.object(hanami.audio, 'volume', lambda: self.volume_now),
                        mock.patch.object(hanami.audio, 'set_volume', self.volumes_set.append)]
        for patch in self._volume:
            patch.start()
        self.suitetheme = suitetheme
        self._key = suitetheme._LOOK_KEY
        suitetheme._LOOK_KEY = r'Software\blossqt\SuiteSettingsTest'
        stand_ins = {'show_window': lambda self: None, 'check_releases': lambda self: None}
        self._originals = {name: getattr(hanami.Controller, name) for name in stand_ins}
        for name, stand_in in stand_ins.items():
            setattr(hanami.Controller, name, stand_in)
        self._dev, hanami.DEV = hanami.DEV, True
        self.controller = hanami.Controller(startup=False)
        self.told = []
        self.controller.tray.showMessage = lambda title, body, icon, ms: self.told.append((title, body))

    def settle_sound(self) -> None:
        """Until what was asked of the sound's own thread is done, and answered here."""
        until = time.monotonic() + 3
        while not self.controller._sound.idle() and time.monotonic() < until:
            qt.processEvents()
            time.sleep(0.005)
        self.assertTrue(self.controller._sound.idle(), "the sound's thread answered")

    def tearDown(self):
        import winreg
        self.settle_sound()
        self.controller.hotkeys.clear()
        self.controller._server.close()
        self._monitors.stop()
        for patch in self._volume:
            patch.stop()
        hanami.DEV = self._dev
        for name, original in self._originals.items():
            setattr(hanami.Controller, name, original)
        self.suitetheme._LOOK_KEY = self._key
        self.suitetheme._game_quiet = False
        self.suitetheme._game_callbacks.clear()
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r'Software\blossqt\SuiteSettingsTest')
        except OSError:
            pass


class GameTests(_Controlled):
    """Which window is in front is a stand-in: whatever really is (a game, say) is left out of it."""

    def setUp(self):
        super().setUp()
        from unittest import mock
        self.in_front = False
        self._front = mock.patch.object(self.suitetheme, 'game_in_front', lambda: self.in_front)
        self._front.start()
        self.suitetheme._check_game()

    def tearDown(self):
        self._front.stop()
        super().tearDown()

    def game(self, there: bool) -> None:
        self.in_front = there
        self.suitetheme._check_game()

    def test_notifications_wait_until_the_game_is_left(self):
        icon = hanami.icons.app_icon()
        self.game(True)
        self.controller._notified('Grabbit', 'Clip.mp4', 'Finished')
        self.controller._notified('Keytap', 'Keytap', 'Locked')
        self.assertEqual(self.told, [], 'nothing over the game')
        self.game(False)                                                # the game is left
        self.assertEqual(self.told, [('2 notifications', 'Clip.mp4: Finished\nKeytap: Locked')])
        self.controller._say('Hanami', 'Dropshift 0.2 is out.', icon)
        self.assertEqual(self.told[-1], ('Hanami', 'Dropshift 0.2 is out.'), 'and at once, after')

    def test_one_alone_is_told_as_it_was(self):
        self.game(True)
        self.controller._notified('Grabbit', 'Clip.mp4', 'Finished')
        self.game(False)
        self.assertEqual(self.told, [('Clip.mp4', 'Finished')])

    def test_the_games_page_chooses_for_the_suite(self):
        window = SettingsWindow([], False, (True, True, False))
        window.game_quiet.setChecked(False)
        self.assertFalse(self.suitetheme.game_quiet_chosen())
        self.assertFalse(window.download_buttons['pause'].isEnabled(), 'nothing to choose while it is off')
        window.game_quiet.setChecked(True)
        window.download_buttons['pause'].click()
        self.assertEqual(self.suitetheme.game_downloads(), 'pause')


class GlassClearSettingTests(_Controlled):
    """The glass's transparency: no longer chosen (2026-12-04) - always the clearest."""

    def test_there_is_no_transparency_slider(self):
        window = SettingsWindow([], False, (True, True, False))
        self.assertFalse(hasattr(window, 'clear_slider'))
        names = [slider.accessibleName() for slider in window.findChildren(QSlider)]
        self.assertNotIn('Glass transparency', names)
        window.close()


class SoundTests(_Controlled):
    """The speakers and the headphones: chosen in Settings, switched between from the main window
    and with the hotkey. Windows' outputs are stand-ins - the real ones are never changed."""

    def setUp(self):
        super().setUp()
        from unittest import mock
        from hanami import audio
        self.audio = audio
        self.outputs = [audio.Output('nv', 'Speakers (NVIDIA Broadcast)'), audio.Output('hp', 'Headphones (Protocol Max)'),
                        audio.Output('tc', 'TYPEC (NVIDIA High Definition Audio)'),
                        audio.Output('ed', 'Speakers (EDIFIER M230)')]
        self.now = 'ed'
        self._patches = [mock.patch.object(audio, 'outputs', lambda: list(self.outputs)),
                         mock.patch.object(audio, 'current', lambda: self.now),
                         mock.patch.object(audio, 'choose', lambda output_id: self._choose(output_id))]
        for patch in self._patches:
            patch.start()
        self.controller.show_settings = lambda page='': self.asked_settings.append(page)
        self.asked_settings = []

    def _choose(self, output_id):
        self.now = output_id

    def tearDown(self):
        for patch in self._patches:
            patch.stop()
        if self.controller.sound_popup is not None:
            self.controller.sound_popup.hide()
        if self.controller.window is not None:
            self.controller.window.close()
        s = self.controller.settings
        s.set_sound(True, hanami.SOUND_HOTKEY)
        for which in ('speakers', 'headphones'):
            s.set_output(which, '', '')
        s._store.remove('sound/guessed')
        super().tearDown()

    def test_guessed_the_first_time_from_their_names(self):
        chosen = self.controller.outputs_chosen()
        self.assertEqual(chosen, {'speakers': ('ed', 'Speakers (EDIFIER M230)'),
                                  'headphones': ('hp', 'Headphones (Protocol Max)')},
                         'headphones by name; speakers what sound goes to now')
        self.now = 'nv'
        self.assertEqual(self.controller.outputs_chosen()['speakers'][0], 'ed', 'and kept, not guessed again')

    def test_the_hotkey_goes_between_the_two(self):
        self.controller.switch_sound()
        self.settle_sound()
        self.assertEqual(self.now, 'hp')
        self.assertEqual(self.controller.sound_popup.name, 'Headphones (Protocol Max)', 'and says where')
        self.controller.switch_sound()
        self.settle_sound()
        self.assertEqual(self.now, 'ed', 'back, past the two not chosen')
        self.now = 'tc'                                     # changed elsewhere, to neither
        self.controller.switch_sound()
        self.settle_sound()
        self.assertEqual(self.now, 'hp')

    def test_the_pop_up_comes_before_the_switch_is_made(self):
        import threading
        self.controller.outputs_chosen()
        held = threading.Event()
        slow = self._choose
        self._choose = lambda output_id: (held.wait(3), slow(output_id))
        try:
            self.controller.switch_sound()
            self.assertEqual(self.controller.sound_popup.name, 'Headphones (Protocol Max)', 'said at once')
            self.assertEqual(self.now, 'ed', 'while Windows is still being told')
        finally:
            held.set()
        self.settle_sound()
        self.assertEqual(self.now, 'hp')

    def test_headphones_unplugged(self):
        self.controller.outputs_chosen()
        self.outputs = [o for o in self.outputs if o.id != 'hp']
        self.controller.switch_sound()
        self.settle_sound()
        self.assertEqual(self.now, 'ed', 'nothing changed')
        self.assertEqual(self.controller.sound_popup.name, 'Headphones (Protocol Max) is not connected')

    def test_a_new_id_for_the_same_device(self):
        """Another USB port or a driver put in again: Windows' id changes, the name doesn't (the
        user's Protocol Max said it wasn't connected while it played)."""
        self.controller.outputs_chosen()
        self.outputs = [self.audio.Output('hp2', o.name) if o.id == 'hp' else o for o in self.outputs]
        self.controller.switch_sound()
        self.settle_sound()
        self.assertEqual(self.now, 'hp2')
        self.assertEqual(self.controller.sound_popup.name, 'Headphones (Protocol Max)')
        self.assertEqual(self.controller.settings.output('headphones')[0], 'hp2', 'kept from now on')
        self.outputs.append(self.audio.Output('hp3', 'Headphones (Protocol Max)'))
        self.outputs = [o for o in self.outputs if o.id != 'hp2']
        self.outputs.append(self.audio.Output('hp4', 'Headphones (Protocol Max)'))
        self.controller.switch_sound()                      # (back to the speakers)
        self.settle_sound()
        self.controller.switch_sound()
        self.settle_sound()
        self.assertEqual(self.now, 'ed', 'two of that name: not a guess between them')
        self.assertIn('is not connected', self.controller.sound_popup.name)

    def test_the_switch_finds_a_new_id_by_itself(self):
        self.controller.outputs_chosen()
        self.outputs = [self.audio.Output('hp2', o.name) if o.id == 'hp' else o for o in self.outputs]
        self.now = 'hp2'                                    # chosen in Windows' own menu
        from hanami.ui.launcher import LauncherWindow
        self.controller.window = LauncherWindow()
        self.controller.window.show()
        self.controller._show_sound('hp2')
        self.assertEqual(self.controller.window.sound.side, 'headphones')

    def test_the_switch_on_the_main_window(self):
        from hanami.ui.launcher import LauncherWindow
        controller = self.controller
        controller.window = LauncherWindow()
        controller.window.output_clicked.connect(controller.choose_output)
        controller.window.show()
        controller._update_sound()
        toggle = controller.window.sound
        self.assertEqual(toggle.side, 'speakers', 'lit where the sound goes now')
        self.assertIn('Headphones (Protocol Max)', toggle.toolTip())
        toggle.chosen.emit('headphones')                    # clicked
        self.settle_sound()
        self.assertEqual((self.now, toggle.side), ('hp', 'headphones'))
        self.assertIsNone(controller.sound_popup, 'no pop-up: the window shows it')
        self.now = 'tc'                                     # changed in Windows' own settings
        controller._refresh()
        self.assertIsNone(toggle.side, 'neither of the two')

    def test_the_window_switch_shown_or_hidden_from_settings(self):
        controller = self.controller
        window = controller._make_window()
        window.show()
        self.assertTrue(window.sound.isVisible(), 'shown until turned off')
        settings = SettingsWindow([], False, (True, True, False), (True, hanami.SOUND_HOTKEY),
                                  window_sound=controller.settings.window_sound)
        settings.window_sound_changed.connect(controller._window_sound_changed)
        try:
            self.assertTrue(settings.window_sound.isChecked())
            settings.window_sound.setChecked(False)
            self.assertFalse(window.sound.isVisible(), 'hidden at once')
            self.assertFalse(controller.settings.window_sound, 'and kept')
            window.close()
            controller.window = None
            self.assertFalse(controller._make_window().sound.isVisibleTo(controller.window),
                             'a window made later keeps it hidden')
            settings.window_sound.setChecked(True)
            self.assertTrue(controller.window.sound.isVisibleTo(controller.window))
        finally:
            controller.settings.window_sound = True
            settings.close()

    def test_without_headphones_the_switch_asks_for_them(self):
        self.outputs = [o for o in self.outputs if o.id != 'hp']
        self.controller.choose_output('headphones')
        self.settle_sound()
        self.assertEqual(self.asked_settings, ['Sound'])
        self.assertEqual(self.now, 'ed')

    def test_chosen_on_the_sound_page(self):
        window = SettingsWindow([], False, (True, True, False), (True, hanami.SOUND_HOTKEY))
        window.output_chosen.connect(self.controller._output_chosen)
        window.show_outputs(self.outputs, self.controller.outputs_chosen())
        speakers = window.output_choices['speakers']
        self.assertEqual(speakers.currentText(), 'Speakers (EDIFIER M230)')
        speakers.setCurrentIndex(speakers.findText('Speakers (NVIDIA Broadcast)'))
        self.assertEqual(self.controller.settings.output('speakers'), ('nv', 'Speakers (NVIDIA Broadcast)'))
        self.outputs = [o for o in self.outputs if o.id != 'hp']        # the headphones unplugged
        window.show_outputs(self.outputs, self.controller.outputs_chosen())
        self.assertEqual(window.output_choices['headphones'].currentText(), 'Headphones (Protocol Max) (not connected)',
                         'still chosen, for when they are back')
        window.output_choices['headphones'].setCurrentIndex(0)
        self.assertIsNone(self.controller.settings.output('headphones'), 'None')
        window.close()

    def test_a_hotkey_that_cant_be_had_says_so(self):
        from hanami.hotkeys import HotkeyError, normalize, parse
        self.assertEqual(normalize('alt+ctrl+s'), 'Ctrl+Alt+S')
        with self.assertRaises(HotkeyError):
            parse('S')
        self.controller.settings_window = SettingsWindow([], False, (True, True, False), (True, hanami.SOUND_HOTKEY))
        self.controller._sound_changed(True, 'S')
        self.assertTrue(self.controller.settings_window.sound_problem.text())
        self.assertEqual(self.controller.settings.sound_hotkey, hanami.SOUND_HOTKEY, 'the old one is kept')
        self.controller.settings_window.close()


class ScreenTextTests(_Controlled):
    """The hotkey that freezes the screen for copying text from it (ui/screentext.py)."""

    def setUp(self):
        super().setUp()
        self.controller.settings.set_text_hotkey(True, hanami.TEXT_HOTKEY)     # as another test may have left it

    def tearDown(self):
        self.controller.settings.set_text_hotkey(True, hanami.TEXT_HOTKEY)
        super().tearDown()

    def test_its_hotkey_and_tray_item(self):
        s = self.controller.settings
        self.assertEqual((s.text_hotkey_on, s.text_hotkey), (True, hanami.TEXT_HOTKEY))
        self.controller.text_problem = ''
        self.controller._update_tray()
        items = [action.text() for action in self.controller._menu.actions()]
        self.assertIn(f'Copy text from the screen	{hanami.TEXT_HOTKEY}', items)

    def test_a_hotkey_that_cant_be_had_says_so(self):
        self.controller.settings_window = SettingsWindow([], False, (True, True, False), (True, hanami.SOUND_HOTKEY),
                                                         text=(True, hanami.TEXT_HOTKEY))
        self.controller._text_changed(True, 'T')
        self.assertTrue(self.controller.settings_window.text_problem.text())
        self.assertEqual(self.controller.settings.text_hotkey, hanami.TEXT_HOTKEY, 'the old one is kept')
        self.controller._text_changed(True, 'alt+ctrl+y')
        self.assertEqual(self.controller.settings.text_hotkey, 'Ctrl+Alt+Y')
        self.controller._text_changed(False, 'Ctrl+Alt+Y')
        self.assertFalse(self.controller.settings.text_hotkey_on)
        items = [action.text() for action in self.controller._menu.actions()]
        self.assertIn('Copy text from the screen', items, 'still in the tray, without a hotkey named')
        self.controller.settings_window.close()

    def test_the_hotkey_opens_and_closes_it(self):
        from unittest import mock
        opened = []
        with mock.patch.object(hanami.suiteocr, 'available', lambda: True),                 mock.patch.object(self.controller.screen_text, 'open', lambda: opened.append(True)):
            self.controller._hotkey('text')
            self.assertEqual(opened, [True])
            self.controller.screen_text.shades = [object()]          # as if it were open
            with mock.patch.object(self.controller.screen_text, 'close',
                                   lambda: setattr(self.controller.screen_text, 'shades', [])):
                self.controller._hotkey('text')
            self.assertFalse(self.controller.screen_text.is_open)

    def test_without_a_reader_it_says_so(self):
        from unittest import mock
        with mock.patch.object(hanami.suiteocr, 'available', lambda: False):
            self.controller.copy_screen_text()
        self.assertEqual(self.told[-1][0], 'Text recognition is not available')
        self.assertFalse(self.controller.screen_text.is_open)


class InstallProgressTests(_Controlled):
    """An install's progress, as its window shows it. The download and the unpacking are stand-ins
    that report as often as real ones do - every 64 KB chunk, every file - and nothing is fetched or
    put anywhere."""

    def test_shown_sparingly_and_only_on_its_own_card(self):
        # 0.1.31 redrew every card for each tenth of a percent: the window's thread did little else
        # while an app downloaded (1,950 redraws for one install, 4.7 s of 7.4).
        from unittest import mock
        from hanami import releases
        from hanami.ui.launcher import LauncherWindow
        staged = WORK / 'progress' / 'Grabbit.new'
        staged.mkdir(parents=True, exist_ok=True)

        def prepare(app, release, progress, cancel):
            for done in range(1, 2001):
                progress('download', done * 65536, 2000 * 65536)
            for done in range(1, 1001):
                progress('unpack', done, 1000)
            progress('check', 0, 0)
            return staged
        asset = releases.Asset('Grabbit-9.0.0-win64.zip', 2000 * 65536, '0' * 64, 'https://example.invalid/g.zip')
        self.controller.latest['Grabbit'] = releases.Release('Grabbit', '9.0.0', '', '', asset)
        self.controller.window = LauncherWindow()
        shown = {name: 0 for name in self.controller.window.cards}
        for name, card in self.controller.window.cards.items():
            card.show_state = (lambda real, n: lambda state: (shown.__setitem__(n, shown[n] + 1), real(state)))(
                card.show_state, name)
        signals = []
        self.controller._bridge.progress.connect(lambda *a: signals.append(a[1]))
        with mock.patch.object(hanami.installer, 'prepare', prepare), \
                mock.patch.object(hanami.installer, 'finish', lambda app, staged, previous: ['Grabbit.exe']), \
                mock.patch.object(self.suitetheme, 'game_in_front', lambda: False):
            self.suitetheme._check_game()
            self.controller.install_app('Grabbit')
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and 'Grabbit' in self.controller.jobs:
                qt.processEvents()
                time.sleep(0.01)
        self.assertNotIn('Grabbit', self.controller.jobs, 'installed')
        self.assertLessEqual(len(signals), 8, f'a few steps, not one each chunk: {len(signals)} signals')
        self.assertEqual(sorted(set(signals)), ['check', 'download', 'unpack'], 'each step shown')
        others = {name: count for name, count in shown.items() if name != 'Grabbit'}
        # (three as the install goes, and once more as each app's version is read, off the windows' thread)
        self.assertLessEqual(max(others.values()), 4, f'the other cards left alone: {others}')
        self.controller.window.close()
        self.controller.settings.set_installed('Grabbit', None)


class BuiltHereUpdateTests(_Controlled):
    """A copy built on this PC is updated in its own folder, through the same steps as an install,
    and isn't then taken for one Hanami installed. Nothing is fetched or put anywhere."""

    def test_updated_where_it_is(self):
        import dataclasses
        from unittest import mock
        from hanami import releases
        built = WORK / 'built' / 'Keytap' / 'Keytap.exe'
        staged = WORK / 'built-here' / 'Keytap.new'
        staged.mkdir(parents=True, exist_ok=True)
        placed = []
        asset = releases.Asset('Keytap-9.0.0-win64.zip', 1, '0' * 64, 'https://example.invalid/k.zip')
        self.controller.latest['Keytap'] = releases.Release('Keytap', '9.0.0', '', '', asset)
        entry = hanami.catalog.BY_NAME['Keytap']
        with mock.patch.object(hanami.Settings, 'exe', lambda s, name: built if name == 'Keytap' else None), \
                mock.patch.dict(hanami.catalog.BY_NAME, {'Keytap': dataclasses.replace(entry, dev_build=built)}), \
                mock.patch.object(self.controller, '_holding', lambda name: False), \
                mock.patch.object(self.controller, 'version_of', lambda name, exe: '1.0.0'), \
                mock.patch.object(hanami.installer, 'prepare', lambda app, release, progress, cancel: staged), \
                mock.patch.object(hanami.installer, 'finish',
                                  lambda app, staged, previous, home=None: placed.append(home) or ['Keytap.exe']), \
                mock.patch.object(self.suitetheme, 'game_in_front', lambda: False):
            self.assertTrue(self.controller.update_available('Keytap'))
            self.controller.install_app('Keytap')
            self.assertEqual(self.controller.jobs['Keytap'].kind, 'update')
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and 'Keytap' in self.controller.jobs:
                qt.processEvents()
                time.sleep(0.01)
        self.assertEqual(placed, [built.parent], 'put in the folder it runs from')
        self.assertIsNone(self.controller.settings.installed('Keytap'), 'not recorded as installed by Hanami')


class OnlyOnceInstalledTests(_Controlled):
    """Keyglow is never offered for installing - it needs a Drop ALT (the user, 2026-11-04): Hanami
    shows its card, and its ticks in Settings, only while it is on this PC."""

    def test_shown_only_while_on_this_pc(self):
        from unittest import mock
        from hanami.ui.launcher import LauncherWindow
        from hanami.ui.settings import SettingsWindow
        self.assertTrue(hanami.catalog.BY_NAME['Keyglow'].only_once_installed)
        here = {'Grabbit': Path(sys.executable)}
        with mock.patch.object(hanami.Settings, 'exe', lambda s, name: here.get(name)):
            self.assertFalse(self.controller.listed('Keyglow'), 'not offered')
            self.assertTrue(self.controller.listed('Keytap'), 'the others are, installed or not')
            self.controller.window = LauncherWindow()
            self.controller._update_window()
            cards = self.controller.window.cards
            self.assertTrue(cards['Keyglow'].isHidden())
            self.assertFalse(cards['Homework Hub'].isHidden())
            grid = self.controller.window.grid
            self.assertEqual(grid.getItemPosition(grid.indexOf(cards['Homework Hub']))[:2], (1, 1))
            window = SettingsWindow([], False, (True, True, False),
                                    apps=[a.name for a in hanami.catalog.SUITE if self.controller.listed(a.name)])
            self.assertNotIn('Keyglow', window.start_with)
            self.assertNotIn('Keyglow', window.panel_app_checks)
            self.assertIn('Keytap', window.start_with)
            window.close()

            here['Keyglow'] = Path(sys.executable)          # installed, or built here
            self.assertTrue(self.controller.listed('Keyglow'))
            self.controller._update_window()
            self.assertFalse(cards['Keyglow'].isHidden())
            self.assertEqual(grid.getItemPosition(grid.indexOf(cards['Keyglow']))[:2], (2, 0))
        self.controller.window.close()


class CheckOneAppTests(_Controlled):
    """Check for updates in an app's card menu asks for that app alone, and its card says what came
    of it. Nothing is fetched: releases.latest stands in."""

    def check(self, name, found, exe):
        from unittest import mock
        from hanami import releases
        from hanami.ui.launcher import LauncherWindow
        asked = []

        def latest(app, timeout=15):
            asked.append(app.name)
            if isinstance(found, str):
                raise releases.ReleaseError(found)
            return found

        self.controller.window = LauncherWindow()
        self.controller.window.check_app.connect(self.controller.check_app)     # as show_window connects it
        card = self.controller.window.cards[name]
        actions = [a.text() for a in card.menu.actions()]
        try:
            with mock.patch.object(releases, 'latest', latest),                     mock.patch.object(hanami.Settings, 'exe', lambda s, n: exe if n == name else None),                     mock.patch.object(hanami.Settings, 'installed',
                                      lambda s, n: {'version': '1.0.0'} if n == name and exe else None):
                self.controller._update_window()
                actions = [a.text() for a in card.menu.actions()]
                card.check_clicked.emit(name)
                self.assertIn('Checking for updates', card.state.text())
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and name in self.controller._checking_apps:
                    qt.processEvents()
                    time.sleep(0.01)
                qt.processEvents()
                return asked, actions, card.state.text(), card.update_button.isVisibleTo(card)
        finally:
            self.controller.window.close()

    def release(self, name, version):
        from hanami import releases
        asset = releases.Asset(f'{name}-{version}-win64.zip', 1, '0' * 64, 'https://example.invalid/a.zip')
        return releases.Release(name, version, '', '', asset)

    def test_menu_has_it_and_only_that_app_is_asked(self):
        asked, actions, line, _ = self.check('Dockline', self.release('Dockline', '1.0.0'), Path(sys.executable))
        self.assertEqual(actions[0], 'Check for updates')
        self.assertEqual(asked, ['Dockline'])
        self.assertIn('Up to date', line)

    def test_newer_shows_update(self):
        _, _, line, update = self.check('Keytap', self.release('Keytap', '9.0.0'), Path(sys.executable))
        self.assertIn('Version 9.0.0 is available', line)
        self.assertTrue(update)

    def test_failure_is_said(self):
        _, _, line, _ = self.check('Grabbit', 'No connection to GitHub.', Path(sys.executable))
        self.assertIn('No connection to GitHub.', line)

    def built_here(self, name, exe, found):
        """Check an app whose copy is its own build at exe (Hanami didn't install it)."""
        import dataclasses
        from unittest import mock
        from hanami import catalog, releases
        from hanami.ui.launcher import LauncherWindow
        entry = dataclasses.replace(catalog.BY_NAME[name], dev_build=exe)
        self.controller.window = LauncherWindow()
        self.controller.window.check_app.connect(self.controller.check_app)
        card = self.controller.window.cards[name]
        try:
            with mock.patch.dict(catalog.BY_NAME, {name: entry}), \
                    mock.patch.object(releases, 'latest', lambda app, timeout=15: found), \
                    mock.patch.object(hanami.Settings, 'exe', lambda s, n: exe if n == name else None), \
                    mock.patch.object(hanami.Settings, 'installed', lambda s, n: None):
                card.check_clicked.emit(name)
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and name in self.controller._checking_apps:
                    qt.processEvents()
                    time.sleep(0.01)
                qt.processEvents()
                return card.state.text(), card.update_button.isVisibleTo(card), self.controller.update_available(name)
        finally:
            self.controller.window.close()

    def test_grabbit_built_here_and_behind_is_offered_its_update(self):
        """Until 2026-11-21 an app with its own updater was never offered one here, and its check
        said "Up to date" whatever its version."""
        exe = Path(sys.executable)          # a real exe with a version stamped in it (Python's: 3.12)
        line, button, offered = self.built_here('Grabbit', exe, self.release('Grabbit', '99.0.0'))
        self.assertIn('Version 99.0.0 is available', line)
        self.assertTrue(button and offered)

    def unstamped(self, data: bytes):
        exe = WORK / 'unstamped' / 'HomeworkHub.exe'
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(data)
        return exe

    def test_homework_hub_with_no_version_stamped_is_told_by_its_hash(self):
        import hashlib
        from hanami import releases
        data = b'not really an exe, and no version in it'
        exe = self.unstamped(data)
        asset = releases.Asset('HomeworkHub.exe', len(data), hashlib.sha256(data).hexdigest(), 'https://example.invalid/h')
        line, button, offered = self.built_here('Homework Hub', exe, releases.Release('HomeworkHub', '1.12.17', '', '', asset))
        self.assertIn('Up to date', line, 'byte for byte the newest release')
        self.assertFalse(button or offered)

    def test_updates_by_itself_leave_a_self_updating_copy_to_its_own_updater(self):
        from unittest import mock
        installed = []
        names = [app.name for app in hanami.catalog.SUITE]
        with mock.patch.object(hanami.Settings, 'auto_update', new_callable=mock.PropertyMock, return_value=True), \
                mock.patch.object(hanami.Settings, 'installed', lambda s, n: None), \
                mock.patch.object(self.controller, 'update_available', lambda name: True), \
                mock.patch.object(self.controller, 'is_running', lambda name: False), \
                mock.patch.object(self.controller, '_holding', lambda name: False), \
                mock.patch.object(self.controller, 'hanami_update', lambda: None), \
                mock.patch.object(self.controller, 'install_app', installed.append), \
                mock.patch.object(hanami.theme, 'quiet_now', lambda: False):
            self.controller._auto_update()
        self.assertNotIn('Grabbit', installed)
        self.assertNotIn('Homework Hub', installed)
        self.assertEqual(installed, [n for n in names if n not in ('Grabbit', 'Homework Hub')])

    def test_homework_hub_not_the_newest_release_is_offered_it(self):
        from hanami import releases
        exe = self.unstamped(b'an older build, no version in it')
        asset = releases.Asset('HomeworkHub.exe', 1, '0' * 64, 'https://example.invalid/h')
        line, button, offered = self.built_here('Homework Hub', exe, releases.Release('HomeworkHub', '1.12.17', '', '', asset))
        self.assertIn('Version 1.12.17 is available', line)
        self.assertTrue(button and offered)


class RestartTests(_Controlled):
    """An app quit for its update starts again in the tray (the user's wish, 2026-11-02); a new
    install opens."""

    def test_an_update_starts_it_in_the_tray_and_an_install_opens_it(self):
        from hanami import releases
        asset = releases.Asset('Grabbit-9.0.0-win64.zip', 1, '0' * 64, 'https://example.invalid/g.zip')
        self.controller.latest['Grabbit'] = releases.Release('Grabbit', '9.0.0', '', '', asset)
        started = []
        self.controller.open_app = lambda name, startup=False: started.append((name, startup))
        self.controller.settings.set_installed = lambda *args, **kwargs: None    # nothing really installed
        dev, hanami.DEV = hanami.DEV, False
        try:
            for kind in ('update', 'install'):
                job = hanami._Job('Grabbit', kind)
                job.restart = True
                self.controller.jobs['Grabbit'] = job
                self.controller._job_finished('Grabbit', WORK / 'Grabbit')
        finally:
            hanami.DEV = dev
        self.assertEqual(started, [('Grabbit', True), ('Grabbit', False)])
        self.assertEqual(hanami.catalog.BY_NAME['Grabbit'].startup_args, ('--startup',), 'Grabbit stays in the tray')

    def test_the_version_that_went_in_is_recorded(self):
        # 0.5.70 came out while Dockline 0.5.67 downloaded: 0.5.67 went in, recorded as 0.5.70, and
        # 0.5.70 was never offered (2026-12-03).
        from hanami import releases
        asset = releases.Asset('Grabbit-9.0.0-win64.zip', 1, '0' * 64, 'https://example.invalid/g.zip')
        recorded, told = [], []
        self.controller.settings.set_installed = lambda name, version, *rest: recorded.append(version)
        self.controller.settings.set_told = lambda name, version: told.append(version)
        self.controller.open_app = lambda *args, **kwargs: None
        job = hanami._Job('Grabbit', 'update')
        job.release = releases.Release('Grabbit', '9.0.0', '', '', asset)
        self.controller.latest['Grabbit'] = releases.Release('Grabbit', '9.0.1', '', '', asset)
        self.controller.jobs['Grabbit'] = job
        self.controller._job_finished('Grabbit', WORK / 'Grabbit')
        self.assertEqual(recorded, ['9.0.0'])
        self.assertEqual(told, ['9.0.0'])
        self.assertEqual(self.controller.latest['Grabbit'].version, '9.0.1', 'still offered next')


class SelfUpdateTests(_Controlled):
    """Hanami updating itself. Nothing is downloaded, started or quit: the new version is a folder
    of the test's own, and starting it and quitting are written down."""

    def setUp(self):
        super().setUp()
        from unittest import mock
        from hanami import releases
        self.home = WORK / 'self' / 'Hanami'
        self.staged = WORK / 'self' / 'Hanami.new'
        self.staged.mkdir(parents=True, exist_ok=True)
        self.state = {'quiet': False}
        self.started, self.quit, self.prepared = [], [], []
        self._patches = [
            mock.patch.object(hanami, 'DEV', False),
            mock.patch.object(hanami.installer, 'own_folder', lambda: self.home),
            mock.patch.object(hanami.installer, 'prepare_self',
                              lambda release, home: self.prepared.append(release.version) or self.staged),
            mock.patch.object(hanami.subprocess, 'Popen', lambda args, **kw: self.started.append(args)),
            mock.patch.object(hanami.theme, 'quiet_now', lambda: self.state['quiet']),
            mock.patch.object(hanami.win32, 'fullscreen_in_front', lambda: False)]
        for patch in self._patches:
            patch.start()
        self.controller.quit = lambda: self.quit.append(1)
        asset = releases.Asset('Hanami-9.9.9-win64.zip', 1, '0' * 64, 'https://example.invalid/x.zip')
        self.controller.latest['Hanami'] = releases.Release('Hanami', '9.9.9', '', '', asset)

    def tearDown(self):
        for patch in self._patches:
            patch.stop()
        self.controller.settings._store.remove('updates/hanami')
        super().tearDown()

    def settle(self, until, seconds=5.0):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline and not until():
            qt.processEvents()
            time.sleep(0.02)

    def test_put_in_by_itself_while_not_in_use(self):
        self.controller._auto_update()
        self.settle(lambda: self.started)
        self.assertEqual(self.prepared, ['9.9.9'])
        args = self.started[0]
        self.assertEqual(args[:3], [str(self.staged / 'Hanami.exe'), '--finish-update', str(self.home)])
        self.assertEqual(args[3], str(os.getpid()), 'the new version waits for this one')
        self.assertEqual(self.quit, [1], 'and this one quits for it')

    def test_it_waits_while_in_use_and_never_during_a_game(self):
        self.state['quiet'] = True
        self.controller._auto_update()
        self.settle(lambda: self.prepared, 0.5)
        self.assertEqual(self.prepared, [], 'a game in front: not even downloaded')
        self.state['quiet'] = False
        self.controller.panel.show()
        self.controller._auto_update()
        self.settle(lambda: self.prepared and not self.controller._self_update is None and
                    self.controller._staged_self is not None)
        self.assertEqual(self.started, [], 'the panel out: it waits')
        self.assertTrue(self.controller._hand_over_timer.isActive())
        self.controller._auto_update()
        self.assertEqual(self.prepared, ['9.9.9'], 'and isn\'t fetched twice')
        self.controller.panel.hide()
        self.controller._try_hand_over()
        self.assertEqual(len(self.started), 1, 'once it is closed, it goes in')
        self.assertFalse(self.controller._hand_over_timer.isActive())

    def test_turned_off_or_failed_it_waits_to_be_asked(self):
        self.controller._hanami_updates_changed(False)
        self.assertFalse(self.controller.settings.update_hanami, 'kept')
        self.controller._auto_update()
        self.settle(lambda: self.prepared, 0.5)
        self.assertEqual(self.prepared, [])
        self.controller._self_update_failed = '9.9.9'
        self.controller._hanami_updates_changed(True)
        self.controller._auto_update()
        self.settle(lambda: self.prepared, 0.5)
        self.assertEqual(self.prepared, [], 'a version that failed isn\'t tried again by itself')
        self.controller.update_hanami()                         # the window's "update" link
        self.settle(lambda: self.started)
        self.assertEqual(len(self.started), 1, 'asked: at once')

    def test_asked_it_goes_ahead_of_one_waiting(self):
        self.controller.show_settings('Updates')
        window = self.controller.settings_window
        try:
            self.assertTrue(window.update_now.isVisibleTo(window), 'a newer Hanami: the button to put it in')
            self.assertEqual(window.update_now.text(), 'Update to 9.9.9 now')
            window.isActiveWindow = lambda: True               # in front: being used
            self.controller._auto_update()
            self.settle(lambda: self.controller._staged_self is not None)
            self.assertEqual(self.started, [], 'by itself, it waits while Settings is in use')
            self.assertTrue(self.controller._hand_over_timer.isActive())
            window.update_now.click()
            self.assertEqual(len(self.started), 1, 'asked: it goes in at once, Settings open or not')
            self.assertEqual(self.quit, [1])
            self.assertEqual(self.prepared, ['9.9.9'], 'what was fetched already, not fetched again')
        finally:
            window.close()

    def test_open_but_not_in_use_it_goes_ahead_and_they_come_back(self):
        """A window open behind another doesn't hold the update up (until 0.1.63 it did, for as long
        as it stayed open); it comes back after the restart, behind what is in front."""
        self.controller._make_window().show()             # (show_window is a stand-in here)
        self.controller.show_settings('Sound')
        self.controller.window.isActiveWindow = lambda: False
        self.controller.settings_window.isActiveWindow = lambda: False
        self.controller._auto_update()
        self.settle(lambda: self.started)
        self.assertEqual(len(self.started), 1, 'not waiting for the windows to close')
        self.assertEqual(self.started[0][-2:], ['--reopen', 'window,settings:Sound'])
        self.controller.window.close()
        self.controller.settings_window.close()
        self.controller._reopen('window,settings:Sound')
        try:
            self.assertTrue(self.controller.window.isVisible())
            self.assertTrue(self.controller.settings_window.isVisible())
            self.assertEqual(self.controller.settings_window.pages.currentIndex(),
                             [title for _, title in SettingsWindow.PAGES].index('Sound'), 'on the page it was on')
        finally:
            self.controller.window.close()
            self.controller.settings_window.close()

    def test_asked_while_it_is_still_being_fetched(self):
        self.controller.panel.show()
        self.controller._auto_update()
        self.controller.update_hanami()                         # asked before it is ready
        self.settle(lambda: self.started)
        self.assertEqual(len(self.started), 1, 'it goes in as soon as it is ready, the panel out or not')
        self.controller.panel.hide()

    def test_not_run_from_source(self):
        from unittest import mock
        with mock.patch.object(hanami.installer, 'own_folder', lambda: None):
            self.assertIsNone(self.controller.hanami_update())
        self.controller.latest['Hanami'] = hanami.releases.Release('Hanami', hanami.__version__, '', '', None)
        self.assertIsNone(self.controller.hanami_update(), 'nothing newer')

    def test_the_settings_switch(self):
        window = SettingsWindow([], False, (True, True, False, True), (True, hanami.SOUND_HOTKEY), 'right')
        window.hanami_updates_changed.connect(self.controller._hanami_updates_changed)
        try:
            self.assertTrue(window.hanami_auto.isChecked())
            window.hanami_auto.setChecked(False)
            self.assertFalse(self.controller.settings.update_hanami)
        finally:
            window.close()

    def test_the_cards_fill_the_window(self):
        """However much of each card shows, the rows share the height: no band of empty glass under
        the cards (the user's window, cards on one line, was half empty)."""
        from hanami.ui.launcher import LINE, LauncherWindow
        launcher = LauncherWindow()
        try:
            launcher.show()
            for size in ((760, 440), (900, 1000)):
                launcher.resize(*size)
                launcher._fit()
                qt.processEvents()
                area = launcher.cards_area.viewport()
                shown = [c for c in launcher.cards.values() if c.isVisible()]
                bottom = max(c.mapTo(area, c.rect().bottomLeft()).y() for c in shown)
                self.assertGreaterEqual(bottom, area.height() - 4, f'{size}: cards reach the foot')
            launcher.resize(760, 440)
            launcher._fit()
            qt.processEvents()
            if launcher._tier >= LINE:
                card = shown[0]
                gap_above = card.name.mapTo(card, card.name.rect().topLeft()).y()
                gap_below = card.height() - card.name.mapTo(card, card.name.rect().bottomLeft()).y()
                self.assertLess(abs(gap_above - gap_below), 12, 'one line, in the middle of a taller card')
        finally:
            launcher.close()

    def test_windows_resize_freely(self):
        """No least height for each width at a window's top: Qt trims resizing drags to one (the
        user's corner drags moved one side only). And a card's update() is still its own."""
        from hanami.ui.launcher import LauncherWindow
        launcher = LauncherWindow()
        window = SettingsWindow([], False, (True, True, False, True), (True, hanami.SOUND_HOTKEY), 'right')
        try:
            for name, shown in (('launcher', launcher), ('settings', window)):
                for page in ([title for _, title in SettingsWindow.PAGES] if shown is window else ['']):
                    if page:
                        window.open_page(page)
                    self.assertFalse(shown.layout().hasHeightForWidth(), f'{name} {page}')
            card = next(iter(launcher.cards.values()))
            card.update()                           # (it raised while a button sat in its place)
        finally:
            launcher.close()
            window.close()

    def test_one_choice_for_the_apps_updates(self):
        for kept, shown in (((True, True, False), 'tell'), ((True, True, True), 'install'),
                            ((False, True, True), 'off')):
            window = SettingsWindow([], False, kept + (True,), (True, hanami.SOUND_HOTKEY), 'right')
            try:
                self.assertTrue(window.update_buttons[shown].isChecked(), shown)
                self.assertEqual(window.hanami_auto.isEnabled(), shown != 'off', 'Hanami looks the same way')
            finally:
                window.close()
        window = SettingsWindow([], False, (True, True, False, True), (True, hanami.SOUND_HOTKEY), 'right')
        sent = []
        window.updates_changed.connect(lambda *flags: sent.append(flags))
        try:
            for name, flags in (('install', (True, True, True)), ('off', (False, False, False)),
                                ('tell', (True, True, False))):
                window.update_buttons[name].click()
                self.assertEqual(sent[-1], flags, name)
        finally:
            window.close()


class PanelTests(_Controlled):
    """The edge panel. Where the pointer is, and what is in front, are stand-ins."""

    def setUp(self):
        super().setUp()
        from unittest import mock
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QGuiApplication
        from hanami.ui import panel
        self.panel_module, self.QPoint = panel, QPoint
        self.screen = QGuiApplication.primaryScreen().geometry()
        self.point = QPoint(self.screen.center())
        self.full_screen = False
        self._patches = [mock.patch.object(panel, 'pointer', lambda: self.point),
                         mock.patch.object(hanami.win32, 'fullscreen_in_front', lambda: self.full_screen),
                         mock.patch.object(hanami.win32, 'buttons_down', lambda: False),
                         mock.patch.object(self.suitetheme, 'motion_on', lambda: False),
                         mock.patch.object(panel.theme, 'motion_on', lambda: False),      # as the panel calls it
                         mock.patch.object(self.suitetheme, 'game_in_front', lambda: False),
                         # Keytap and Dropshift on this PC, and no other app
                         mock.patch.object(hanami.Settings, 'exe', lambda s, name: Path(sys.executable)
                                           if name in ('Keytap', 'Dropshift') else None)]
        for patch in self._patches:
            patch.start()
        self.suitetheme._check_game()
        self.panel = self.controller.panel
        self.opened = []
        self.controller.open_app = lambda name, startup=False: self.opened.append(name)
        self.controller.choose_output = lambda which, say=False: self.opened.append(which)
        self.panel.open_app.disconnect()
        self.panel.open_app.connect(lambda name: self.controller.open_app(name))
        self.panel.output_clicked.disconnect()
        self.panel.output_clicked.connect(lambda which: self.controller.choose_output(which))
        self.controller.settings.panel_place = self.panel.place = 0.5      # the middle, whatever a test before left
        self.panel.set_edge('right')

    def tearDown(self):
        self.panel.set_edge('')
        self.controller.settings._store.remove('panel/place')
        for patch in self._patches:
            patch.stop()
        super().tearDown()

    def rest_at(self, x, y, seconds):
        """The pointer at (x, y) for a while, the panel looking as it does."""
        self.point = self.QPoint(x, y)
        loop_until = time.monotonic() + seconds
        while time.monotonic() < loop_until:
            self.panel._look()
            qt.processEvents()
            time.sleep(0.02)

    def test_resting_at_the_middle_of_the_edge_brings_it_out(self):
        s = self.screen
        self.rest_at(s.right(), s.center().y(), 0.1)
        self.assertFalse(self.panel.isVisible(), 'not at once: passing by is not resting')
        self.rest_at(s.right(), s.center().y(), 0.4)
        self.assertTrue(self.panel.isVisible())
        g = self.panel.frameGeometry()
        self.assertEqual(g.right(), s.right() - self.panel_module.MARGIN, 'against the edge it came from')
        self.assertIn('Keytap', self.panel.buttons, 'with the apps on this PC')
        self.assertNotIn('Grabbit', self.panel.buttons)
        self.rest_at(s.center().x(), s.center().y(), 0.7)
        self.assertFalse(self.panel.isVisible(), 'and goes once the pointer has left it')

    def test_nothing_watched_over_a_game(self):
        from unittest import mock
        looked = []
        with mock.patch.object(self.panel_module, 'pointer', lambda: looked.append(1) or self.point):
            self.panel._tab_looked = 0.0
            self.full_screen = True
            self.panel._look()
            self.assertEqual(self.panel._watch.interval(), self.panel_module.QUIET_EVERY, 'only now and then')
            self.assertFalse(self.panel.tab.isVisible())
            looked.clear()
            for _ in range(5):
                self.panel._look()
            self.assertEqual(looked, [], 'the pointer is left alone')
            self.full_screen = False
            self.panel._look()
            self.assertEqual(self.panel._watch.interval(), self.panel_module.WATCH_MS, 'watched again once it goes')
            self.assertTrue(self.panel.tab.isVisible())

    def test_near_the_edge_will_do(self):
        s = self.screen
        near, half = self.panel_module.NEAR, self.panel.tab.height() // 2
        self.rest_at(s.right() - near - 6, s.center().y(), 0.5)
        self.assertFalse(self.panel.isVisible(), 'not out in the screen')
        self.rest_at(s.right(), s.center().y() + half + 12, 0.5)
        self.assertFalse(self.panel.isVisible(), 'not past the tab’s end, even right at the edge')
        self.rest_at(s.right() - near + 6, s.center().y() + half - 4, 0.5)
        self.assertTrue(self.panel.isVisible(), 'a little in from the edge, level with the tab')

    def test_the_sensitivity_sets_how_readily_the_edge_brings_it_out(self):
        m, s = self.panel_module, self.screen
        self.assertEqual(m.reach(m.SENSITIVITY), (m.NEAR, 0, m.DWELL), 'as it always was, as it comes')
        self.assertEqual(self.controller.settings.panel_sensitivity, m.SENSITIVITY)
        window = SettingsWindow([], False, (True, True, False), panel_sensitivity=30)
        window.sensitivity_changed.connect(self.controller._sensitivity_changed)
        try:
            self.assertEqual(window.sensitivity_slider.value(), 30)
            window.sensitivity_slider.setValue(100)
            self.assertEqual(self.controller.settings.panel_sensitivity, 100, 'kept')
            self.assertEqual(window.sensitivity_shown.text(), '100%')
            near, spill, dwell = m.reach(100)
            self.assertEqual((self.panel.near, self.panel.spill, self.panel.dwell), (near, spill, dwell))
            self.assertTrue(self.panel.preview.isVisible(), 'a box shows where it opens from')
            zone = self.panel.zone()
            self.assertEqual(self.panel.preview.geometry(), zone)
            self.assertEqual((zone.right(), zone.width()), (s.right(), near), 'against the edge, near deep')
            self.assertGreater(zone.height(), self.panel.tab.height(), 'past the tab’s ends')
            self.rest_at(s.right() - near + 10, s.center().y(), 0.3)
            self.assertTrue(self.panel.isVisible(), 'further in than it used to, and at once')
            self.rest_at(s.center().x(), s.center().y(), 0.7)
            self.assertFalse(self.panel.isVisible())
            window.sensitivity_slider.setValue(0)
            near, spill, dwell = m.reach(0)
            self.assertEqual((spill, self.panel.zone().height()), (0, self.panel.tab.height() + 1))
            self.rest_at(s.right() - near - 6, s.center().y(), 0.6)
            self.assertFalse(self.panel.isVisible(), 'least sensitive: not even a little in')
            self.rest_at(s.right(), s.center().y(), dwell / 2)
            self.assertFalse(self.panel.isVisible(), 'nor at once')
            self.rest_at(s.right(), s.center().y(), dwell + 0.3)
            self.assertTrue(self.panel.isVisible(), 'right against it, resting')
            self.rest_at(s.center().x(), s.center().y(), 0.7)
            window.panel_on.setChecked(False)
            self.assertFalse(window.sensitivity_slider.isEnabled(), 'nothing to choose with the panel off')
        finally:
            window.close()
            self.controller._sensitivity_changed(m.SENSITIVITY)
            self.panel.preview.hide()
            self.controller.settings._store.remove('panel/sensitivity')
        self.controller.settings._store.setValue('panel/sensitivity', 9999)
        self.assertEqual(self.controller.settings.panel_sensitivity, 100, 'within limits')
        self.controller.settings._store.remove('panel/sensitivity')

    def test_not_at_the_ends_of_the_edge_nor_over_anything_full_screen(self):
        s = self.screen
        self.rest_at(s.right(), s.top() + 5, 0.5)
        self.assertFalse(self.panel.isVisible(), 'the top corner is for windows’ own buttons')
        self.full_screen = True
        self.rest_at(s.right(), s.center().y(), 0.5)
        self.assertFalse(self.panel.isVisible())
        self.full_screen = False
        self.panel.set_edge('left')
        self.rest_at(s.right(), s.center().y(), 0.5)
        self.assertFalse(self.panel.isVisible(), 'only the edge chosen')
        left = self.panel_module.home_screen('left')       # the main screen's, unless a monitor is beyond it
        self.rest_at(left.left(), left.top() + left.height() // 2, 0.5)
        self.assertTrue(self.panel.isVisible())
        self.assertEqual(self.panel.frameGeometry().left(), left.left() + self.panel_module.MARGIN)

    def test_only_an_edge_with_no_monitor_beyond_counts(self):
        from PySide6.QtCore import QRect
        outer = self.panel_module.outer
        main = QRect(0, 0, 1920, 1080)                  # the user's monitors, in Windows' pixels
        second = QRect(-1920, 719, 1920, 1200)          # at 125%, left of the main one and lower
        self.assertTrue(outer(main, [second], 'right'))
        self.assertFalse(outer(main, [second], 'left'), 'the second monitor is beyond it')
        self.assertFalse(outer(second, [main], 'right'), 'the main one is beyond it, though only along its top')
        self.assertTrue(outer(second, [main], 'left'))
        from PySide6.QtGui import QGuiApplication
        for screen in QGuiApplication.screens():        # this PC's: the edges monitors share never count
            g = screen.geometry()
            for edge, x in (('right', g.right()), ('left', g.left())):
                if screen.geometry() != self.panel_module.home_screen(edge):
                    self.assertIsNone(self.panel_module.at_edge(self.QPoint(x, g.center().y()), edge),
                                      f'{screen.name()} {edge}')

    def test_choosing_in_it(self):
        s = self.screen
        self.rest_at(s.right(), s.center().y(), 0.4)
        self.panel.buttons['Dropshift'].clicked.emit('Dropshift')
        self.assertEqual(self.opened, ['Dropshift'])
        self.assertFalse(self.panel.isVisible(), 'it goes once something is chosen')
        self.rest_at(s.center().x(), s.center().y(), 0.1)
        self.rest_at(s.right(), s.center().y(), 0.4)
        self.panel.sound.chosen.emit('headphones')
        self.assertEqual(self.opened[-1], 'headphones')

    def test_the_tab_shows_where_it_is(self):
        s, tab = self.screen, self.panel.tab
        self.panel._show_tab()
        self.assertTrue(tab.isVisible())
        g = tab.frameGeometry()
        self.assertEqual(g.right(), s.right(), 'at the edge')
        self.assertAlmostEqual(g.center().y(), s.center().y(), delta=2, msg='in the middle, until moved')
        tab.clicked.emit()
        self.assertTrue(self.panel.isVisible(), 'clicked, the panel comes out')
        self.assertFalse(tab.isVisible(), 'and the tab keeps out of its way')
        self.panel.slide_away()
        self.assertTrue(tab.isVisible(), 'back once the panel goes')
        self.full_screen = True
        self.panel._show_tab()
        self.assertFalse(tab.isVisible(), 'not over anything full screen')
        tab.clicked.emit()
        self.assertFalse(self.panel.isVisible())
        self.full_screen = False

    def test_dragging_the_tab_moves_the_panel(self):
        s, tab = self.screen, self.panel.tab
        self.panel._show_tab()
        tab.dragged.emit(s.top() + s.height() // 5)
        tab.dropped.emit()
        self.assertAlmostEqual(self.controller.settings.panel_place, 0.2, delta=0.02, msg='kept')
        self.assertAlmostEqual(tab.frameGeometry().center().y(), s.top() + s.height() // 5, delta=2)
        self.rest_at(s.right(), s.bottom() - 20, 0.5)
        self.assertFalse(self.panel.isVisible(), 'resting at the far end of the edge does nothing')
        self.rest_at(s.right(), s.top() + s.height() // 5, 0.5)
        self.assertTrue(self.panel.isVisible(), 'beside the tab does')
        self.assertLess(self.panel.frameGeometry().center().y(), s.center().y(), 'and it comes out up there')

    def test_dragging_the_panels_handle_moves_it(self):
        s = self.screen
        self.rest_at(s.right(), s.center().y(), 0.4)
        self.panel.handle.dragged.emit(s.bottom())                    # as far down as it goes
        self.rest_at(s.center().x(), s.center().y(), 0.7)
        self.assertTrue(self.panel.isVisible(), 'held out while it is dragged, wherever the pointer is')
        self.assertEqual(self.panel.frameGeometry().bottom(), s.bottom() - self.panel_module.MARGIN, 'all on screen')
        self.panel.handle.dropped.emit()
        self.assertGreater(self.controller.settings.panel_place, 0.5)
        self.rest_at(s.center().x(), s.center().y(), 0.7)
        self.assertFalse(self.panel.isVisible(), 'and goes, once let go and left')

    def test_the_tabs_look_is_chosen_in_settings(self):
        s, tab = self.screen, self.panel.tab
        self.assertEqual(self.controller.settings.panel_tab, self.panel_module.TAB_LOOK, 'as it comes')
        window = SettingsWindow([], False, (True, True, False), (True, hanami.SOUND_HOTKEY), 'right',
                                self.controller.settings.panel_tab)
        window.tab_changed.connect(self.controller._tab_changed)
        try:
            self.panel._show_tab()
            window.tab_sliders['length'].setValue(160)
            window.tab_sliders['thickness'].setValue(9)
            window.tab_sliders['opacity'].setValue(60)
            self.assertEqual(self.controller.settings.panel_tab, (160, 9, 60), 'kept')
            self.assertEqual(tab.height(), 160, 'shown at once')
            self.assertEqual((tab.thickness, tab.opacity), (9, 60))
            g = tab.frameGeometry()
            self.assertEqual(g.right(), s.right(), 'still against the edge')
            self.assertAlmostEqual(g.center().y(), s.center().y(), delta=2, msg='and where it was along it')
            window.panel_on.setChecked(False)
            self.assertFalse(window.tab_sliders['length'].isEnabled(), 'nothing to choose with the panel off')
        finally:
            window.close()
            self.controller._tab_changed(*self.panel_module.TAB_LOOK)
        self.controller.settings._store.setValue('panel/tab_length', 9999)
        self.assertEqual(self.controller.settings.panel_tab[0], self.panel_module.TAB_LIMITS[0][1], 'within limits')
        self.controller.settings.panel_tab = self.panel_module.TAB_LOOK

    def _open(self):
        s = self.screen
        self.rest_at(s.right(), s.center().y(), 0.4)
        self.assertTrue(self.panel.isVisible())

    def _wheel(self, notches: int) -> None:
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent
        event = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, -120 * notches),
                            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        self.panel.wheelEvent(event)

    def _wait_for(self, done, seconds: float = 3.0) -> None:
        until = time.monotonic() + seconds
        while not done() and time.monotonic() < until:
            qt.processEvents()
            time.sleep(0.01)

    def test_a_volume_changed_elsewhere_shows_at_once(self):
        # The keyboard's volume keys, Windows' flyout: told by Windows, not seen at the next look.
        self.volume_now = 40
        self._open()
        self._wait_for(lambda: self.panel.volume.value == 40)
        self.assertEqual(self.panel.volume.value, 40)
        self.volume_now = 65
        self.controller._bridge.sound_moved.emit()          # as Windows' thread does (audio.watch)
        self._wait_for(lambda: self.panel.volume.value == 65, 0.4)
        self.assertEqual(self.panel.volume.value, 65, 'shown well before the next look, 2 s on')

    def test_the_microphone_button(self):
        from unittest import mock
        state = {'muted': False}
        with mock.patch.object(hanami.audio, 'mic_muted', lambda: state['muted']), \
                mock.patch.object(hanami.audio, 'mute_mic', lambda muted: state.update(muted=muted)):
            self._open()
            qt.processEvents()
            self.assertIs(self.panel.mic.muted, False, 'shown as it is')
            self.panel.mic.clicked.emit()
            self.assertIs(self.panel.mic.muted, True, 'shown muted at once, before Windows is told')
            self.settle_sound()
            self.assertEqual((state['muted'], self.panel.mic.muted), (True, True), 'muted, and shown so')
            self.panel.mic.clicked.emit()
            self.settle_sound()
            self.assertEqual((state['muted'], self.panel.mic.muted), (False, False))
            state['muted'] = None
            self.controller._update_mic()
            self.assertIsNone(self.panel.mic.muted, 'none plugged in')

    def test_the_scroll_wheel_turns_the_pages(self):
        from hanami.stats import Stats
        sampled = []
        self.panel.stats_source = lambda: sampled.append(1) or Stats(12.0, (8 * 2 ** 30, 32 * 2 ** 30), 50.0,
                                                                     (2 * 2 ** 30, 12 * 2 ** 30), 60)
        self.panel.pages.go(0)
        self._open()
        pages = self.panel.pages
        self.assertEqual((pages.current, self.panel.dots.current, self.panel.dots.count), (0, 0, 3))
        self._wheel(1)
        self.assertEqual((pages.current, self.panel.dots.current), (1, 1), 'down: the next page')
        self.assertEqual(sampled, [], 'stats sampled only on their own page')
        self._wheel(1)
        self.assertEqual(pages.current, 2)
        self.assertEqual(len(sampled), 1, 'sampled at once')
        self.assertTrue(self.panel._stats.isActive(), 'and once a second from then')
        self.assertEqual(self.panel.stat_rows['vram'].value, '2.0/12 GB')
        self.assertEqual(self.panel.stat_rows['gpu_temp'].value, '60°C')
        self.assertFalse(self.panel.stat_rows['cpu_temp'].isVisibleTo(self.panel),
                         'no processor temperature without Hanami Sensors')
        self.assertEqual(self.panel._stats.interval(), self.panel_module.STATS_QUICK[0],
                         'looked at often at first, while the temperature may be on its way')
        self.panel.stats_source = lambda: Stats(12.0, (8 * 2 ** 30, 32 * 2 ** 30), cpu_temp=71.0)
        self.panel._sample()
        self.assertEqual(self.panel.stat_rows['cpu_temp'].value, '71°C')
        self.assertEqual(self.panel._stats.interval(), self.panel_module.STATS_EVERY, 'there: once a second')
        self._wheel(1)
        self.assertEqual((pages.current, self.panel.dots.current), (0, 0), 'past the last: round to the first')
        self.assertFalse(self.panel._stats.isActive(), 'the stats out of sight: not sampled')
        self._wheel(-1)
        self.assertEqual((pages.current, self.panel.dots.current), (2, 2), 'up from the first: round to the last')
        self.panel.slide_away()
        self.assertFalse(self.panel._stats.isActive(), 'nothing sampled once it has gone')
        self.panel.set_pages(['apps', 'stats'])
        self.assertEqual((self.panel.dots.count, pages.position), (2, 1), 'two pages: the stats still in sight')
        self.panel.set_pages(['pinned'])
        self.assertFalse(self.panel.dots.isVisibleTo(self.panel), 'one page: no dots')
        self.panel.set_pages(list(self.panel_module.PAGES))
        self.panel.pages.go(0)
        self.panel.stats_source = self.controller.sampler.take

    def test_pages_are_chosen_in_settings(self):
        window = SettingsWindow([], False, (True, True, False), (True, hanami.SOUND_HOTKEY), 'right',
                                panel_pages=self.controller.settings.panel_pages)
        window.pages_changed.connect(self.controller._pages_changed)
        try:
            switches = window.page_switches
            switches['stats'].setChecked(False)
            self.assertEqual(self.controller.settings.panel_pages, ['apps', 'pinned'], 'kept')
            self.assertEqual(self.panel.pages.shown, [0, 1])
            switches['apps'].setChecked(False)
            self.assertFalse(switches['pinned'].isEnabled(), 'the last one can’t be turned off')
            self.assertEqual(self.controller.settings.panel_pages, ['pinned'])
        finally:
            window.close()
            self.controller._pages_changed(list(self.panel_module.PAGES))

    def test_its_apps_are_chosen_in_settings(self):
        s = self.controller.settings
        self.assertEqual(s.panel_hidden, [], 'every app shows until one is turned off')
        window = SettingsWindow([], False, (True, True, False), (True, hanami.SOUND_HOTKEY), 'right',
                                panel_pages=s.panel_pages, panel_hidden=s.panel_hidden)
        window.panel_apps_changed.connect(self.controller._panel_apps_changed)
        try:
            self.controller._fill_panel()
            self.assertIn('Dropshift', self.panel.buttons)
            window.panel_app_checks['Dropshift'].setChecked(False)
            self.assertEqual(s.panel_hidden, ['Dropshift'], 'kept')
            self.assertNotIn('Dropshift', self.panel.buttons, 'and gone from the panel at once')
            self.assertIn('Keytap', self.panel.buttons)
            self.controller._fill_panel()
            self.assertNotIn('Dropshift', self.panel.buttons, 'still gone the next time it slides out')
            window.page_switches['apps'].setChecked(False)
            self.assertFalse(window.panel_app_checks['Keytap'].isEnabled(), 'nothing to choose without the page')
            window.panel_app_checks['Dropshift'].setChecked(True)
            self.assertEqual(s.panel_hidden, [])
            self.assertIn('Dropshift', self.panel.buttons)
        finally:
            window.close()
            self.controller._panel_apps_changed([])
            self.controller._pages_changed(list(self.panel_module.PAGES))

    def test_shortcuts(self):
        from unittest import mock
        from hanami.ui import pins
        site = pins.for_address('www.Example.com/news')
        self.assertEqual((site.kind, site.target, site.name), ('website', 'https://www.Example.com/news', 'example.com'))
        self.assertIsNone(pins.for_address('not a website'))
        folder = pins.for_path(str(Path(__file__).parent))
        self.assertEqual((folder.kind, folder.name), ('folder', 'tests'))
        program = pins.for_path(sys.executable)
        self.assertEqual((program.kind, program.name), ('file', Path(sys.executable).stem))
        window = SettingsWindow([], False, (True, True, False), (True, hanami.SOUND_HOTKEY), 'right',
                                pinned=self.controller.settings.pinned)
        window.pins_changed.connect(self.controller._pins_changed)
        opened, settings_pages = [], []
        try:
            window.address.setText('example.com')
            window._add_website()
            window._pin(program)
            window._pin(program)
            self.assertEqual(window.pin_note.text(), f'{program.name} is already pinned.')
            self.assertEqual([p.name for p in self.controller.settings.pinned], ['example.com', program.name], 'kept')
            with mock.patch.object(pins, 'open_pin', lambda pin: opened.append(pin.name) or ''), \
                    mock.patch.object(self.controller, 'show_settings', lambda page='': settings_pages.append(page)):
                self._open()
                self._wheel(1)
                self.assertEqual(len(self.panel.pin_buttons), 3, 'the two, then a plus')
                self.panel.pin_buttons[1].clicked.emit(program.name)
                self.assertEqual(opened, [program.name])
                self.assertFalse(self.panel.isVisible(), 'it goes once something is opened')
                self._open()
                self.panel.pin_buttons[-1].clicked.emit()
                self.assertEqual(settings_pages, ['Edge panel'], 'the plus: to Settings, to add more')
            window._remove_pin(0)
            self.assertEqual([p.name for p in self.controller.settings.pinned], [program.name])
        finally:
            window.close()
            self.controller._pins_changed([])
            self.panel.pages.go(0)

    def test_hanami_sensors_in_settings(self):
        from hanami import sensors
        window = SettingsWindow([], False, (True, True, False), (True, hanami.SOUND_HOTKEY), 'right')
        asked = []
        window.sensors_asked.connect(asked.append)
        try:
            shown = lambda: (window.sensors_status.text(), window.sensors_install.text(),
                             not window.sensors_install.isHidden(), window.sensors_install.isEnabled(),
                             not window.sensors_remove.isHidden())
            window.show_sensors(sensors.State('', '1.0.0', True, True))
            self.assertEqual(shown(), ('Not installed.', 'Install', True, True, False))
            window.sensors_install.click()
            self.assertEqual(asked, ['--install'])
            window.show_sensors(sensors.State('', '1.0.0', True, True), 'Installing…')
            self.assertFalse(window.sensors_install.isEnabled(), 'not twice at once')
            window.show_sensors(sensors.State('1.0.0', '1.0.0', True, True))
            self.assertEqual(shown(), ('Installed.', 'Install', False, True, True))
            window.sensors_remove.click()
            self.assertEqual(asked[-1], '--uninstall')
            window.show_sensors(sensors.State('1.0.0', '1.1.0', True, True))
            self.assertEqual(shown()[1:], ('Update', True, True, True), 'a newer one in this Hanami: Update')
            window.show_sensors(sensors.State('', '1.0.0', False, True))
            self.assertIn('PawnIO', window.sensors_status.text())
            self.assertFalse(window.sensors_install.isEnabled(), 'nothing to read through without PawnIO')
            window.show_sensors(sensors.State('', '1.0.0', True, False))
            self.assertIn('.NET 10', window.sensors_status.text())
            window.show_sensors(sensors.State('', '', True, True), problem='')
            self.assertEqual(window.sensors_status.text(), 'Not in this build of Hanami.')
            window.show_sensors(sensors.State('', '1.0.0', True, True), problem='Its setup failed (9).')
            self.assertFalse(window.sensors_problem.isHidden())
        finally:
            window.close()

    def test_volume(self):
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtTest import QTest
        self.controller._brightness_changed(False)          # the volume alone
        self._open()
        self.assertFalse(self.panel.fold.isVisibleTo(self.panel), 'no output yet: no sliders button')
        self.controller._sound_polled('', None, 53)
        self.assertTrue(self.panel.fold.isVisibleTo(self.panel), 'a sliders button, brightness off or not')
        QTest.mouseClick(self.panel.fold, Qt.LeftButton)
        row, track = self.panel.volume, self.panel.volume._track()
        self.assertTrue(row.isVisibleTo(self.panel))
        self.assertEqual((row.name, row.value), ('Volume', 53))
        y = round(track.center().y())
        QTest.mousePress(row, Qt.LeftButton, Qt.NoModifier, QPoint(round(track.left() + track.width() / 4), y))
        QTest.mouseRelease(row, Qt.LeftButton, Qt.NoModifier, QPoint(round(track.left() + track.width() / 4), y))
        wheel = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, 120), Qt.NoButton,
                            Qt.NoModifier, Qt.NoScrollPhase, False)
        position = self.panel.pages.position
        qt.sendEvent(row, wheel)
        self.assertEqual(row.value, 27, 'the wheel over it: up a step')
        self.assertEqual(self.panel.pages.position, position, 'and the page stays')
        deadline = time.monotonic() + 3
        while self.volumes_set[-1:] != [27] and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(self.volumes_set[-1:], [27], 'set, on the sound thread')
        self.controller._sound_polled('', None, 60)
        self.assertEqual(row.value, 27, 'a reading from before doesn’t move it back')
        self.controller._sound_polled('', None, None)
        self.assertFalse(self.panel.fold.isVisibleTo(self.panel), 'no output any more: gone')
        self.controller._brightness_changed(True)

    def test_buttons(self):
        from hanami.ui.panel import INNER
        p = self.panel
        self._open()
        self.controller._sound_polled('', None, 53)
        shown =lambda: [w.isVisibleTo(p) for w in (p.fold, p.sound, p.mic)]
        self.assertEqual(shown(), [True, True, True], 'all of them at first')
        tall = p.height()
        window = SettingsWindow([], False, (True, True, False), (True, hanami.SOUND_HOTKEY), 'right')
        window.buttons_changed.connect(self.controller._buttons_changed)
        try:
            window.button_switches['levels'].setChecked(False)
            self.assertEqual(shown(), [False, True, True])
            self.assertLess(p.height(), tall, 'the panel shrinks to what it holds')
            self.assertFalse(window.brightness_switch.isEnabled(), 'brightness is in the drop-down')
            window.button_switches['mic'].setChecked(False)
            self.assertEqual(shown(), [False, True, False])
            self.assertEqual(p.sound.width(), INNER, 'the sound switch takes the mic’s room')
            window.button_switches['output'].setChecked(False)
            self.assertEqual(shown(), [False, False, False])
            self.assertEqual(self.controller.settings.panel_buttons, [], 'kept')
            window.button_switches['mic'].setChecked(True)
            window.button_switches['levels'].setChecked(True)
            self.assertEqual(shown(), [True, False, True])
            self.assertTrue(window.brightness_switch.isEnabled())
            self.assertEqual(self.controller.settings.panel_buttons, ['levels', 'mic'], 'kept, in order')
        finally:
            window.close()
            self.controller._buttons_changed(['levels', 'output', 'mic'])
            self.controller._sound_polled('', None, None)
        self.assertEqual(shown(), [False, True, True])
        self.assertEqual(p.sound.width(), INNER - p.mic.width() - 6, 'back beside the mic')

    def test_brightness(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        from hanami.brightness import Monitor
        monitors, s = self.controller.monitors, self.screen
        looked = monitors.looked
        self._open()
        self.assertEqual(monitors.looked, looked + 1, 'looked at again as the panel comes out')
        self.controller._monitors_found([Monitor('a', 'TYPEC', 40), Monitor('b', 'DELL G2524H', 75)])
        rows = self.panel.brightness_rows
        self.assertEqual([(row.name, row.value) for row in rows], [('TYPEC', 40), ('DELL G2524H', 75)])
        self.assertTrue(self.panel.fold.isVisibleTo(self.panel), 'a sliders button')
        self.assertFalse(self.panel.screens.isVisibleTo(self.panel), 'its sliders folded away')
        folded, top = self.panel.height(), self.panel.y()
        QTest.mouseClick(self.panel.fold, Qt.LeftButton)
        self.assertTrue(self.panel.screens_open, 'clicked: they drop down')
        self.assertEqual(self.panel.screens.height(), self.panel._sliders.height())
        self.assertGreater(self.panel.height(), folded + 60, 'the panel grows to hold them')
        self.assertEqual(self.panel.y(), top, 'its top where it was')
        row, track = rows[1], rows[1]._track()
        y = round(track.center().y())
        QTest.mousePress(row, Qt.LeftButton, Qt.NoModifier, QPoint(round(track.left() + track.width() / 4), y))
        QTest.mouseMove(row, QPoint(round(track.center().x()), y))
        self.assertEqual(monitors.sent, [('b', 25), ('b', 50)], 'set as it goes')
        self.controller._monitors_found([Monitor('a', 'TYPEC', 40), Monitor('b', 'DELL G2524H', 75)])
        self.assertEqual(row.value, 50, 'a reading from before doesn’t move it back')
        self.assertIs(self.panel.brightness_rows[1], row, 'the same monitors: the same sliders')
        self.rest_at(s.center().x(), s.center().y(), 0.7)
        self.assertTrue(self.panel.isVisible(), 'dragged past its edge, a slider holds it out')
        QTest.mouseRelease(row, Qt.LeftButton, Qt.NoModifier, QPoint(round(track.center().x()), y))
        self.rest_at(s.center().x(), s.center().y(), 0.7)
        self.assertFalse(self.panel.isVisible(), 'and once let go, it goes')
        self.assertFalse(self.panel.screens_open, 'folded again for next time')
        self.assertFalse(self.panel.screens.isVisibleTo(self.panel))
        self._open()
        QTest.mouseClick(self.panel.fold, Qt.LeftButton)
        QTest.mouseClick(self.panel.fold, Qt.LeftButton)
        self.assertEqual((self.panel.screens_open, self.panel.height()), (False, folded), 'clicked again: folded')
        self.panel.slide_away()
        self.controller._brightness_changed(False)
        self.assertFalse(self.panel.fold.isVisibleTo(self.panel))
        self.assertFalse(self.controller.settings.panel_brightness, 'kept')
        looked = monitors.looked
        self._open()
        self.assertEqual(monitors.looked, looked, 'off: not looked at')
        self.controller._brightness_changed(True)
        self.controller._monitors_found([])
        self.assertFalse(self.panel.fold.isVisibleTo(self.panel), 'no monitor answers, no output: no sliders button')
        window = SettingsWindow([], False, (True, True, False), (True, hanami.SOUND_HOTKEY), 'right')
        window.brightness_changed.connect(self.controller._brightness_changed)
        try:
            window.show_monitors(None)
            self.assertEqual(window.monitors_found.text(), 'Looking for monitors…')
            window.show_monitors(['TYPEC', 'DELL G2524H'])
            self.assertEqual(window.monitors_found.text(), 'Found: TYPEC, DELL G2524H.')
            window.show_monitors([])
            self.assertEqual(window.monitors_found.text(), 'No monitor has DDC/CI turned on.')
            window.brightness_switch.setChecked(False)
            self.assertFalse(self.controller.settings.panel_brightness)
            self.assertTrue(window.monitors_found.isHidden())
            window.brightness_switch.setChecked(True)
            window.panel_on.setChecked(False)
            self.assertFalse(window.brightness_switch.isEnabled(), 'nothing to choose with the panel off')
        finally:
            window.close()
            self.controller._brightness_changed(True)

    def test_the_sound_button_asks_for_the_other(self):
        from hanami.ui.sound import SoundToggle
        button, asked = SoundToggle(), []
        button.chosen.connect(asked.append)
        button.show_output('speakers')
        button._other() == 'headphones' and button.chosen.emit(button._other())
        button.show_output('headphones')
        button.chosen.emit(button._other())
        button.show_output(None)
        button.chosen.emit(button._other())
        self.assertEqual(asked, ['headphones', 'speakers', 'headphones'], 'neither: the headphones')

    def test_turned_off_or_moved_in_settings(self):
        window = SettingsWindow([], False, (True, True, False), (True, hanami.SOUND_HOTKEY), 'right')
        window.panel_changed.connect(self.controller._panel_changed)
        window.edge_buttons['left'].click()
        self.assertEqual((self.controller.settings.panel_edge, self.panel.edge), ('left', 'left'))
        window.panel_on.setChecked(False)
        self.assertEqual((self.controller.settings.panel_edge, self.panel.edge), ('', None))
        self.assertFalse(window.edge_buttons['right'].isEnabled())
        window.close()

    def test_sliding_out_takes_the_glass_from_where_it_rests_once(self):
        from unittest import mock
        from PySide6.QtGui import QColor, QGuiApplication, QPixmap
        screen = QGuiApplication.primaryScreen()
        rest, start = self.panel._places(self.screen)
        self.assertEqual(start, rest, 'it fades in where it rests: slid in, Windows drew it washed out a moment')
        taken, later = [], []

        def grab(win_id, x=0, y=0, w=-1, h=-1):
            taken.append((self.panel.pos(), self.panel.windowOpacity()))
            pm = QPixmap(max(1, w), max(1, h))
            pm.fill(QColor('#f4f5f8'))
            return pm

        self.point = rest + self.QPoint(20, 40)
        with mock.patch.object(self.suitetheme, 'glass_on', lambda: True), \
                mock.patch.object(self.suitetheme, 'look', lambda: 'liquid'), \
                mock.patch.object(self.suitetheme, 'motion_on', lambda: True), \
                mock.patch.object(self.panel_module.theme, 'motion_on', lambda: True), \
                mock.patch.object(type(screen), 'grabWindow', lambda s, *a: grab(*a)), \
                mock.patch.object(self.suitetheme, '_capture_later', lambda w, final: later.append(final) or True), \
                mock.patch.object(self.suitetheme, '_watch_around', lambda *a, **kw: None), \
                mock.patch.object(self.suitetheme, '_drag_images', lambda native: []):
            self.panel.slide_out(self.screen)
            deadline = time.monotonic() + 0.45
            while time.monotonic() < deadline:
                qt.processEvents()
                time.sleep(0.01)
            self.assertEqual([at for at, _ in taken], [rest], 'taken once, at its resting place, before it shows')
            self.assertEqual(later, [], 'growing out of its edge does not re-capture it')
            self.assertEqual(self.panel.pos(), rest)
            self.panel.hide()



class WindowThreadTests(_Controlled):
    """Nothing slow on the windows' thread, nothing left behind as things move, and an open tray
    menu left alone - each found by .dev/hunt/hunt_hanami.py in Keytap's folder (2026-10-26)."""

    def _spin(self, seconds: float) -> None:
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            qt.processEvents()
            time.sleep(0.01)

    def test_an_open_tray_menu_is_left_alone(self):
        # Grabbit's tooltip changes every second as it downloads: each change made the menu again,
        # closing it under the pointer.
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QIcon
        from hanami.host import Member
        host, menu = self.controller.host, self.controller._menu
        host.members['Grabbit'] = Member('Grabbit', 1, QIcon(), None, [{'id': 'quit', 'text': 'Quit'}], 'Grabbit')
        host.changed.emit()
        made = []
        real_clear = menu.clear
        menu.clear = lambda: (made.append(1), real_clear())
        try:
            menu.popup(QPoint(300, 300))
            qt.processEvents()
            self.assertTrue(menu.isVisible())
            for speed in range(3):
                host.members['Grabbit'].tooltip = f'Grabbit\n↓ {speed} MB/s'
                host.changed.emit()
            self.assertEqual(made, [], 'a tooltip changing leaves it be')
            host.members['Grabbit'].items = [{'id': 'pause', 'text': 'Pause all'}, {'id': 'quit', 'text': 'Quit'}]
            host.changed.emit()
            self.assertEqual(made, [], 'its items changing too, while it is open')
            menu.hide()
            self._spin(0.1)
            self.assertEqual(made, [1], 'made again once it has closed')
            grabbit = next(a.menu() for a in menu.actions() if a.text() == 'Grabbit')
            self.assertEqual([a.text() for a in grabbit.actions()], ['Pause all', 'Quit'])
        finally:
            menu.clear = real_clear
            del host.members['Grabbit']

    def test_the_hotkey_cleared_with_its_clear_button(self):
        from PySide6.QtGui import QKeySequence
        window = SettingsWindow([], False, (True, True, False), (True, 'Ctrl+Alt+S'))
        said = []
        window.sound_changed.connect(lambda on, hotkey: said.append((on, hotkey)))
        window.sound_key.setKeySequence(QKeySequence('Ctrl+Alt+F12'))
        window.sound_key.editingFinished.emit()
        window.sound_key.clear()                    # what its clear button does
        self.assertEqual(said, [(True, 'Ctrl+Alt+F12'), (True, '')])
        window.close()

    def test_animations_are_let_go_once_they_stop(self):
        from PySide6.QtCore import QEvent, QObject
        from hanami.stats import Stats
        from hanami.ui import panel as panel_module
        if not self.suitetheme.motion_on():
            self.skipTest('animations are off on this PC')
        panel = self.controller.panel
        panel.show()

        def count(widget) -> int:
            qt.sendPostedEvents(None, QEvent.DeferredDelete)
            return len(widget.findChildren(QObject))
        stats = Stats(12.0, (8 * 2 ** 30, 32 * 2 ** 30), 50.0, (2 * 2 ** 30, 12 * 2 ** 30), 60)
        row, button, pages = panel.stat_rows['cpu'], panel.hanami, panel.pages
        before = count(row), count(button), count(pages), count(panel)
        for _ in range(30):
            panel.show_stats(stats)                 # each sample's bar glides
            button.enterEvent(QEvent(QEvent.Enter))
            button.leaveEvent(QEvent(QEvent.Leave))
            pages.go((pages.position + 1) % len(pages.shown))
            panel._fold_to(True)
            panel._fold_to(False)
        self._spin(0.6)                             # all of them done
        after = count(row), count(button), count(pages), count(panel)
        self.assertEqual(after, before, 'each animation deleted once it stopped')
        panel.hide()

    def test_an_update_given_up_frees_the_window_at_once(self):
        # Grabbit's staged 3,000 files took 1.2 s to delete on the windows' thread, frozen meanwhile.
        from unittest import mock
        staged = WORK / 'given-up' / 'Grabbit.new'
        staged.mkdir(parents=True, exist_ok=True)
        deleted = []

        def slow_rmtree(path, ignore_errors=False):
            time.sleep(0.5)
            deleted.append(Path(path))
        job = hanami._Job('Grabbit', 'update')
        job.staged = staged
        self.controller.jobs['Grabbit'] = job
        with mock.patch.object(hanami.shutil, 'rmtree', slow_rmtree):
            started = time.monotonic()
            self.controller._job_finished('Grabbit', 'Cancelled.')
            self.assertLess(time.monotonic() - started, 0.2, 'not waited for')
            self.assertFalse(staged.exists(), 'moved aside at once')
            staged.mkdir()
            (staged / 'Grabbit.exe').write_bytes(b'the next try')    # unpacked again meanwhile
            self._spin(0.8)
        self.assertEqual(len(deleted), 1)
        self.assertTrue(deleted[0].name.startswith('Grabbit.new.gone-'), deleted)
        self.assertTrue((staged / 'Grabbit.exe').exists(), 'the next try left be')
        hanami.installer.sweep(staged.parent)
        self.assertEqual([p.name for p in staged.parent.iterdir()], ['Grabbit.new'], 'and the rest swept away')

    def test_a_silent_connection_doesnt_hold_hanami(self):
        # One that connected and took its time froze the windows for up to half a second.
        import threading
        from PySide6.QtCore import QTimer
        answers = []

        def client():
            with open(rf'\\.\pipe\{hanami.SERVER_NAME}', 'r+b', buffering=0) as pipe:
                time.sleep(0.6)
                pipe.write(b'state')
                answers.append(pipe.read(1 << 16))
        thread = threading.Thread(target=client)
        thread.start()
        ticks = []
        timer = QTimer(interval=50)
        timer.timeout.connect(lambda: ticks.append(time.monotonic()))
        timer.start()
        self._spin(0.5)
        timer.stop()
        thread.join(3)
        self._spin(0.2)
        self.assertGreaterEqual(len(ticks), 5, 'the windows went on meanwhile')
        gaps = [b - a for a, b in zip(ticks, ticks[1:])]
        self.assertLess(max(gaps), 0.15, f'never held up: {gaps}')
        self.assertTrue(answers and answers[0].startswith(b'{'), f'and it was answered: {answers}')

    def test_versions_are_read_off_the_windows_thread(self):
        from unittest import mock
        exe = Path(sys.executable)

        def slow_version(path):
            time.sleep(0.4)
            return '7.7.7'
        self.controller._versions.clear()
        with mock.patch.object(hanami.installer, 'exe_version', slow_version), \
                mock.patch.object(hanami.Settings, 'exe', lambda s, name: exe):
            started = time.monotonic()
            self.assertEqual(self.controller.version_of('Grabbit', exe), '', 'not known yet')
            self.assertLess(time.monotonic() - started, 0.1, 'not waited for')
            deadline = time.monotonic() + 3.0     # (a fixed 0.7 s failed now and then with the whole file running)
            while self.controller.version_of('Grabbit', exe) != '7.7.7' and time.monotonic() < deadline:
                self._spin(0.1)
            self.assertEqual(self.controller.version_of('Grabbit', exe), '7.7.7', 'known once read')

    def test_where_the_sound_goes_is_asked_off_the_windows_thread(self):
        from unittest import mock
        from hanami.ui.launcher import LauncherWindow
        controller = self.controller
        controller.settings.set_output('speakers', 'sp', 'Speakers')
        controller.settings.set_output('headphones', 'hp', 'Headphones')

        def slow_current():
            time.sleep(0.3)
            return 'hp'
        controller.window = LauncherWindow()
        controller.window.show()
        with mock.patch.object(hanami.audio, 'current', slow_current), \
                mock.patch.object(hanami.audio, 'mic_muted', lambda: False):
            started = time.monotonic()
            controller._poll_tick()
            self.assertLess(time.monotonic() - started, 0.1, 'not waited for')
            self._spin(0.6)
            self.assertEqual(controller.window.sound.side, 'headphones', 'shown once known')
        controller.window.close()

    def test_windows_are_made_ready_soon_after_start(self):
        # Unseen, so the panel's first slide and the window's first opening don't stutter.
        from hanami.ui import pins
        controller = self.controller
        controller.settings.pinned = [pins.for_address('example.com')]
        controller._warm_up()
        self.assertIsNotNone(controller.window)
        self.assertTrue(controller.window.internalWinId() and controller.panel.internalWinId(), 'their own windows made')
        self.assertFalse(controller.window.isVisible() or controller.panel.isVisible(), 'and not shown')
        self.assertIn(('website', 'https://example.com'), controller._pin_icons, 'the pinned icons made')
        controller.settings.pinned = []

    def test_settings_is_made_ready_too_and_made_again_for_a_new_app(self):
        from unittest import mock
        controller = self.controller
        controller._warm_settings()
        made = controller.settings_window
        try:
            self.assertIsNotNone(made)
            self.assertTrue(made.internalWinId(), 'its own window made')
            self.assertFalse(made.isVisible(), 'and not shown')
            controller.show_settings()
            self.assertIs(controller.settings_window, made, 'the one made ready is the one opened')
            made.close()
            listed = controller._settings_apps
            with mock.patch.object(hanami.Controller, 'listed', lambda self, name: name != listed[0]):
                controller.show_settings()
            self.assertIsNot(controller.settings_window, made, 'the apps listed changed: made again')
        finally:
            self.settle_sound()
            controller.settings_window.close()

    def test_running_programs_are_seen_coming_and_going(self):
        import subprocess
        ping = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'PING.EXE'
        named = os.path.normcase(str(ping))
        process = subprocess.Popen([str(ping), '-n', '2', '127.0.0.1'], stdout=subprocess.DEVNULL,
                                   creationflags=0x08000000)
        time.sleep(0.2)
        self.assertIn(named, hanami.win32.running_programs(), 'seen once started')
        self.assertIn(named, hanami.win32.running_programs(), 'and still, looked at again')
        process.wait(5)
        self.assertNotIn(named, hanami.win32.running_programs(), 'gone once it has')


class CopyBuiltHereTests(unittest.TestCase):
    """A copy built on this PC, which Hanami didn't install, is still offered its updates."""

    def controller(self, version, updates_itself=False):
        from types import SimpleNamespace as Space
        from pathlib import Path
        from hanami import app as module, catalog
        exe = Path(r'C:\built\Keytap\Keytap.exe')
        fake = Space(latest={'Keytap': Space(version='2.0.0', asset=object())}, _not_newest=set())
        fake.settings = Space(exe=lambda name: exe, installed=lambda name: None)
        fake.version_of = lambda name, path: version
        fake.built_here = lambda name: module.Controller.built_here(fake, name)
        entry = Space(dev_build=exe, updates_itself=updates_itself)
        return module.Controller, fake, entry, catalog

    def ask(self, version, updates_itself=False, not_newest=False):
        from unittest.mock import patch
        controller, fake, entry, catalog = self.controller(version, updates_itself)
        if not_newest:
            fake._not_newest.add('Keytap')
        with patch.dict(catalog.BY_NAME, {'Keytap': entry}):
            return controller.update_available(fake, 'Keytap'), controller.built_here(fake, 'Keytap')

    def test_an_older_build_is_offered_the_release(self):
        self.assertEqual(self.ask('1.0.0')[0], True)

    def test_a_build_at_the_release_is_not(self):
        self.assertEqual(self.ask('2.0.0')[0], False)

    def test_a_build_whose_version_isnt_known_yet_is_not(self):
        self.assertEqual(self.ask('')[0], False)

    def test_one_with_no_version_stamped_that_isnt_the_newest_release_is(self):
        """Homework Hub's exe carried no version before 1.12.18: told by its hash instead."""
        self.assertEqual(self.ask('', not_newest=True)[0], True)

    def test_an_app_with_its_own_updater_is_offered_its_updates_too(self):
        """Until 2026-11-21 Grabbit and Homework Hub were left out: never offered, and the check
        said they were up to date."""
        offered, home = self.ask('1.0.0', updates_itself=True)
        from pathlib import Path
        self.assertEqual((offered, home), (True, Path(r'C:\built\Keytap')))

    def test_the_update_goes_in_the_folder_it_runs_from(self):
        from pathlib import Path
        self.assertEqual(self.ask('1.0.0')[1], Path(r'C:\built\Keytap'))


class FootCheckTests(unittest.TestCase):
    def setUp(self):
        from hanami.ui.launcher import LauncherWindow
        self.window = LauncherWindow()
        self.addCleanup(self.window.close)

    def test_the_window_has_a_way_to_check(self):
        from unittest.mock import MagicMock
        self.assertIn('href="check"', self.window.foot.text())
        asked = MagicMock()
        self.window.check_updates.connect(asked)
        self.window.foot.linkActivated.emit('check')
        asked.assert_called_once()

    def test_it_says_when_checking_and_when_nothing_is_new(self):
        self.window.show_checking(True, False)
        self.assertIn('Checking', self.window.foot.text())
        self.assertNotIn('href="check"', self.window.foot.text())
        self.window.show_checking(False, True)
        self.assertIn('up to date', self.window.foot.text())
        self.window.show_checking(False, False)
        self.assertIn('href="check"', self.window.foot.text())


class MorphTests(unittest.TestCase):
    """The window's changes play as one movement, then leave nothing behind."""

    def setUp(self):
        from unittest import mock
        from hanami.ui import suitetheme
        from hanami.ui.launcher import CardState, LauncherWindow
        from hanami.ui import theme      # the launcher asks theme, which took suitetheme's names
        patches = [mock.patch.object(theme, 'motion_on', lambda: True),
                   mock.patch.object(suitetheme, 'game_in_front', lambda: False)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.CardState = CardState
        self.window = LauncherWindow()
        self.names = [n for n in self.window.cards][:5]
        self.window.arrange(self.names)
        for name in self.names:
            self.window.cards[name].show_state(CardState(exe=Path(sys.executable), version='1.0.0', installed=True))
        self.window.resize(1000, 900)
        self.window.show()
        self.addCleanup(self.window.close)
        self.settle(0.3)

    def settle(self, seconds):
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            QApplication.processEvents()

    def plays_then_clears(self, change):
        morph = self.window.morph
        change()
        self.settle(0.05)
        self.assertTrue(morph.isVisible(), 'it moves')
        self.assertIsNotNone(self.window.cards_area.widget().graphicsEffect(), 'the cards wait under it')
        self.settle(0.6)
        self.assertFalse(morph.isVisible(), 'and is over')
        self.assertIsNone(self.window.cards_area.widget().graphicsEffect(), 'the cards are back as they are')

    def test_compacting_and_back(self):
        self.plays_then_clears(lambda: self.window.resize(1000, self.window.minimumHeight()))
        self.plays_then_clears(lambda: self.window.resize(1000, 900))

    def test_a_cards_buttons_changing(self):
        card = self.window.cards[self.names[0]]
        self.plays_then_clears(lambda: card.show_state(
            self.CardState(exe=Path(sys.executable), version='1.0.0', latest='2.0.0', update=True, installed=True)))

    def test_nothing_moves_for_an_installs_progress(self):
        card = self.window.cards[self.names[0]]
        card.show_state(self.CardState(exe=Path(sys.executable), version='1.0.0', installed=True, busy='download',
                                       done=1, total=10))
        self.settle(0.6)
        card.show_state(self.CardState(exe=Path(sys.executable), version='1.0.0', installed=True, busy='download',
                                       done=5, total=10))
        self.settle(0.02)
        self.assertFalse(self.window.morph.isVisible())

    def test_not_with_animations_off(self):
        from unittest import mock
        from hanami.ui import theme
        with mock.patch.object(theme, 'motion_on', lambda: False):
            self.window.resize(1000, self.window.minimumHeight())
            self.settle(0.05)
            self.assertFalse(self.window.morph.isVisible())


class CentredTextTests(unittest.TestCase):
    """Every line of text on every settings page has its letters centred on the icon, switch,
    button or box beside it - "Settings" by the logo too (the user, 2026-11-27: "Text not
    centered man check all the text check all the spacing")."""

    def test_every_page(self):
        from PySide6.QtCore import QEventLoop, QTimer
        from hanami.ui import suitesettings
        window = SettingsWindow(['Keytap'], False, (True, True, False))
        window.resize(900, 700)
        window.show()
        try:
            for index, title in enumerate(window.nav.titles()):
                window.nav.choose(index)
                loop = QEventLoop()
                QTimer.singleShot(400, loop.quit)
                loop.exec()
                self.assertEqual(suitesettings.misaligned(window), [], title)
        finally:
            window.close()
            from hanami.ui import suitetheme
            suitetheme._clear_value = None          # read here: the glass tests read it afresh


class CompactCardsTests(unittest.TestCase):
    """The window shows less of each card as it shrinks, and never cuts one off."""

    def setUp(self):
        from pathlib import Path
        from hanami.ui.launcher import CardState, LauncherWindow
        self.window = LauncherWindow()
        exe = Path(sys.executable)
        self.names = [n for n in self.window.cards][:5]
        self.window.arrange(self.names)
        for name in self.names:
            self.window.cards[name].show_state(CardState(exe=exe, running=True, in_tray=True, version='1.2.3', installed=True))
        self.window.show()
        self.addCleanup(self.window.close)

    def size(self, width, height):
        self.window.resize(width, height)
        for _ in range(3):
            QApplication.processEvents()

    def test_no_card_is_cut_off_at_any_size(self):
        window = self.window
        for width in range(window.minimumWidth(), 1100, 90):
            for height in range(window.minimumHeight(), 820, 45):
                self.size(width, height)
                self.assertEqual(window.cards_area.verticalScrollBar().maximum(), 0, (width, height))
                for card in window.cards.values():
                    if card.isVisible():
                        self.assertLessEqual(card.geometry().right(), window.cards_area.viewport().width(), (width, height))

    def test_it_shows_less_as_it_shrinks_and_more_again(self):
        from hanami.ui import launcher
        window = self.window
        card = window.cards[self.names[0]]
        self.size(1000, 900)
        self.assertEqual(window._tier, launcher.FULL)
        self.assertTrue(card.about.isVisible())
        self.size(1000, window.minimumHeight())
        self.assertGreaterEqual(window._tier, launcher.LINE)
        self.assertFalse(card.about.isVisible())
        self.size(1000, 900)
        self.assertEqual(window._tier, launcher.FULL)
        self.assertEqual(card.quit.text(), 'Quit')

    def test_buttons_keep_their_words_wherever_they_fit(self):
        """Icons only when the words don't fit (the user: icons "when there's clearly so much space
        left on each pill"): the version gives way first, and the words are never cut."""
        from pathlib import Path
        from hanami.ui import launcher
        window = self.window
        card = window.cards[self.names[0]]
        card.show_state(launcher.CardState(exe=Path(sys.executable), running=True, in_tray=True, version='1.2.3',
                                           installed=True, latest='1.2.4', update=True))
        shown = [window.cards[n] for n in self.names]
        width = 2 * max(c.least_width(launcher.WORDS) for c in shown) + launcher._SLIM_GAP + 2 * launcher._SLIM_MARGIN
        self.size(width + 2, window.minimumHeight())
        self.assertLessEqual(window._tier, launcher.WORDS)
        for button, words in ((card.open, 'Open'), (card.update_button, 'Update'), (card.quit, 'Quit')):
            self.assertEqual(button.text(), words)
            self.assertGreaterEqual(button.width(), button.sizeHint().width(), f'{words} is cut')
        self.assertEqual(card.name.toolTip(), '1.2.3')

    def test_names_sit_level_with_their_icons(self):
        """On one line the name's capitals are centred on the icon, in words and as icons; roomy,
        their top meets the icon's (the user: "make sure the app names are centered against their icon")."""
        from PySide6.QtCore import QPoint
        from hanami.ui import launcher
        window = self.window

        def caps(card):
            top = card.name.mapTo(card, QPoint(0, card.name.contentsRect().top())).y() + card._caps_below_top()
            return top, top + card._cap

        def icon(card):
            top = card.icon.mapTo(card, QPoint(0, 0)).y()
            return top, top + card.icon.height()

        width = 2 * max(window.cards[n].least_width(launcher.WORDS) for n in self.names) + launcher._SLIM_GAP \
            + 2 * launcher._SLIM_MARGIN
        for size in ((width + 2, window.minimumHeight()), (window.minimumWidth(), window.minimumHeight())):
            self.size(*size)
            self.assertGreaterEqual(window._tier, launcher.LINE, size)
            for name in self.names:
                card = window.cards[name]
                (ct, cb), (it, ib) = caps(card), icon(card)
                self.assertLessEqual(abs((ct + cb) / 2 - (it + ib) / 2), 1, (size, name))
        self.size(1000, 900)
        self.assertEqual(window._tier, launcher.FULL)
        for name in self.names:
            card = window.cards[name]
            self.assertLessEqual(abs(caps(card)[0] - icon(card)[0]), 1, name)

    def test_a_button_shown_as_an_icon_still_says_what_it_does(self):
        from hanami.ui import launcher
        window = self.window
        card = window.cards[self.names[0]]
        self.size(window.minimumWidth(), window.minimumHeight())
        self.assertEqual(window._tier, launcher.ICONS)
        self.assertEqual(card.quit.text(), '')
        self.assertFalse(card.quit.icon().isNull())
        self.assertEqual(card.quit.toolTip(), 'Quit')
        self.assertEqual(card.open.toolTip(), 'Open')



class LocateStartTests(unittest.TestCase):
    """"Find it on this PC" opens where the app most likely is, not always Documents."""

    def test_it_opens_at_the_app_itself_or_the_nearest_folder(self):
        import dataclasses

        from hanami import catalog
        from hanami.ui import launcher
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            built = root / 'src' / 'Thing' / 'dist' / 'Thing' / 'Thing.exe'
            app = dataclasses.replace(catalog.SUITE[0], name='Thing', exe_name='Thing.exe', dev_build=built)
            os.environ['HANAMI_PROGRAMS'] = str(root / 'Programs')
            launcher.BY_NAME['Thing'] = app
            try:
                # Neither there: the nearest folder of the source build that exists.
                (root / 'src' / 'Thing').mkdir(parents=True)
                self.assertEqual(launcher.locate_start('Thing'), root / 'src' / 'Thing')
                # Built here: the program itself, selected.
                built.parent.mkdir(parents=True)
                built.write_bytes(b'')
                self.assertEqual(launcher.locate_start('Thing'), built)
                # Installed by Hanami: that copy comes first.
                installed = root / 'Programs' / 'Thing' / 'Thing.exe'
                installed.parent.mkdir(parents=True)
                installed.write_bytes(b'')
                self.assertEqual(launcher.locate_start('Thing'), installed)
                # An app it does not know: Documents.
                self.assertEqual(launcher.locate_start('Nothing'), Path.home() / 'Documents')
            finally:
                del launcher.BY_NAME['Thing']
                os.environ.pop('HANAMI_PROGRAMS', None)


class FullScreenTests(unittest.TestCase):
    """win32.fullscreen_in_front: a game or a full-screen video, never a maximised window (which also
    fills the screen while the Windows taskbar is hidden; the edge panel stayed shut over a browser)."""

    def check(self, zoomed: bool, style: int) -> bool:
        from ctypes import wintypes
        win32 = hanami.win32

        class Stub:
            @staticmethod
            def GetForegroundWindow():
                return 1

            @staticmethod
            def GetClassNameW(hwnd, buffer, size):
                buffer.value = 'Chrome_WidgetWin_1'
                return 1

            @staticmethod
            def IsZoomed(hwnd):
                return int(zoomed)

            @staticmethod
            def GetWindowLongPtrW(hwnd, index):
                return style

            @staticmethod
            def MonitorFromWindow(hwnd, flags):
                return 1

            @staticmethod
            def GetWindowRect(hwnd, rect):
                rect._obj.left, rect._obj.top, rect._obj.right, rect._obj.bottom = 0, 0, 1920, 1080
                return 1

            @staticmethod
            def GetMonitorInfoW(monitor, info):
                info._obj.rcMonitor = wintypes.RECT(0, 0, 1920, 1080)
                return 1

        from unittest import mock
        with mock.patch.object(win32, "user32", Stub):
            return win32.fullscreen_in_front()

    def test_game_or_video_is_full_screen(self):
        self.assertTrue(self.check(False, 0x80000000))             # WS_POPUP, no title bar

    def test_maximised_window_is_not(self):
        self.assertFalse(self.check(True, 0x16CF0000))

    def test_window_with_a_title_bar_is_not(self):
        self.assertFalse(self.check(False, 0x14CF0000))



def _wait(test, seconds=10.0):
    """Wait, turning Qt's events, until test() is true - whether it became so."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        qt.processEvents()
        if test():
            return True
        time.sleep(0.02)
    return bool(test())


class NoisePageTests(unittest.TestCase):
    """Settings > Noise suppression, on its own: no engine, no VB-CABLE."""

    def setUp(self):
        self.window = SettingsWindow([], False, (True, True, False), voice=(False, '', 1))

    def tearDown(self):
        self.window.close()

    def test_it_follows_sound_and_opens(self):
        titles = [title for _, title in SettingsWindow.PAGES]
        self.assertEqual(titles[titles.index('Sound') + 1], 'Noise suppression')
        self.assertEqual(dict((t, m) for m, t in SettingsWindow.PAGES)['Noise suppression'], 'mic')
        self.assertEqual(self.window.pages.count(), len(SettingsWindow.PAGES), 'a page for each name')
        self.window.open_page('Noise suppression')
        self.assertEqual(self.window.pages.currentIndex(), titles.index('Noise suppression'))
        self.assertIs(self.window.pages.currentWidget(), self.window._voice_page)
        from PySide6.QtWidgets import QLabel
        heads = [w.text() for w in self.window._voice_page.findChildren(QLabel) if w.objectName() == 'section_title']
        self.assertEqual(heads, ['Virtual microphone'])

    def test_controls_say_what_was_chosen(self):
        from hanami import audio
        w, said = self.window, []
        w.voice_toggled.connect(lambda on: said.append(('on', on)))
        w.voice_mic_chosen.connect(lambda i, n: said.append(('mic', i, n)))
        w.voice_level_chosen.connect(lambda level: said.append(('level', level)))
        w.cable_asked.connect(lambda action: said.append(('cable', action)))
        self.assertEqual([b.text() for b in w.level_buttons], ['Maximum', 'Balanced', 'Light'])
        self.assertTrue(w.level_buttons[1].isChecked(), 'as stored')
        w.show_microphones([audio.Output('{a}', 'Wireless Mic Rx'), audio.Output('{b}', 'Headset Microphone')],
                           ('{gone}', 'USB Mic'))
        self.assertEqual([w.voice_mic.itemText(i) for i in range(w.voice_mic.count())],
                         ['Default microphone', 'Wireless Mic Rx', 'Headset Microphone', 'USB Mic (not connected)'])
        self.assertEqual(w.voice_mic.currentIndex(), 3)
        self.assertEqual(said, [], 'nothing said while it is filled in')
        w.voice_mic.setCurrentIndex(1)
        w.level_buttons[2].click()
        w.show_voice('Off.', True)
        w.voice_on.click()
        self.assertEqual(said, [('mic', '{a}', 'Wireless Mic Rx'), ('level', 2), ('on', True)])
        w.show_cable(hanami.voice.Cable(False, True))
        w.cable_install.click()
        w.show_cable(hanami.voice.Cable(True, True))
        w.cable_remove.click()
        self.assertEqual(said[-2:], [('cable', 'install'), ('cable', 'remove')])

    def test_buttons_and_status_follow_vb_cable(self):
        from hanami.voice import Cable
        w = self.window
        shown = lambda: (w.cable_status.text(), not w.cable_install.isHidden(), w.cable_install.isEnabled(),
                         not w.cable_remove.isHidden())
        w.show_cable(Cable(False, True))
        self.assertEqual(shown(), ('VB-CABLE is not installed.', True, True, False))
        self.assertEqual(w.cable_install.text(), 'Install VB-CABLE')
        w.show_cable(Cable(False, True), busy='Installing VB-CABLE.')
        self.assertEqual(shown(), ('Installing VB-CABLE.', True, False, False))
        w.show_cable(Cable(False, True, 'install'))
        self.assertEqual(shown(), ('Restart Windows to finish installing VB-CABLE.', False, True, False))
        w.show_cable(Cable(True, True))
        self.assertEqual(shown(), ('VB-CABLE is installed.', False, True, True))
        self.assertEqual(w.cable_remove.text(), 'Remove VB-CABLE')
        w.show_cable(Cable(True, True, 'remove'))
        self.assertEqual(shown()[0], 'Restart Windows to finish removing VB-CABLE.')
        w.show_cable(Cable(False, False))
        self.assertEqual(shown(), ('Not in this build of Hanami.', True, False, False))
        self.assertTrue(w.cable_problem.isHidden(), 'hidden until there is a problem')
        w.show_cable(Cable(False, True), problem='The VB-CABLE setup failed (code 3).')
        self.assertFalse(w.cable_problem.isHidden())
        self.assertIn('vb-cable.com', w.cable_credit.text())
        self.assertIn('donationware', w.cable_credit.text())

    def test_the_switch_waits_for_vb_cable(self):
        w = self.window
        w.show_voice('VB-CABLE is not installed.', False)
        self.assertFalse(w.voice_on.isEnabled())
        self.assertEqual(w.voice_status.text(), 'VB-CABLE is not installed.')
        w.show_voice('Off.', True)
        self.assertTrue(w.voice_on.isEnabled())
        w.voice_on.setChecked(True)
        w.show_voice('VB-CABLE is not installed.', False)
        self.assertTrue(w.voice_on.isEnabled(), 'on, it can still be turned off')

    def test_it_asks_for_its_status_each_second_while_in_sight(self):
        w, asked = self.window, []
        w.voice_wanted.connect(lambda: asked.append(1))
        w.show()
        w.open_page('Noise suppression')
        self.assertTrue(_wait(lambda: len(asked) >= 2, 3))
        w.open_page('Sound')
        count = len(asked)
        _wait(lambda: False, 1.3)
        self.assertEqual(len(asked), count, 'not while another page is in sight')
        w.hide()
        self.assertFalse(w._voice_tick.isActive())


class NoiseSuppressionTests(_Controlled):
    """The Controller with an engine of the test's own (fake_voice_engine.py), under a memory name
    of the test's own: no microphone is opened and VB-CABLE's setup is never run."""

    FAKE = [getattr(sys, '_base_executable', sys.executable) or sys.executable, '-I',
            str(Path(__file__).resolve().parent / 'fake_voice_engine.py')]

    def setUp(self):
        super().setUp()
        import uuid
        self.controller.voice = hanami.voice.Engine(command=self.FAKE,
                                                    memory=f'Local\\HanamiVoiceSettingsTest-{uuid.uuid4().hex[:10]}')
        self.controller._cable_present = True              # (as if looked at)

    def tearDown(self):
        self.controller.voice.stop(wait=1)
        s = self.controller.settings
        s.voice_on = False
        s.set_voice_mic('', '')
        s.voice_level = 0
        s.cable_pending = ''
        if self.controller.settings_window is not None:
            self.controller.settings_window.close()
        super().tearDown()

    def test_switching_on_and_off_starts_and_stops_the_engine(self):
        from unittest import mock
        c = self.controller
        with mock.patch.object(hanami.voice, 'cable_installed', lambda: True), \
                mock.patch.object(hanami.voice, 'microphones', lambda: []):
            c.show_settings('Noise suppression')
            window = c.settings_window
            self.assertTrue(_wait(lambda: window.voice_status.text() == 'Off.'), window.voice_status.text())
            self.assertTrue(window.voice_on.isEnabled())
            window.voice_on.click()
            self.assertTrue(c.settings.voice_on, 'voice/on')
            self.assertTrue(c.voice.alive())
            self.assertTrue(c._voice_watch.isActive(), 'watched every 2 s')
            self.assertTrue(_wait(lambda: (c._voice_wanted(), window.voice_status.text())[1]
                                  == 'Active. Fake Mic. Delay 30 ms.'), window.voice_status.text())
            window.level_buttons[1].click()
            self.assertEqual((c.settings.voice_level, c.voice.status().level), (1, 1), 'voice/level, live')
            window.show_microphones([hanami.audio.Output('{m}', 'Wireless Mic Rx')], ('', ''))
            seq = c.voice.status().seq
            window.voice_mic.setCurrentIndex(1)
            self.assertEqual(c.settings.voice_mic, ('{m}', 'Wireless Mic Rx'), 'voice/mic')
            self.assertEqual((c.voice.status().mic_id, c.voice.status().seq), ('{m}', seq + 2))
            self.assertTrue(_wait(lambda: c.voice.status().mic_name == 'Mic {m}'), 'the engine took it')
            window.voice_on.click()
            self.assertFalse(c.settings.voice_on)
            self.assertFalse(c.voice.alive())
            self.assertEqual(c.voice.status().state, hanami.voice.STOPPED)
            self.assertFalse(c._voice_watch.isActive())

    def test_on_at_start_it_starts_once_hanami_is_up(self):
        from unittest import mock
        self.controller.hotkeys.clear()
        self.controller._server.close()
        settings = hanami.Settings()
        settings.voice_on, settings.voice_level = True, 2
        settings.set_voice_mic('{x}', 'Wireless Mic Rx')
        settings.sync()
        engine = hanami.voice.Engine(command=self.FAKE, memory=self.controller.voice.memory)
        with mock.patch.object(hanami.voice, 'Engine', lambda: engine), mock.patch.object(hanami, 'VOICE_AFTER', 200):
            controller = hanami.Controller(startup=True)
        try:
            self.assertFalse(engine.alive(), 'not at once')
            self.assertTrue(_wait(engine.alive, 5))
            self.assertTrue(_wait(lambda: engine.status().state == hanami.voice.RUNNING))
            self.assertEqual((engine.status().level, engine.status().mic_id), (2, '{x}'))
            with mock.patch.object(hanami.QApplication, 'quit'):
                controller.quit()
            self.assertFalse(engine.alive(), 'stopped as Hanami quits')
            self.assertEqual(engine.status().state, hanami.voice.STOPPED)
            self.assertEqual(controller.voice.watch(), '')
            controller._watch_voice()
            self.assertFalse(engine.alive(), 'never started again while Hanami quits')
        finally:
            engine.stop(wait=1)
            controller.hotkeys.clear()
            controller._server.close()

    def test_a_game_changes_nothing(self):
        c = self.controller
        c.settings.voice_on = True
        c._voice_start()
        self.assertTrue(c.voice.alive())
        c._game_changed(True)
        c._watch_voice()
        self.assertTrue(c.voice.alive())
        c._game_changed(False)

    def test_vb_cable_setup(self):
        from unittest import mock
        c = self.controller
        answers = []
        with mock.patch.object(hanami.voice, 'run_setup', lambda action: answers.pop(0)), \
                mock.patch.object(hanami.voice, 'cable_installed', lambda: False), \
                mock.patch.object(hanami.voice, 'cable_bundled', lambda folder=None: True), \
                mock.patch.object(hanami.voice, 'microphones', lambda: []):
            c.show_settings('Noise suppression')
            window = c.settings_window
            self.assertTrue(_wait(lambda: window.cable_status.text() == 'VB-CABLE is not installed.'))
            self.assertTrue(_wait(lambda: window.voice_status.text() == 'VB-CABLE is not installed.'))
            self.assertFalse(window.voice_on.isEnabled(), 'nothing to send it to')
            answers.append('')                                      # Windows' question refused
            window.cable_install.click()
            self.assertTrue(_wait(lambda: not c._cable_busy))
            self.assertEqual(c.settings.cable_pending, '')
            self.assertTrue(_wait(lambda: window.cable_status.text() == 'VB-CABLE is not installed.'))
            answers.append('The VB-CABLE setup failed (code 3).')
            window.cable_install.click()
            self.assertTrue(_wait(lambda: not window.cable_problem.isHidden()))
            self.assertEqual(window.cable_problem.text(), 'The VB-CABLE setup failed (code 3).')
            answers.append(hanami.voice.RESTART_INSTALL)
            window.cable_install.click()
            self.assertTrue(_wait(lambda: window.cable_status.text() == hanami.voice.RESTART_INSTALL))
            self.assertEqual(c.settings.cable_pending, 'install', 'kept until Windows restarts')
            self.assertTrue(window.cable_install.isHidden() and window.cable_remove.isHidden())
            self.assertIn(('Hanami', hanami.voice.RESTART_INSTALL), self.told)

    def test_removing_vb_cable_turns_it_off(self):
        from unittest import mock
        c = self.controller
        c.settings.voice_on = True
        c._voice_start()
        with mock.patch.object(hanami.voice, 'run_setup', lambda action: hanami.voice.RESTART_REMOVE), \
                mock.patch.object(hanami.voice, 'cable_installed', lambda: True), \
                mock.patch.object(hanami.voice, 'cable_bundled', lambda folder=None: True), \
                mock.patch.object(hanami.voice, 'microphones', lambda: []):
            c.show_settings('Noise suppression')
            window = c.settings_window
            self.assertTrue(_wait(lambda: not window.cable_remove.isHidden()))
            window.cable_remove.click()
            self.assertFalse(c.settings.voice_on)
            self.assertFalse(c.voice.alive())
            self.assertFalse(window.voice_on.isChecked())
            self.assertTrue(_wait(lambda: window.cable_status.text() == hanami.voice.RESTART_REMOVE))


if __name__ == '__main__':
    result = unittest.main(verbosity=2, exit=False).result
    hanami.theme.leave(0 if result.wasSuccessful() else 1)
