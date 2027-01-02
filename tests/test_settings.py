r"""Hanami's settings for starting up, and the apps that start with it - offscreen.

    %LOCALAPPDATA%\HanamiBuild\venv\Scripts\python.exe tests\test_settings.py

Hanami runs here under names of its own (its settings file, its local socket,
its tray link), never the real ones, and starts no app: what it would start is
written down instead.
"""

import json
import os
import sys
import tempfile
import threading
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
from PySide6.QtWidgets import QApplication, QLabel, QSlider  # noqa: E402

qt = QApplication.instance() or QApplication([])

from hanami import app as hanami  # noqa: E402
from hanami.ui.settings import SettingsWindow  # noqa: E402

# The sign-in switch, stood in for: the real one makes and asks about this PC's own sign-in task
# (schtasks, through subprocess, which some tests stand in for too).
SIGN_IN = {'on': False}
STARTS_WITH_WINDOWS = hanami.win32.starts_with_windows    # the real one, for the test of a failed asking
hanami.win32.starts_with_windows = lambda: SIGN_IN['on']
hanami.win32.set_start_with_windows = lambda on: SIGN_IN.update(on=on)
hanami.win32.refresh_start_with_windows = lambda: None

# The noise suppression module: none where Hanami looks for this PC's build of it (Documents\HanamiVoice\
# dist), so a test sees it installed only where it says. VB-CABLE's helper stood in for in every test:
# it would run as administrator (run_helper) or rename the real devices (rename_cable); a test that
# needs an answer stands in its own.
import dataclasses  # noqa: E402
_voice_module = dataclasses.replace(hanami.catalog.VOICE, dev_build=WORK / 'no-module' / 'HanamiVoice.exe')
hanami.catalog.VOICE = _voice_module
hanami.catalog.MODULES = (_voice_module,)
hanami.catalog.MODULE_BY_NAME[_voice_module.name] = _voice_module
hanami.voice.run_helper = lambda action, exe=None: hanami.voice.NOT_STARTED
hanami.voice.rename_cable = lambda exe=None: hanami.voice.NOT_STARTED


class StartupWorkTests(unittest.TestCase):
    """The launcher's startup decisions, without a real tray, process scan or app launch."""

    def setUp(self):
        from unittest import mock
        from PySide6.QtCore import QObject
        from hanami.host import TrayHost
        self.c = hanami.Controller.__new__(hanami.Controller)
        QObject.__init__(self.c)
        self.c._running, self.c._starting = set(), {}
        self.c._update_window = mock.Mock()
        self.c._update_sound = mock.Mock()
        self.c._refresh_soon = mock.Mock()
        self.c.window = None
        self.c.host = TrayHost.__new__(TrayHost)
        QObject.__init__(self.c.host)
        self.c.host.members, self.c.host._names = {}, {}
        self.c.settings = mock.Mock(start_with=['Grabbit', 'Keytap'])
        self.c.settings.exe.return_value = Path(sys.executable)

    def test_sign_in_scans_once_and_skips_what_runs(self):
        from unittest import mock
        c = self.c
        c.settings.start_with += ['Dockline']
        c.host.members['Dockline'] = object()
        c.open_app = mock.Mock()
        with mock.patch.object(hanami.win32, 'running_programs', return_value=set()) as scan, \
                mock.patch.object(hanami.QTimer, 'singleShot') as schedule:
            c._startup_apps(startup=True, restarted=False)
            schedule.assert_called_once_with(0, c._start_chosen)
            scan.assert_not_called()
            schedule.call_args.args[1]()
            scan.assert_called_once_with()
        self.assertEqual(c.open_app.call_args_list,
                         [mock.call('Grabbit', startup=True), mock.call('Keytap', startup=True)])

    def test_manual_open_waits_and_update_restarts_only_refresh(self):
        from unittest import mock
        for startup, restarted in ((False, False), (True, True), (False, True)):
            with self.subTest(startup=startup, restarted=restarted), mock.patch.object(hanami, 'DEV', False), \
                    mock.patch.object(hanami.QTimer, 'singleShot') as schedule, \
                    mock.patch.object(self.c, '_refresh') as refresh:
                self.c._startup_apps(startup, restarted)
                refresh.assert_called_once_with()
                if restarted:
                    schedule.assert_not_called()
                else:
                    schedule.assert_called_once_with(2500, self.c._start_chosen)
        self.c.settings.start_with = []             # none chosen: at sign-in it still looks at what runs
        for startup in (False, True):
            with mock.patch.object(hanami, 'DEV', False), mock.patch.object(self.c, '_refresh') as refresh, \
                    mock.patch.object(hanami.QTimer, 'singleShot') as schedule:
                self.c._startup_apps(startup, False)
                for call in schedule.call_args_list:
                    call.args[1]()
                refresh.assert_called_once_with()

    def test_each_launch_and_quit_is_looked_at_a_moment_later(self):
        # Not together at the first one's moment: an app quit 1.4 s after another opened has not gone yet.
        from unittest import mock
        c = self.c
        with mock.patch.object(hanami, 'QProcess') as process, \
                mock.patch.object(hanami.QTimer, 'singleShot') as schedule:
            process.return_value.startDetached.return_value = True
            c.open_app('Grabbit')
            c.quit_app('Keytap')
        self.assertEqual([call.args[0] for call in schedule.call_args_list].count(1500), 2)

    def test_speeds_only_update_the_tooltip_and_items_only_update_the_menu(self):
        from unittest import mock
        host = self.c.host
        socket = mock.Mock()
        changed, menu = mock.Mock(), mock.Mock()
        host.changed.connect(changed)
        host.menu_changed.connect(menu)
        host._handle(socket, {'t': 'hello', 'app': 'Grabbit'})
        changed.assert_called_once_with()
        for speed in range(60):
            host._handle(socket, {'t': 'menu', 'items': [{'id': 'pause', 'text': 'Pause'}],
                                  'tooltip': f'Grabbit {speed} MB/s'})
        menu.assert_called_once_with()
        self.assertEqual(host.members['Grabbit'].tooltip, 'Grabbit 59 MB/s')
        host._handle(socket, {'t': 'menu', 'items': [{'id': 'resume', 'text': 'Resume'}]})
        host._handle(socket, {'t': 'menu', 'items': []})
        self.assertEqual(menu.call_count, 3)
        changed.assert_called_once_with()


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
                self.assertEqual(asked, [['--startup'], ['--startup'], ['--no-window']], f'all three, answered {answer!r}')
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


def _until(check, seconds=5.0) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and not check():
        qt.processEvents()
        time.sleep(0.005)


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
        show = self.controller.toasts.show

        def shown(title, detail='', **more):
            self.told.append((title, detail))
            return show(title, detail, **more)
        self.controller.toasts.show = shown

    def settle_sound(self) -> None:
        """Until what was asked of the sound's own thread is done, and answered here."""
        until = time.monotonic() + 3
        while not self.controller._sound.idle() and time.monotonic() < until:
            qt.processEvents()
            time.sleep(0.005)
        self.assertTrue(self.controller._sound.idle(), "the sound's thread answered")

    def tearDown(self):
        import winreg
        # Each test starts a controller in the same Qt event loop. Retire its
        # panel and polling timers before the next test installs its stand-ins.
        self.controller.panel.set_edge('')
        for timer in self.controller.findChildren(QTimer):
            timer.stop()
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


class SignInTests(_Controlled):
    """Start with Windows, asked of the stand-in on its own thread."""

    def setUp(self):
        from unittest import mock
        self.asked, self.sets, self.on, self.refuses = [], [], True, False

        def starts():
            self.asked.append(threading.current_thread().name)
            return self.on

        def set_it(on):
            time.sleep(0.05)
            self.sets.append(on)
            if self.refuses:
                raise OSError('refused')
            self.on = on
        for patch in (mock.patch.object(hanami.win32, 'starts_with_windows', starts),
                      mock.patch.object(hanami.win32, 'set_start_with_windows', set_it)):
            patch.start()
            self.addCleanup(patch.stop)
        super().setUp()
        self.work = self.controller._sign_in_work
        _until(self.work.idle)

    def test_asked_once_on_its_own_thread_and_opening_asks_nothing(self):
        self.assertEqual(self.asked, ['hanami-sign-in'])
        self.controller.show_settings()
        self.controller.show_settings()
        window = self.controller.settings_window
        self.assertTrue(window.startup.isChecked() and window.startup.isEnabled())
        self.assertEqual(len(self.asked), 1)

    def test_the_switch_waits_until_the_answer_is_in(self):
        self.controller._sign_in = None
        self.controller.show_settings()
        window = self.controller.settings_window
        self.assertFalse(window.startup.isEnabled())
        window.start_with['Dropshift'].toggle()             # an app's tick turns nothing off
        _until(self.work.idle)
        self.assertEqual(self.sets, [])
        self.assertTrue(window.startup.isEnabled() and window.startup.isChecked())
        self.controller.settings.start_with = []

    def test_switched_quickly_it_is_done_in_order(self):
        self.controller.show_settings()
        switch = self.controller.settings_window.startup
        for _ in range(3):
            switch.toggle()
        _until(self.work.idle)
        self.assertEqual(self.sets, [False, True, False])
        self.assertFalse(switch.isChecked())

    def test_one_that_fails_leaves_the_switch_showing_how_it_is(self):
        self.controller.show_settings()
        switch = self.controller.settings_window.startup
        self.refuses = True
        switch.toggle()
        _until(self.work.idle)
        self.assertEqual(self.sets, [False])
        self.assertTrue(switch.isChecked())


    def test_an_asking_that_fails_is_unknown_and_asked_again(self):
        import subprocess
        from unittest import mock
        from hanami import suitestart
        answers = [subprocess.TimeoutExpired('schtasks', 20)]

        def schtasks(*args):
            answer = answers[0]
            if isinstance(answer, Exception):
                raise answer
            return subprocess.CompletedProcess(args, answer, '', '')
        with mock.patch.object(hanami.win32, 'starts_with_windows', STARTS_WITH_WINDOWS), \
                mock.patch.object(suitestart, 'run_entry', lambda app: None), \
                mock.patch.object(suitestart, '_schtasks', schtasks):
            self.controller._ask_sign_in()                  # as at start
            _until(self.work.idle)
            self.assertIsNone(self.controller._sign_in)
            self.controller.show_settings()                 # asks again, and fails again
            switch = self.controller.settings_window.startup
            _until(self.work.idle)
            self.assertFalse(switch.isEnabled())
            answers[0] = 1                                  # no task: a plain off
            self.controller.show_settings()
            _until(self.work.idle)
            self.assertTrue(switch.isEnabled())
            self.assertFalse(switch.isChecked())
            answers[0] = OSError('no schtasks')             # and the asking after a switching
            switch.toggle()
            _until(self.work.idle)
            self.assertIsNone(self.controller._sign_in)
            self.assertFalse(switch.isEnabled())

    def test_quitting_waits_for_a_switching_and_nothing_else(self):
        from unittest import mock
        self.controller.show_settings()
        release = threading.Event()
        self.addCleanup(release.set)
        with mock.patch.object(hanami.QApplication, 'quit', lambda: None):
            self.work.do(lambda: release.wait(20))          # a slow asking, nothing switched
            started = time.monotonic()
            self.controller.quit()
            self.assertLess(time.monotonic() - started, 2)
            release.set()
            _until(self.work.idle)
            self.controller.settings_window.startup.toggle()
            self.controller.quit()
            self.assertEqual(self.sets, [False])


class FailedUpdateTests(_Controlled):
    """An app's update that didn't go in isn't tried again by itself at once."""

    def setUp(self):
        super().setUp()
        from unittest import mock
        from hanami import releases
        self.releases = releases
        self.tried = []

        def install(name):
            self.tried.append(name)
            self.controller.jobs[name] = hanami._Job(name, 'update')
        for patch in (mock.patch.object(self.controller, 'install_app', install),
                      mock.patch.object(self.controller, 'update_available', lambda name: name == 'Keytap'),
                      mock.patch.object(self.controller, '_holding', lambda name: False),
                      mock.patch.object(self.controller, 'is_running', lambda name: False),
                      mock.patch.object(hanami.theme, 'quiet_now', lambda: False)):
            patch.start()
            self.addCleanup(patch.stop)
        self.controller.settings.set_updates(True, False, True)
        self.addCleanup(self.controller.settings._store.remove, 'updates/auto')
        self.release('1.0.1')

    def release(self, version):
        asset = self.releases.Asset('Keytap.zip', 1, '0' * 64, 'https://example.invalid/x.zip')
        self.controller.latest['Keytap'] = self.releases.Release('Keytap', version, '', '', asset)

    def attempt(self, result=None):
        self.tried.clear()
        self.controller._auto_update()
        if self.tried and result:
            self.controller._job_finished('Keytap', result)
        return self.tried

    def test_not_again_until_a_newer_one_or_a_day(self):
        self.assertEqual(self.attempt('The download failed.'), ['Keytap'])
        self.assertEqual(self.attempt(), [])
        self.release('1.0.2')
        self.assertEqual(self.attempt('The download failed.'), ['Keytap'])
        version, when = self.controller._update_failed['Keytap']
        self.controller._update_failed['Keytap'] = (version, when - hanami.RETRY_FAILED_AFTER - 1)
        self.assertEqual(self.attempt(), ['Keytap'])

    def test_cancelling_is_not_failing(self):
        self.assertEqual(self.attempt('Cancelled.'), ['Keytap'])
        self.assertEqual(self.attempt(), ['Keytap'])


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
        self.assertEqual(self.told, [('Clip.mp4', 'Finished'), ('Keytap', 'Locked')])
        self.controller._say('Hanami', 'Dropshift 0.2 is out.', icon)
        self.assertEqual(self.told[-1], ('Hanami', 'Dropshift 0.2 is out.'), 'and at once, after')

    def test_one_alone_is_told_as_it_was(self):
        self.game(True)
        self.controller._notified('Grabbit', 'Clip.mp4', 'Finished')
        self.game(False)
        self.assertEqual(self.told, [('Clip.mp4', 'Finished')])

    def test_a_click_on_an_apps_card_goes_back_to_the_app(self):
        from unittest import mock
        more = {'click': 'open-clip', 'button': 'Show in folder', 'error': True}
        with mock.patch.object(self.controller.host, 'click') as click:
            self.controller._notified('Grabbit', 'Clip.mp4', 'Finished', more)
            card = self.controller.toasts._toasts[-1]
            self.assertEqual((card.action[0], card.error), ('Show in folder', True))
            self.assertIsNotNone(card.logo)
            card.action[1]()
            card.clicked()
            self.assertEqual(click.call_args_list, [mock.call('Grabbit', 'open-clip')] * 2)

    def test_a_click_for_an_app_that_has_left_opens_it(self):
        from unittest import mock
        self.controller._notified('Grabbit', 'Clip.mp4', 'Finished', {'click': 'open-clip'})
        card = self.controller.toasts._toasts[-1]
        self.assertIsNone(card.action, 'no words for a button, so none')
        with mock.patch.object(self.controller, 'open_app') as opened:
            card.clicked()
            opened.assert_called_once_with('Grabbit')
            opened.reset_mock()
            self.controller._click_app('Grabbit', 'quit')           # it is gone already
            opened.assert_not_called()

    def test_there_is_no_games_page_nor_animations_switch(self):
        window = SettingsWindow([], False, (True, True, False))
        titles = [title for _, title in window.PAGES]
        self.assertNotIn('Games', titles)
        self.assertFalse(hasattr(window, 'game_quiet') or hasattr(window, 'download_buttons')
                         or hasattr(window, 'motion'))
        words = ' '.join(label.text() for label in window.findChildren(QLabel))
        self.assertNotIn('Animations', words)
        self.assertNotIn('Keep the suite quiet', words)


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

        def prepare(app, release, progress, cancel, have=None):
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
                mock.patch.object(hanami.installer, 'prepare', lambda app, release, progress, cancel, have=None: staged), \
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


class UpdateClosedAppsTests(_Controlled):
    """Settings' Update closed apps: a running app is never quit, replaced or started for it."""

    def setUp(self):
        super().setUp()
        import dataclasses
        from unittest import mock
        from hanami import releases
        self.built = WORK / 'closed' / 'Keytap' / 'Keytap.exe'
        self.built.parent.mkdir(parents=True, exist_ok=True)
        self.built.touch()
        self.staged = WORK / 'closed-new' / 'Keytap.new'
        self.staged.mkdir(parents=True, exist_ok=True)
        self.programs, self.placed, self.clicked, self.opened, self.thrown = set(), [], [], [], []
        self.while_preparing = lambda: None
        asset = releases.Asset('Keytap-9.0.0-win64.zip', 1, '0' * 64, 'https://example.invalid/k.zip')
        self.controller.latest['Keytap'] = releases.Release('Keytap', '9.0.0', '', '', asset)
        self.controller._checked_wall = time.time()
        entry = hanami.catalog.BY_NAME['Keytap']

        def prepare(app, release, progress, cancel, have=None):
            self.while_preparing()
            return self.staged
        c = self.controller
        for patch in (
                mock.patch.object(hanami.Settings, 'exe', lambda s, name: self.built if name == 'Keytap' else None),
                mock.patch.dict(hanami.catalog.BY_NAME, {'Keytap': dataclasses.replace(entry, dev_build=self.built)}),
                mock.patch.object(hanami.win32, 'running_programs', lambda: set(self.programs)),
                mock.patch.object(c, 'version_of', lambda name, exe: '1.0.0'),
                mock.patch.object(c, '_read_version', lambda name, exe: '1.0.0'),
                mock.patch.object(c, 'open_app', lambda name, startup=False: self.opened.append(name)),
                mock.patch.object(c.host, 'click', lambda name, item: self.clicked.append((name, item))),
                mock.patch.object(hanami.installer, 'prepare', prepare),
                mock.patch.object(hanami.installer, 'throw_away', self.thrown.append),
                mock.patch.object(hanami.installer, 'finish',
                                  lambda app, staged, previous, home=None: self.placed.append(home) or ['Keytap.exe'])):
            patch.start()
            self.addCleanup(patch.stop)
        # The controller's initial process snapshot predates the test's stand-ins.
        # Do not inherit a real, running Keytap from the desktop.
        c._refresh(sound=False)

    def start_it(self):
        self.programs.add(os.path.normcase(str(self.built)))

    def update(self):
        self.controller._update_closed_apps()
        _until(lambda: not self.controller.jobs)
        self.assertEqual(self.controller.jobs, {})

    def test_a_closed_app_is_updated_and_stays_closed(self):
        self.update()
        self.assertEqual(self.placed, [self.built.parent])
        self.assertEqual((self.clicked, self.opened), ([], []))

    def test_an_app_opened_since_the_last_look_is_left_alone(self):
        self.assertEqual(self.controller._update_statuses(self.controller._available_updates()), {'Keytap': ''})
        self.start_it()
        self.update()
        self.assertEqual((self.placed, self.clicked, self.opened), ([], [], []))
        self.assertEqual(self.controller._update_statuses(self.controller._available_updates()), {'Keytap': 'Running'})

    def test_an_app_opened_during_the_download_is_left_alone(self):
        self.while_preparing = self.start_it
        self.update()
        self.assertEqual((self.placed, self.clicked, self.opened), ([], [], []))
        self.assertEqual(self.thrown, [self.staged], 'the new version is not left behind')
        self.assertFalse(self.controller.problems.get('Keytap'), 'and it is no failure')

    def test_an_app_opened_just_before_the_swap_is_left_alone(self):
        from unittest import mock
        self.while_preparing = self.start_it
        with mock.patch.object(self.controller, '_still_wanted', lambda job: True):
            self.update()
        self.assertEqual((self.placed, self.clicked, self.opened), ([], [], []))

    def test_nothing_is_started_for_an_app_that_is_starting_or_failed_its_check(self):
        c = self.controller
        c._starting['Keytap'] = time.monotonic() + 60
        self.update()
        c._starting.clear()
        c._check_failures = {'Keytap'}
        self.update()
        self.assertEqual(self.placed, [])

    def test_the_page_lists_it_and_review_comes_back(self):
        c = self.controller
        c.show_settings('Updates')
        self.addCleanup(c.window.close)
        s = c.settings_window
        row, label = s.update_rows['Keytap']
        self.assertTrue(row.isVisible() and s.update_apps.isVisible())
        self.assertEqual(label.text(), 'Keytap  9.0.0')
        self.start_it()
        c._refresh(sound=False)
        self.assertEqual(label.text(), 'Keytap  9.0.0  \u00b7  Running')
        self.assertFalse(s.update_apps.isVisible())
        s.review_update.emit('Keytap')
        self.assertIs(c.window.pages.currentWidget(), c.manager)
        self.assertEqual(c.manager.controls['update'].property('role'), 'primary')
        self.assertNotEqual(c.manager.controls['open'].property('role'), 'primary')
        c.window.go_back()
        self.assertIs(c.window.pages.currentWidget(), s)
        c.window.go_back()
        self.assertIs(c.window.pages.currentWidget(), c.window.home)


class AppManagementTests(_Controlled):
    def test_pins_survive_reordering_and_an_intentionally_empty_home(self):
        from hanami.ui.launcher import LauncherWindow
        window = LauncherWindow()
        self.addCleanup(window.close)
        settings = self.controller.settings
        self.addCleanup(settings._store.remove, 'launcher/favorites')
        window.home.pins_changed.connect(settings.set_home_pins)
        window._refresh_views()
        self.assertTrue(window.home.discover)
        window.home.pin('Grabbit')
        self.assertEqual(settings.home_pins, ['Grabbit'])
        window.home.pin('Keytap')
        window.home.move_pin('Keytap', 'Grabbit')
        self.assertEqual(settings.home_pins, ['Keytap', 'Grabbit'])
        window.home.pin('Keytap')
        window.home.pin('Grabbit')
        self.assertEqual(settings.home_pins, [])
        self.assertFalse(window.home.discover)

    def test_library_keeps_the_filter_and_query_after_app_details(self):
        from hanami.ui.launcher import LauncherWindow
        from hanami.ui.management import AppManager
        window = LauncherWindow()
        self.addCleanup(window.close)
        window.cards['Grabbit'].show_state(hanami.CardState(exe=Path(sys.executable), update=True))
        window.library('Updates')
        window.search.setText('GRAB')
        self.assertEqual(window._arranged, ['Grabbit'])
        window.show_detail(AppManager(window))
        window.go_back()
        self.assertEqual(window.category, 'Updates')
        self.assertEqual(window.search.text(), 'GRAB')
        self.assertEqual(window._arranged, ['Grabbit'])
        window.library('Available')
        self.assertNotIn('Grabbit', window._arranged)
        window.go_back()
        self.assertIs(window.pages.currentWidget(), window.home)
        self.assertEqual(window.search.text(), '')


    def test_all_apps_and_installation_owners(self):
        from hanami.ui.management import AppManager
        window = AppManager(None)
        self.addCleanup(window.close)
        for app in hanami.catalog.SUITE:
            window.choose(app.name)
            self.assertEqual(window.name, app.name)
            for source in ('', 'external', 'setup', 'hanami', 'build'):
                state = hanami.CardState(exe=Path(sys.executable) if source else None, latest='1.0.0',
                                         version='1.0.0' if source else '', installed=source == 'hanami')
                window.present(state, source=source, startup=False, checking=False, failed=False,
                               notes='**[Download Setup](https://example.invalid)**\n\n- Better controls.',
                               history=[])
                buttons = window.controls
                self.assertEqual(buttons['open'].text(), 'Start' if source else 'Install')
                self.assertEqual(buttons['repair'].isVisibleTo(window), source in ('setup', 'hanami'))
                self.assertEqual(buttons['windows'].isVisibleTo(window), source == 'setup')
                self.assertEqual(buttons['remove'].isVisibleTo(window), source == 'hanami')
                self.assertEqual(window.notes.text(), '- Better controls.')
                self.assertTrue(window.recent.isHidden())

    def test_repair_requires_the_same_release_and_confirmation(self):
        from unittest import mock
        c = self.controller
        state = hanami.CardState(exe=Path(sys.executable), version='2.0.0', installed=True, latest='2.0.0')
        with mock.patch.object(c, 'card_state', return_value=state), mock.patch.object(c, 'install_app') as install, \
                mock.patch.object(hanami, 'ask_first', return_value=False) as question:
            c._manage_action('Grabbit', 'repair')
            install.assert_not_called()
            question.return_value = True
            c._manage_action('Grabbit', 'repair')
            install.assert_called_once_with('Grabbit', repair=True)
            install.reset_mock()
            c._check_failures.add('Grabbit')
            c._manage_action('Grabbit', 'repair')
            install.assert_not_called()
            c._check_failures.clear()
            question.side_effect = lambda *a: c.jobs.__setitem__('Grabbit', object()) or True
            c._manage_action('Grabbit', 'repair')
            install.assert_not_called()                             # a job began while it asked
            c.jobs.clear()

    def test_uninstall_asks_first(self):
        from unittest import mock
        c = self.controller
        with mock.patch.object(c.settings, 'installed', return_value=True), \
                mock.patch.object(c, '_when_quit') as go, \
                mock.patch.object(hanami, 'ask_first', return_value=False) as question:
            c.uninstall_app('Grabbit')
            go.assert_not_called()
            self.assertEqual(question.call_args.args[1:], ('Uninstall Grabbit?',
                                                           'Its settings and saved files are kept.', 'Uninstall'))
            question.return_value = True
            c.uninstall_app('Grabbit')
            go.assert_called_once()
            c.jobs.clear()
            go.reset_mock()
            begun = object()
            question.side_effect = lambda *a: c.jobs.__setitem__('Grabbit', begun) or True
            c.uninstall_app('Grabbit')
            go.assert_not_called()                                  # one began while it asked
            self.assertIs(c.jobs.pop('Grabbit'), begun)

    def test_locating_a_second_copy_keeps_the_original_record_separate(self):
        from unittest import mock
        settings = self.controller.settings
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'Keytap.exe'
            program.touch()
            with mock.patch.object(hanami.catalog, 'installed_exe', return_value=program):
                try:
                    settings.set_installed('Keytap', '1.0.0', ['Keytap.exe'])
                    settings.set_exe('Keytap', sys.executable)
                    self.assertIsNone(settings.installed('Keytap'))
                    settings.set_exe('Keytap', '')
                    self.assertEqual(settings.installed('Keytap')['version'], '1.0.0')
                finally:
                    settings.set_installed('Keytap', None)
                    settings.set_exe('Keytap', '')

    def test_startup_choices_and_local_history(self):
        c = self.controller
        before = c.settings.start_with
        self.addCleanup(setattr, c.settings, 'start_with', before)
        c.settings.start_with = ['Keytap']
        c._manage_startup('Grabbit', True)
        self.assertEqual(set(c.settings.start_with), {'Keytap', 'Grabbit'})
        c._manage_startup('Grabbit', False)
        self.assertEqual(c.settings.start_with, ['Keytap'])
        for i in range(7):
            c.settings.record_activity('Grabbit', f'Updated to 1.0.{i}')
        history = c.settings.activity('Grabbit')
        self.assertEqual(len(history), 5)
        self.assertTrue(history[0].endswith('1.0.6'))
        self.assertTrue(history[-1].endswith('1.0.2'))


class FirstUseTests(_Controlled):
    def test_icons_before_install_and_after_resize(self):
        from hanami.ui import launcher
        from unittest.mock import patch
        launcher.catalog_icon.cache_clear()
        images = []
        with patch.object(launcher, 'placeholder_icon', side_effect=AssertionError('missing artwork')):
            for app in hanami.catalog.SUITE:
                card = launcher.AppCard(app)
                card.show_state(launcher.CardState())
                image = card.icon.pixmap().toImage()
                self.assertFalse(image.isNull())
                self.assertNotIn(image, images)
                images.append(image)
                card.set_tier(launcher.ICONS)
                self.assertEqual(card.open.accessibleName(), 'Install')
                self.assertEqual(card.icon.pixmap().width(), round(card.icon.width() * card.devicePixelRatioF()))
                self.assertEqual(launcher.catalog_icon(app.name, 48, 2).width(), 96)
                self.assertFalse(self.controller._menu_icon(app.name, None).isNull())
                self.assertFalse(self.controller._panel_icon(app.name, WORK / 'missing.exe').isNull())
                card.close()

    def test_failed_checks_offer_retry_then_clear(self):
        from unittest.mock import Mock, patch
        from hanami.ui.launcher import LauncherWindow
        c = self.controller
        c.window = LauncherWindow()
        c.settings_window = Mock()
        try:
            with patch.object(c, '_auto_update'), patch.object(c, '_show_voice_module'):
                c._releases_checked({'Hanami': 'Offline'})
                self.assertFalse(c._just_found_nothing())
                self.assertIn('Try again', c.window.foot.text())
                self.assertIn('incomplete', c.settings_window.show_checked.call_args.args[0])
                asset = hanami.releases.Asset('Hanami-Setup.exe', 100, '0' * 64, '')
                c._releases_checked({'Hanami': hanami.releases.Release('Hanami', hanami.__version__, '', '', asset)})
                self.assertIn('up to date', c.window.foot.text())
        finally:
            c.window.close()
            c.settings_window = None

    def test_outage_is_reported_once_and_keeps_install_errors(self):
        from unittest.mock import patch
        c = self.controller
        c.problems['Keytap'] = 'Installation failed.'
        with patch.object(c, '_auto_update'), patch.object(c.settings, 'exe', return_value=None):
            c._releases_checked({a.name: 'Offline' for a in hanami.catalog.SUITE})
            self.assertEqual(c.card_state('Keytap').problem, 'Installation failed.')
            self.assertEqual(c.card_state('Keyglow').problem, '')
            asset = hanami.releases.Asset('Setup.exe', 100, '0' * 64, '')
            result = hanami.releases.Release('Keytap', '1.0.0', '', '', asset)
            c._releases_checked({'Keytap': result, 'Keyglow': 'Download unavailable.'})
            self.assertEqual(c.card_state('Keytap').problem, 'Installation failed.')
            self.assertEqual(c.card_state('Keyglow').problem, 'Download unavailable.')

    def test_registered_setup_can_update_without_claiming_other_copies(self):
        import winreg
        from unittest.mock import patch, MagicMock
        c = self.controller
        for app in hanami.catalog.SUITE:
            exe = hanami.catalog.installed_exe(app)
            with patch.object(c.settings, 'exe', return_value=exe), \
                    patch.object(c.settings, 'installed', return_value=None), \
                    patch.object(c, 'version_of', return_value='1.0.0'), \
                    patch.object(winreg, 'OpenKey', return_value=MagicMock()) as opened, \
                    patch.object(winreg, 'QueryValueEx', return_value=(str(exe.parent) + '\\', winreg.REG_SZ)) as read:
                asset = hanami.releases.Asset('Setup.exe', 100, '0' * 64, '')
                c.latest[app.name] = hanami.releases.Release(app.name, '2.0.0', '', '', asset)
                self.assertTrue(c.update_available(app.name))
                self.assertEqual(c.built_here(app.name), exe.parent)
                self.assertTrue(opened.call_args.args[1].endswith('\\blossqt.' + exe.stem + '_is1'))
                read.return_value = (str(WORK), winreg.REG_SZ)
                self.assertFalse(c.update_available(app.name))
                read.side_effect = FileNotFoundError
                self.assertIsNone(c.built_here(app.name))


class KeyglowCatalogTests(_Controlled):
    """Keyglow remains available before installation and after removal."""

    def test_keyglow_is_always_available(self):
        from unittest import mock
        from hanami.ui.launcher import LauncherWindow
        from hanami.ui.settings import SettingsWindow
        self.assertFalse(hanami.catalog.BY_NAME['Keyglow'].only_once_installed)
        here = {'Grabbit': Path(sys.executable)}
        with mock.patch.object(hanami.Settings, 'exe', lambda s, name: here.get(name)):
            self.assertTrue(self.controller.listed('Keyglow'))
            self.assertTrue(self.controller.listed('Keytap'), 'the others are, installed or not')
            self.controller.window = LauncherWindow()
            self.controller._update_window()
            cards = self.controller.window.cards
            self.assertFalse(cards['Keyglow'].isHidden())
            self.assertFalse(cards['Homework Hub'].isHidden())
            grid = self.controller.window.grid
            self.assertEqual(grid.getItemPosition(grid.indexOf(cards['Homework Hub']))[:2], (1, 1))
            window = SettingsWindow([], False, (True, True, False),
                                    apps=[a.name for a in hanami.catalog.SUITE if self.controller.listed(a.name)])
            self.assertIn('Keyglow', window.start_with)
            self.assertIn('Keyglow', window.panel_app_checks)
            self.assertIn('Keytap', window.start_with)
            window.close()

            here['Keyglow'] = Path(sys.executable)          # installed, or built here
            self.assertTrue(self.controller.listed('Keyglow'))
            self.controller._update_window()
            self.assertFalse(cards['Keyglow'].isHidden())
            self.assertEqual(grid.getItemPosition(grid.indexOf(cards['Keyglow']))[:2], (2, 0))
            del here['Keyglow']
            self.controller._update_window()
            self.assertFalse(cards['Keyglow'].isHidden())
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
        self.assertNotIn('Homework Hub', installed)
        self.assertIn('Grabbit', installed, 'its own updater only runs while it is open')
        self.assertEqual([n for n in installed if n in names], [n for n in names if n != 'Homework Hub'])
        self.assertIn('HanamiVoice', installed, 'the noise suppression module, updated as Hanami is')

    def test_grabbit_closing_to_update_itself_is_left_alone(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        grabbit = hanami.catalog.BY_NAME['Grabbit']
        with tempfile.TemporaryDirectory() as folder:
            home, new = Path(folder) / 'Grabbit', Path(folder) / 'Grabbit.update'
            with mock.patch.object(self.controller, 'built_here', lambda name: home):
                self.assertFalse(self.controller._updating_itself(grabbit))
                new.mkdir()
                self.assertTrue(self.controller._updating_itself(grabbit))
                os.utime(new, (time.time() - 7200,) * 2)
                self.assertFalse(self.controller._updating_itself(grabbit), 'left behind by an update that failed')
                self.assertFalse(self.controller._updating_itself(hanami.catalog.BY_NAME['Keyglow']))

    def prepared(self, unasked=True, holding=False, exe=True, have='1.0.0', new=False):
        """Whether an update goes on (to _when_quit) once downloaded; if not, it is thrown away."""
        from types import SimpleNamespace as Space
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder) / 'Grabbit'
            home.mkdir()
            if exe:
                (home / 'Grabbit.exe').write_bytes(b'')
            if new:
                (Path(folder) / 'Grabbit.update').mkdir()
            job = self.controller.jobs['Grabbit'] = hanami._Job('Grabbit', 'update')
            job.unasked, job.home, job.release = unasked, home, Space(version='1.1.0')
            with mock.patch.object(self.controller, '_holding', lambda name: holding), \
                    mock.patch.object(self.controller, '_read_version', lambda name, exe: have), \
                    mock.patch.object(self.controller, '_when_quit') as quits, \
                    mock.patch.object(hanami.installer, 'throw_away') as thrown:
                self.controller._job_prepared('Grabbit', Path(folder) / 'staged')
            self.assertEqual((thrown.called, 'Grabbit' in self.controller.jobs), (not quits.called, quits.called))
            self.controller.jobs.pop('Grabbit', None)
            return quits.called

    def test_an_app_opened_while_its_update_downloads_is_not_closed_for_it(self):
        self.assertTrue(self.prepared())
        self.assertFalse(self.prepared(holding=True))
        self.assertTrue(self.prepared(unasked=False, holding=True), 'asked for: closed for it, as before')

    def test_an_app_that_updated_itself_meanwhile_is_left_alone(self):
        self.assertFalse(self.prepared(new=True), 'about to swap its own new version in')
        self.assertFalse(self.prepared(exe=False), 'doing so: its folder is gone for a moment')
        self.assertFalse(self.prepared(have='1.1.0'))
        self.assertFalse(self.prepared(have='1.2.0'), 'never an older one over a newer')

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
        self.controller.settings._store.remove('updates')
        super().tearDown()

    def settle(self, until, seconds=5.0):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline and not until():
            qt.processEvents()
            time.sleep(0.02)

    def test_off_blocks_known_and_new_releases_but_keeps_the_hanami_choice(self):
        from unittest import mock
        c = self.controller
        module = hanami.catalog.VOICE.name
        c.latest[module] = hanami.releases.Release(module, '9.9.9', '', '', None)
        c.show_settings('Updates')
        window = c.settings_window
        self.addCleanup(window.close)
        with mock.patch.object(c, 'update_hanami') as update, mock.patch.object(c, 'install_app') as install, \
                mock.patch.object(c, 'update_available', lambda name: name == module):
            window.update_buttons['off'].click()
            self.assertFalse(c.settings.check_updates)
            self.assertTrue(c.settings.update_hanami)
            self.assertFalse(window.hanami_auto.isEnabled())
            self.assertFalse(c._checks.isActive())
            c._releases_checked({'Hanami': c.latest['Hanami']})  # a manual check or one already running
            c._game_changed(False)
            update.assert_not_called()
            install.assert_not_called()
            self.assertFalse(c._first_check.isActive(), 'the delayed startup check was cancelled')
            window.update_buttons['tell'].click()
            self.assertTrue(window.hanami_auto.isEnabled())
            update.assert_called_once_with(asked=False)
            install.assert_called_once_with(module)

    def test_off_pauses_a_downloaded_restart_until_requested(self):
        c = self.controller
        c.panel.show()
        self.addCleanup(c.panel.hide)
        c._auto_update()
        self.settle(lambda: c._staged_self is not None)
        self.assertTrue(c._hand_over_timer.isActive())
        c._updates_changed(False, False, False)
        c.panel.hide()
        c._try_hand_over()
        self.assertEqual(self.started, [])
        self.assertFalse(c._hand_over_timer.isActive())
        c.update_hanami()
        self.assertEqual(len(self.started), 1)
        self.assertEqual(self.prepared, ['9.9.9'])

    def test_turning_off_hanami_while_downloading_holds_the_restart(self):
        c = self.controller
        c._auto_update()
        c._hanami_updates_changed(False)
        self.settle(lambda: c._staged_self is not None or self.started)
        self.assertEqual(self.started, [])
        self.assertEqual(c._staged_self, self.staged)
        self.assertFalse(c._hand_over_timer.isActive())
        c._hanami_updates_changed(True)
        self.assertEqual(len(self.started), 1)
        self.assertEqual(self.prepared, ['9.9.9'])

    def test_off_cancels_only_automatic_jobs_before_placement(self):
        from unittest import mock
        c = self.controller
        module = hanami.catalog.VOICE.name
        with mock.patch.object(c, '_download'), mock.patch.object(c, 'hanami_update', return_value=None), \
                mock.patch.object(c, 'update_available', lambda name: name in (module, 'Keytap')), \
                mock.patch.object(c, 'is_running', return_value=False), mock.patch.object(c, '_holding', return_value=False):
            c._updates_changed(True, True, True)
            c.install_app('Grabbit')                              # explicitly requested
            placing = c.jobs['Keyglow'] = hanami._Job('Keyglow', 'update')
            placing.unasked, placing.phase = True, 'place'
            c._updates_changed(False, False, False)
            self.assertTrue(c.jobs[module].cancel.is_set())
            self.assertTrue(c.jobs['Keytap'].cancel.is_set())
            self.assertFalse(c.jobs['Grabbit'].cancel.is_set())
            self.assertFalse(placing.cancel.is_set())

    def test_turned_off_and_on_again_before_it_stopped_it_starts_over(self):
        from unittest import mock
        c = self.controller
        with mock.patch.object(c, '_download') as download, mock.patch.object(c, 'hanami_update', return_value=None), \
                mock.patch.object(c, 'update_available', lambda name: name == 'Keytap'), \
                mock.patch.object(c, 'is_running', return_value=False), mock.patch.object(c, '_holding', return_value=False):
            c._updates_changed(True, True, True)
            c._updates_changed(False, False, False)
            c._updates_changed(True, True, True)
            self.assertEqual(download.call_count, 1, 'the first is still stopping')
            c._job_finished('Keytap', 'Cancelled.')
            self.assertEqual(download.call_count, 2)
            c.cancel_install('Keytap')
            c._job_finished('Keytap', 'Cancelled.')
            self.assertEqual(download.call_count, 2, 'stopped by hand, it stays stopped')

    def test_module_follows_hanami_even_when_apps_are_notify_only(self):
        from unittest import mock
        c = self.controller
        module = hanami.catalog.VOICE.name
        with mock.patch.object(c, '_download'), mock.patch.object(c, 'hanami_update', return_value=None), \
                mock.patch.object(c, 'update_available', lambda name: name == module), \
                mock.patch.object(c, '_holding', return_value=True), mock.patch.object(c, '_when_quit') as wait:
            c._updates_changed(True, True, False)
            self.assertTrue(c._in_use(), 'a module download still holds up a restart')
            job = c.jobs[module]
            c._job_prepared(module, self.staged)
            wait.assert_called_once_with(job, c._place)
            with mock.patch.object(c, '_job_finished') as finish:
                c._hanami_updates_changed(False)
                finish.assert_called_once_with(module, 'Cancelled.')
                self.assertTrue(job.cancel.is_set())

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
            self.assertEqual(window.update_now.text(), 'Update Hanami to 9.9.9')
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
            launcher.library()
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
        self.covered = False
        self._patches = [mock.patch.object(panel, 'pointer', lambda: self.point),
                         mock.patch.object(hanami.win32, 'panel_covered', lambda *args: self.covered),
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

    def test_panel_keeps_drag_targets_without_a_drop_shortcut(self):
        self.assertFalse(hasattr(self.panel, 'drop'))
        self.assertTrue(self.panel.acceptDrops())
        self.assertTrue(self.panel.tab.acceptDrops())
        self.assertEqual(self.panel.hanami.toolTip(), 'Open Hanami')

    def test_fullscreen_interrupts_panel_animation_and_preview(self):
        from unittest import mock
        p = self.panel
        with mock.patch.object(self.panel_module.theme, 'motion_on', return_value=True):
            p.tab.clicked.emit()
            self.assertTrue(p.isVisible())
            p.preview_zone()
            self.assertTrue(p.preview.isVisible())
            self.full_screen = True
            p._tab_looked = 0
            p._look()
            p.preview_zone()
            self.assertFalse(any(w.isVisible() for w in (p, p.tab, p.preview)))
            self.assertFalse(p._leaving)
            self.assertIsNone(p._sliding)
            self.full_screen, self.covered = False, True  # focus moves to the other monitor
            p._look()
            self.assertFalse(p.tab.isVisible())
            self.covered = False
            p._look()
            self.assertTrue(p.tab.isVisible())

    def test_fullscreen_hides_an_existing_quick_drop_and_blocks_reopening(self):
        from unittest import mock
        from PySide6.QtCore import QEvent
        from hanami.ui import quickdrop
        p, controller = self.panel, self.controller
        args = p.tab, QEvent.DragEnter, (WORK / 'sample.png',), self.screen.center()
        with mock.patch.object(quickdrop, 'find_devices') as discover:
            self.assertTrue(controller._edge_drop(*args))
            picker = controller.quick_drop
            self.assertTrue(picker.isVisible())
            self.covered = True
            p._tab_looked = 0
            p._look()
            self.assertFalse(picker.isVisible())
            self.assertFalse(controller._edge_drop(*args))
            self.assertFalse(p.tab.isVisible())
            discover.assert_called_once()

    def test_fullscreen_releases_drag_state_when_mouse_up_goes_elsewhere(self):
        p = self.panel
        p.tab._press, p.tab._moving, p._tab_dragging = 10, True, True
        self.full_screen = True
        p._tab_looked = 0
        p._look()
        self.assertFalse(p._tab_dragging or p.tab._moving or p.tab._press)
        self.full_screen = False
        p._look()
        p.tab.clicked.emit()
        p.volume.show()
        p._fold_to(True, animate=False)
        self.assertTrue(p.volume.isVisible())
        p.handle._grab, p._dragging, p.volume.held = 10, True, True
        self.full_screen = True
        p._tab_looked = 0
        p._look()
        self.assertFalse(p._dragging or p.handle._grab or p.volume.held)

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
            self.assertFalse(window.sensors_permission.isHidden())
            window.sensors_install.click()
            self.assertEqual(asked, ['--install'])
            window.show_sensors(sensors.State('', '1.0.0', True, True), 'Installing…')
            self.assertFalse(window.sensors_install.isEnabled(), 'not twice at once')
            window.show_sensors(sensors.State('1.0.0', '1.0.0', True, True))
            self.assertEqual(shown(), ('Installed.', 'Install', False, True, True))
            self.assertTrue(window.sensors_permission.isHidden())
            window.sensors_remove.click()
            self.assertEqual(asked[-1], '--uninstall')
            window.show_sensors(sensors.State('1.0.0', '1.1.0', True, True))
            self.assertEqual(shown()[1:], ('Update', True, True, True), 'a newer one in this Hanami: Update')
            self.assertFalse(window.sensors_permission.isHidden())
            window.show_sensors(sensors.State('', '1.0.0', False, True))
            self.assertIn('PawnIO', window.sensors_status.text())
            self.assertTrue(window.sensors_permission.isHidden())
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
            self.assertEqual(window.monitors_found.text(), 'No compatible monitor found. Enable DDC/CI in the monitor menu.')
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
        # Deliver the new controller's pending edge-tab activation first. With a
        # previous tab active, Qt otherwise dismisses this popup as it opens.
        qt.processEvents()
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

    def test_an_apps_menu_as_it_sends_it(self):
        # Through the link: only what the tray menu shows makes it again, no message touches the
        # cards, and an app that comes back with the same menu has it.
        from unittest import mock
        from PySide6.QtCore import QPoint
        controller = self.controller
        host, menu, first, again = controller.host, controller._menu, mock.Mock(), mock.Mock()
        items = [{'id': 'pause', 'text': 'Pause all', 'checkable': True, 'checked': False}]

        def shown():
            return [[(i.text(), i.isChecked()) for i in a.menu().actions()] for a in menu.actions() if a.text() == 'Grabbit']
        host._handle(first, {'t': 'hello', 'app': 'Grabbit'})
        host._handle(first, {'t': 'menu', 'items': []})
        self.assertEqual(shown(), [[]], 'listed, with nothing in it yet')
        self.assertTrue(controller.card_state('Grabbit').in_tray)
        with mock.patch.object(controller, '_update_window') as cards:
            host._handle(first, {'t': 'menu', 'items': items, 'tooltip': 'Grabbit'})
            self.assertEqual(shown(), [[('Pause all', False)]])
            qt.processEvents()
            menu.popup(QPoint(300, 300))
            qt.processEvents()
            self.assertTrue(menu.isVisible())
            host._handle(first, {'t': 'menu', 'items': [dict(items[0], checked=True)], 'tooltip': '3 MB/s'})
            self.assertEqual(shown(), [[('Pause all', False)]], 'left be while it is open')
            menu.hide()
            self._spin(0.1)
            self.assertEqual(shown(), [[('Pause all', True)]], 'and made again once closed')
            self.assertEqual(host.members['Grabbit'].tooltip, '3 MB/s')
            cards.assert_not_called()
        host._names[again] = 'Grabbit'
        host.members['Grabbit'].socket = again                      # the same app, joining again
        host._handle(again, {'t': 'hello', 'app': 'Grabbit'})
        self.assertEqual(shown(), [[]])
        host._handle(again, {'t': 'menu', 'items': [dict(items[0], checked=True)]})
        self.assertEqual(shown(), [[('Pause all', True)]])
        host.members.clear()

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
            self.assertFalse(made.internalWinId(), 'the embedded page needs no native handle')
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
        self.window.library()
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
        self.window.library()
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
                if window._columns == 2:
                    self.assertEqual(window.cards_area.verticalScrollBar().maximum(), 0, (width, height))
                self.assertEqual(window.cards_area.horizontalScrollBar().maximum(), 0, (width, height))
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
        """The name's capitals are centred on the icon however much the cards show (the user: "make sure
        the app names are centered against their icon"; "the titles aren't centered with the logo")."""
        from PySide6.QtCore import QPoint
        from hanami.ui import launcher, suitesettings
        window = self.window

        def caps(card):
            top = card.name.mapTo(card, QPoint(0, card.name.contentsRect().top())).y() + card._caps_below_top()
            return top, top + card._cap

        def icon(card):
            top = card.icon.mapTo(card, QPoint(0, 0)).y()
            return top, top + card.icon.height()

        width = 2 * max(window.cards[n].least_width(launcher.WORDS) for n in self.names) + launcher._SLIM_GAP \
            + 2 * launcher._SLIM_MARGIN
        low = window.minimumHeight()
        tiers = set()
        for size in ((1000, 900), (720, 560), (width + 2, low), (window.minimumWidth(), low), (1000, 900)):
            self.size(*size)
            tiers.add(window._tier)
            for name in self.names:
                card = window.cards[name]
                (ct, cb), (it, ib) = caps(card), icon(card)
                self.assertLessEqual(abs((ct + cb) / 2 - (it + ib) / 2), 1, (size, name))
                # with room over its letters, not cut within its box (Dropshift's D at 125%)
                self.assertGreaterEqual(card.name.contentsMargins().top(), 0, (size, name))
                self.assertGreaterEqual(card.name.y(), 0, (size, name))
            self.assertEqual(suitesettings.misaligned(window), [], size)
        self.assertIn(launcher.FULL, tiers)
        self.assertGreaterEqual(max(tiers), launcher.LINE)

    def test_gaps_on_the_cards_are_the_same(self):
        """What an app does starts as far under its name on every card, whatever letters the name has."""
        self.size(1000, 900)
        self.assertEqual(len({self.window.cards[n].about.y() for n in self.names}), 1)

    def test_an_install_moves_nothing_and_keeps_its_gaps(self):
        """A first install hides the dot and the menu: what the app does stays where it was. Without
        that line, the install's progress stands clear of the buttons."""
        from PySide6.QtCore import QPoint
        from hanami.ui import launcher
        card = self.window.cards[self.names[0]]
        going = launcher.CardState(latest='1.2.3', busy='download', done=1, total=4)
        self.size(1000, 900)
        card.show_state(launcher.CardState(latest='1.2.3'))
        self.size(1000, 900)
        before = card.about.y()
        card.show_state(going)
        self.size(1000, 900)
        self.assertEqual(card.about.y(), before)

        # room for the progress and no more
        card.set_tier(launcher.BRIEF)
        card.resize(card.width(), card.height_for(launcher.BRIEF, card.width()))
        card.layout().activate()
        card.status.layout().activate()
        foot = card.status.mapTo(card, QPoint(0, card.progress.geometry().bottom() + 1)).y()
        self.assertGreaterEqual(card.cancel.mapTo(card, QPoint(0, 0)).y() - foot, 15)

    def test_the_check_sees_a_name_off_its_cards_icon(self):
        from hanami.ui import suitesettings
        self.size(1000, 900)
        self.window.cards[self.names[0]]._level_heading(12)     # level with the top of the icon
        self.window.cards[self.names[0]].layout().activate()
        self.assertTrue(suitesettings.misaligned(self.window))

    def test_a_button_shown_as_an_icon_still_says_what_it_does(self):
        from hanami.ui import launcher
        window = self.window
        card = window.cards[self.names[0]]
        self.size(window.minimumWidth(), window.minimumHeight())
        self.assertEqual(window._columns, 1)
        self.assertEqual(card.quit.text(), 'Quit')
        # At the narrowest two-column width only icons fit.
        width = 2 * max(window.cards[n].least_width(launcher.ICONS) for n in self.names)
        self.size(width + launcher._SLIM_GAP + 2 * launcher._SLIM_MARGIN, window.minimumHeight())
        self.assertEqual(window._columns, 2)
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

    def check(self, zoomed: bool, style: int, *, bounds=(0, 0, 1920, 1080), work=(0, 0, 1920, 1040),
              client=None, name='Chrome_WidgetWin_1', minimized=False) -> bool:
        from ctypes import wintypes
        win32 = hanami.win32

        class Stub:
            @staticmethod
            def GetForegroundWindow():
                return 1

            @staticmethod
            def GetClassNameW(hwnd, buffer, size):
                buffer.value = name
                return 1

            @staticmethod
            def IsIconic(hwnd):
                return minimized

            @staticmethod
            def GetClientRect(hwnd, rect):
                if client is None:
                    return 0
                rect._obj.right, rect._obj.bottom = client[2] - client[0], client[3] - client[1]
                return 1

            @staticmethod
            def ClientToScreen(hwnd, point):
                point._obj.x, point._obj.y = client[:2]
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
                rect._obj.left, rect._obj.top, rect._obj.right, rect._obj.bottom = bounds
                return 1

            @staticmethod
            def GetMonitorInfoW(monitor, info):
                info._obj.rcMonitor = wintypes.RECT(0, 0, 1920, 1080)
                info._obj.rcWork = wintypes.RECT(*work)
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

    def test_browser_video_and_borderless_stream_keep_maximized_flag(self):
        for name in ('Chrome_WidgetWin_1', 'MozillaWindowClass', 'SDL_app'):
            self.assertTrue(self.check(True, 0x11000000, name=name, bounds=(1, 0, 1919, 1078)))
        self.assertTrue(self.check(True, 0x80000000, work=(0, 0, 1920, 1080)))
        self.assertFalse(self.check(False, 0x80000000, bounds=(0, 0, 1920, 1040)))

    def test_real_client_area_and_hidden_taskbar(self):
        screen = (0, 0, 1920, 1080)
        self.assertTrue(self.check(True, 0x16CF0000, client=screen))
        self.assertFalse(self.check(True, 0x16CF0000, client=(0, 32, 1920, 1080)))
        self.assertFalse(self.check(True, 0x16CF0000, client=screen, work=screen))
        self.assertFalse(self.check(True, 0x10040000, client=screen, work=screen))
        self.assertFalse(self.check(True, 0x16CF0000, client=(0, 0, 1920, 1040),
                                    bounds=(-8, -8, 1928, 1088)))

    def test_shell_and_minimized_windows_are_excluded(self):
        for name in ('WorkerW', 'Progman', 'Shell_TrayWnd', 'Shell_SecondaryTrayWnd'):
            self.assertFalse(self.check(False, 0x80000000, name=name))
        self.assertFalse(self.check(False, 0x80000000, minimized=True))

    def test_windowed_moonlight_stream_only(self):
        from unittest import mock
        w = hanami.win32
        with mock.patch.object(w, 'kernel32') as kernel, mock.patch.object(w, 'user32') as user, \
                mock.patch.object(w, '_class_name', return_value='SDL_app') as window_class:
            user.GetForegroundWindow.return_value = 4
            user.WindowFromPoint.return_value = 4
            user.GetAncestor.return_value = 4
            def program(handle, flags, path, length):
                path.value = exe
                return True
            kernel.QueryFullProcessImageNameW.side_effect = program
            exe = r'C:\example\Moonlight.exe'
            self.assertTrue(w.panel_covered(0, 0, 1920, 1080))
            window_class.return_value = 'QtWindow'
            self.assertFalse(w.panel_covered(0, 0, 1920, 1080))
            window_class.return_value = 'SDL_app'
            exe = r'C:\example\unrelated.exe'
            self.assertFalse(w.panel_covered(0, 0, 1920, 1080))
            self.assertEqual(kernel.CloseHandle.call_count, 2)

    def test_panel_monitor_video_survives_tooltip_and_other_monitor_focus(self):
        from unittest import mock
        from ctypes import wintypes
        w = hanami.win32
        bounds = (-1920, -176, 1920, 1080)
        info = w._MonitorInfo()
        info.rcMonitor = wintypes.RECT(-1920, -176, 0, 904)
        info.rcWork = wintypes.RECT(-1920, -176, 0, 864)
        with mock.patch.object(w, 'user32') as user, mock.patch.object(w, '_monitor', return_value=info):
            user.GetForegroundWindow.return_value = 1
            user.IsIconic.return_value = False
            user.GetWindowLongPtrW.return_value = 0x80000000
            user.WindowFromPoint.side_effect = [2, 33]
            user.GetAncestor.side_effect = lambda child, flag: 3 if child == 33 else child
            def rect(hwnd, out):
                out._obj.left, out._obj.top = -1920, -176
                out._obj.right, out._obj.bottom = (0, 903) if hwnd == 3 else (-1750, 0)
                return True
            user.GetWindowRect.side_effect = rect
            self.assertTrue(w.panel_covered(*bounds))
            point = user.WindowFromPoint.call_args_list[0].args[0]
            self.assertEqual((point.x, point.y), (-960, 364))
            user.WindowFromPoint.side_effect = [1, 1, 1]
            self.assertFalse(w.panel_covered(*bounds), 'fullscreen window completely obscured')
            user.WindowFromPoint.side_effect = [33, 33, 33]
            self.assertFalse(w.panel_covered(0, 0, 1920, 1080), 'different monitor')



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
    """Settings > Noise suppression, on its own: no engine, no VB-CABLE, the module installed or not
    as each test says."""

    def setUp(self):
        self.window = SettingsWindow([], False, (True, True, False), voice=(False, '', 1))
        self.window.show_module(True, removable=True)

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
        self.assertEqual(heads, ['Setup'], 'the untitled section with the switch first, then this')

    def test_not_installed_it_is_only_its_status_and_install(self):
        w, said = self.window, []
        w.voice_module_asked.connect(said.append)
        w.show_module(False)
        self.assertTrue(w.voice_controls.isHidden() and w.cable_section.isHidden(), 'nothing else')
        self.assertEqual(w.module_status.text(), 'Noise suppression is not installed.')
        self.assertFalse(w.module_install.isHidden())
        self.assertEqual(w.module_install.text(), 'Install')
        self.assertFalse(w.module_about.isHidden(), 'what it is, before it is installed')
        self.assertIs(w.module_block.parentWidget(), w.voice_section)
        self.assertTrue(w.module_remove.isHidden() and w.module_progress.isHidden() and w.module_problem.isHidden())
        w.module_install.click()
        self.assertEqual(said, ['install'])
        w.show_module(False, 'Downloading noise suppression…  2 of 5 MB', 0.4)
        self.assertEqual(w.module_status.text(), 'Downloading noise suppression…  2 of 5 MB')
        self.assertTrue(w.module_install.isHidden(), 'not twice')
        self.assertFalse(w.module_progress.isHidden())
        self.assertEqual((w.module_progress.maximum(), w.module_progress.value()), (1000, 400))
        w.show_module(False, 'Verifying noise suppression…')
        self.assertEqual(w.module_progress.maximum(), 0, 'no fraction: busy')
        w.show_module(False, problem='GitHub could not be reached. Check the internet connection.')
        self.assertFalse(w.module_install.isHidden(), 'it can be tried again')
        self.assertEqual(w.module_problem.text(), 'GitHub could not be reached. Check the internet connection.')
        self.assertFalse(w.module_problem.isHidden())

    def test_installed_it_is_the_page_and_remove(self):
        w, said = self.window, []
        w.voice_module_asked.connect(said.append)
        self.assertFalse(w.voice_controls.isHidden() or w.cable_section.isHidden())
        self.assertEqual(w.module_status.text(), 'Noise suppression is installed.')
        self.assertTrue(w.module_install.isHidden() and w.module_about.isHidden())
        self.assertFalse(w.module_remove.isHidden())
        self.assertEqual(w.module_remove.text(), 'Remove')
        self.assertIs(w.module_block.parentWidget(), w.cable_section, 'its row is in Setup, over VB-CABLE\'s')
        self.assertEqual(w.voice_status.objectName(), 'about', 'the status is the line under the switch\'s name')
        w.module_remove.click()
        self.assertEqual(said, ['remove'])
        w.show_module(True, removable=False)
        self.assertTrue(w.module_remove.isHidden(), 'a build of its own on this PC is not removed from here')
        w.show_module(True, removable=True, cable_busy=True)
        self.assertFalse(w.module_remove.isEnabled(), 'not while VB-CABLE\'s helper runs')
        w.show_module(True, 'Removing noise suppression…', removable=True)
        self.assertEqual(w.module_status.text(), 'Removing noise suppression…')
        self.assertTrue(w.module_remove.isHidden())

    def test_its_version_and_updates(self):
        w, said = self.window, []
        w.voice_module_asked.connect(said.append)
        w.show_module(True, removable=True, version='1.0.3')
        self.assertEqual(w.module_status.text(), 'Noise suppression 1.0.3 is installed.')
        self.assertEqual(w.module_update.text(), 'Check for updates')
        self.assertFalse(w.module_update.isHidden())
        self.assertTrue(w.module_note.isHidden(), 'not checked yet: nothing to say')
        w.module_update.click()
        w.show_module(True, removable=True, version='1.0.3', checking=True)
        self.assertEqual(w.module_note.text(), 'Checking for updates…')
        self.assertFalse(w.module_update.isEnabled(), 'not twice at once')
        w.show_module(True, removable=True, version='1.0.3', latest=True)
        self.assertEqual(w.module_note.text(), 'Up to date.')
        w.show_module(True, removable=True, version='1.0.3', newer='1.0.4')
        self.assertEqual(w.module_status.text(), 'Noise suppression 1.0.3 is installed.')
        self.assertEqual(w.module_note.text(), 'Version 1.0.4 is available.')
        self.assertEqual((w.module_update.text(), w.module_update.property('role')), ('Update', 'primary'))
        w.module_update.click()
        self.assertEqual(said, ['check', 'update'])
        w.show_module(True, 'Installing noise suppression…', removable=True, version='1.0.3', newer='1.0.4')
        self.assertTrue(w.module_update.isHidden() and w.module_note.isHidden(), 'not while it is put in')
        w.show_module(False)
        self.assertTrue(w.module_update.isHidden(), 'nothing to check until it is installed')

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
        w.show_cable(hanami.voice.Cable(True, True, rename=True))
        w.cable_rename.click()
        w.cable_remove.click()
        self.assertEqual(said[-3:], [('cable', 'install'), ('cable', 'rename'), ('cable', 'remove')])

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
        self.assertTrue(w.cable_rename.isHidden())
        w.show_cable(Cable(True, True, 'remove'))
        self.assertEqual(shown()[0], 'Restart Windows to finish removing VB-CABLE.')
        w.show_cable(Cable(False, False))
        self.assertEqual(shown(), ('VB-CABLE is not included in this build of noise suppression.', True, False, False))
        self.assertTrue(w.cable_problem.isHidden(), 'hidden until there is a problem')
        w.show_cable(Cable(False, True), problem='The VB-CABLE setup failed.')
        self.assertFalse(w.cable_problem.isHidden())
        self.assertIn('vb-cable.com', w.cable_credit.text())
        self.assertIn('donationware', w.cable_credit.text())

    def test_renamed_devices(self):
        from hanami.voice import Cable
        w = self.window
        w.show_cable(Cable(True, True, renamed=True))
        self.assertFalse(hasattr(w, 'voice_hint'), 'no line telling other apps what to pick (the user, 2026-12-18)')
        self.assertTrue(w.cable_rename.isHidden())
        w.show_cable(Cable(True, True, rename=True))
        self.assertEqual(w.cable_status.text(), 'VB-CABLE is installed. Its devices were not renamed.')
        self.assertFalse(w.cable_rename.isHidden())
        self.assertEqual(w.cable_rename.text(), 'Rename VB-CABLE devices')
        w.show_cable(Cable(True, True, rename=True), busy='Renaming the VB-CABLE devices.')
        self.assertFalse(w.cable_rename.isEnabled())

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
    of the test's own, the module as if installed: no microphone is opened, and VB-CABLE's helper is
    never run (each test stands in its answers)."""

    FAKE = [getattr(sys, '_base_executable', sys.executable) or sys.executable, '-I',
            str(Path(__file__).resolve().parent / 'fake_voice_engine.py')]

    def setUp(self):
        from unittest import mock
        self._installed = mock.patch.object(hanami.voice, 'installed', lambda: True)
        self._installed.start()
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
        s.cable_rename = ''
        if self.controller.settings_window is not None:
            self.controller.settings_window.close()
        super().tearDown()
        self._installed.stop()

    def test_switching_on_and_off_starts_and_stops_the_engine(self):
        from unittest import mock
        c = self.controller
        with mock.patch.object(hanami.voice, 'cable_state', lambda: (True, False)), \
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

    def test_on_without_the_module_it_is_off(self):
        # Hanami 0.1.110 carried the engine itself: with noise suppression on, a Hanami without the
        # module turns it off, and Settings says it is not installed.
        from unittest import mock
        self.controller.hotkeys.clear()
        self.controller._server.close()
        settings = hanami.Settings()
        settings.voice_on = True
        settings.sync()
        self._installed.stop()
        empty = WORK / 'no-programs'
        empty.mkdir(exist_ok=True)
        try:
            with mock.patch.dict(os.environ, {'HANAMI_PROGRAMS': str(empty)}):
                self.assertFalse(hanami.voice.installed())
                controller = hanami.Controller(startup=True)
                try:
                    self.assertFalse(controller.settings.voice_on)
                    controller.show_settings('Noise suppression')
                    window = controller.settings_window
                    self.assertEqual(window.module_status.text(), 'Noise suppression is not installed.')
                    self.assertFalse(window.module_install.isHidden())
                    self.assertTrue(window.voice_controls.isHidden() and window.cable_section.isHidden())
                    controller._voice_wanted()
                    self.assertEqual(window.voice_status.text(), 'Noise suppression is not installed.')
                    window.close()
                finally:
                    controller.hotkeys.clear()
                    controller._server.close()
        finally:
            self._installed.start()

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
        answers, asked = [], []
        v = hanami.voice
        # Check the immediate notification, independent of a game on the host PC.
        with mock.patch.object(self.suitetheme, 'quiet_now', return_value=False), \
                mock.patch.object(v, 'run_helper', lambda action: (asked.append(action), answers.pop(0))[1]), \
                mock.patch.object(v, 'cable_state', lambda: (False, False)), \
                mock.patch.object(v, 'cable_bundled', lambda folder=None: True), \
                mock.patch.object(v, 'microphones', lambda: []):
            c.show_settings('Noise suppression')
            window = c.settings_window
            self.assertTrue(_wait(lambda: window.cable_status.text() == 'VB-CABLE is not installed.'))
            self.assertTrue(_wait(lambda: window.voice_status.text() == 'VB-CABLE is not installed.'))
            self.assertFalse(window.voice_on.isEnabled(), 'nothing to send it to')
            answers.append(v.CANCELLED)                             # Windows' question refused
            window.cable_install.click()
            self.assertTrue(_wait(lambda: not c._cable_busy))
            self.assertEqual(c.settings.cable_pending, '')
            self.assertTrue(_wait(lambda: window.cable_status.text() == 'VB-CABLE is not installed.'))
            self.assertTrue(window.cable_problem.isHidden(), 'nothing to say')
            answers.append(v.FILES_CHANGED)
            window.cable_install.click()
            self.assertTrue(_wait(lambda: not window.cable_problem.isHidden()))
            self.assertEqual(window.cable_problem.text(),
                             'The VB-CABLE setup files are damaged. Remove noise suppression and install it again.')
            answers.append(v.NOT_NAMED)                             # installed; its devices not there yet
            window.cable_install.click()
            self.assertTrue(_wait(lambda: window.cable_status.text() == v.RESTART_INSTALL))
            self.assertEqual(c.settings.cable_pending, 'install', 'kept until Windows restarts')
            self.assertEqual(c.settings.cable_rename, 'wanted', 'named once they are there')
            self.assertTrue(window.cable_install.isHidden() and window.cable_remove.isHidden())
            self.assertIn(('Hanami', v.RESTART_INSTALL), self.told)
            self.assertEqual(asked, ['install'] * 3, 'one elevated step each time')
            c.settings.cable_pending = ''
            answers.append(v.DONE)
            c._cable_asked('install')
            self.assertTrue(_wait(lambda: not c._cable_busy))
            self.assertEqual(c.settings.cable_rename, 'done', 'installed and named in the one step')

    def test_named_without_asking_at_the_next_start(self):
        # VB-CABLE's devices appeared only once Windows restarted: Hanami names them then, without
        # administrator permission - and offers Rename VB-CABLE devices only if that is refused.
        from unittest import mock
        c, v = self.controller, hanami.voice
        c.settings.cable_rename = 'wanted'
        renamed, quiet, elevated = [False], [], []
        quiet_answer = [v.ACCESS_DENIED]

        def rename_cable():
            quiet.append(1)
            return quiet_answer[0]
        with mock.patch.object(v, 'rename_cable', rename_cable), \
                mock.patch.object(v, 'run_helper', lambda action: (elevated.append(action), v.DONE)[1]), \
                mock.patch.object(v, 'cable_state', lambda: (True, renamed[0])), \
                mock.patch.object(v, 'cable_bundled', lambda folder=None: True), \
                mock.patch.object(v, 'microphones', lambda: []):
            c.show_settings('Noise suppression')
            window = c.settings_window
            self.assertTrue(_wait(lambda: c.settings.cable_rename == 'ask'), c.settings.cable_rename)
            self.assertEqual(quiet, [1], 'tried once, without asking')
            self.assertEqual(elevated, [])
            self.assertTrue(_wait(lambda: not window.cable_rename.isHidden()))
            self.assertEqual(window.cable_status.text(), 'VB-CABLE is installed. Its devices were not renamed.')
            renamed[0] = True
            window.cable_rename.click()
            self.assertTrue(_wait(lambda: not c._cable_busy and c.settings.cable_rename == 'done'))
            self.assertEqual(elevated, ['rename'])
            self.assertTrue(_wait(lambda: window.cable_rename.isHidden()))
            # Named without asking: nothing offered, nothing elevated
            c.settings.cable_rename = 'wanted'
            renamed[0], quiet_answer[0] = False, v.DONE
            c._rename_tried = -hanami.RENAME_EVERY
            c._look_at_cable()
            self.assertTrue(_wait(lambda: c.settings.cable_rename == 'done'))
            self.assertEqual(elevated, ['rename'])
            # A VB-CABLE that Hanami did not install is left as it is
            c.settings.cable_rename = ''
            c._rename_tried = -hanami.RENAME_EVERY
            count = len(quiet)
            c._cable_known(True, False, '')
            self.assertEqual(len(quiet), count)

    def test_one_installed_by_hanami_0_1_110_is_named(self):
        s = self.controller.settings
        s._store.remove('voice/cable_rename')
        s._store.setValue('voice/cable_pending', json.dumps(['install', 1.0]))     # (Windows restarted since)
        self.assertEqual(s.cable_pending, '')
        self.assertEqual(s.cable_rename, 'wanted')
        s.cable_rename = ''
        self.assertEqual(s.cable_rename, '', 'once chosen, kept')

    def test_removing_vb_cable_turns_it_off(self):
        from unittest import mock
        c = self.controller
        c.settings.voice_on = True
        c.settings.cable_rename = 'done'
        c._voice_start()
        with mock.patch.object(hanami.voice, 'run_helper', lambda action: hanami.voice.DONE), \
                mock.patch.object(hanami.voice, 'cable_state', lambda: (True, True)), \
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
            self.assertEqual(c.settings.cable_rename, '')


class _ReleaseSite:
    """A stand-in GitHub on this PC (as test_install's), serving releases signed with a test key."""

    def __init__(self, root: Path):
        import http.server
        import threading
        from functools import partial
        from hanami import ed25519
        self.root, self.secret = root, ed25519.generate_secret()
        root.mkdir(parents=True, exist_ok=True)

        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), partial(Quiet, directory=str(root)))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f'http://127.0.0.1:{self.server.server_address[1]}'
        self.key = ed25519.public_key(self.secret).hex()

    def publish(self, repo: str, app: str, version: str, name: str, data: bytes) -> None:
        import base64
        import hashlib
        from hanami import ed25519
        folder = self.root / repo / 'releases' / 'download' / f'v{version}'
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
        body = {'schema': 1, 'app': app, 'version': version, 'published_at': '2026-12-18T00:00:00Z', 'notes': '',
                'desktop': {'file': name, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()},
                'android': None}
        manifest = (json.dumps(body, indent=2) + '\n').encode()
        signature = base64.b64encode(ed25519.sign(self.secret, manifest))
        latest = self.root / repo / 'releases' / 'latest' / 'download'
        latest.mkdir(parents=True, exist_ok=True)
        for where in (folder, latest):
            (where / 'latest.json').write_bytes(manifest)
            (where / 'latest.json.sig').write_bytes(signature)

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


MODULE_BUILD = Path.home() / 'Documents' / 'HanamiVoice' / 'dist' / 'HanamiVoice'


class VoiceModuleTests(_Controlled):
    """The noise suppression module (catalog.VOICE) installed, updated and removed by the Controller,
    from a stand-in release site, into a Programs folder of the test's own; no build of the module
    where Hanami looks for one. The install is the real module's build, zipped as a release is (its
    --self-test runs); VB-CABLE's helper never runs, and no microphone is opened."""

    FAKE = NoiseSuppressionTests.FAKE

    def setUp(self):
        import dataclasses
        from unittest import mock
        if not (MODULE_BUILD / 'HanamiVoice.exe').is_file():
            self.skipTest(f'no HanamiVoice build in {MODULE_BUILD}')
        self.root = WORK / f'module-{self._testMethodName}'
        self.site = _ReleaseSite(self.root / 'site')
        (self.root / 'Start Menu').mkdir(parents=True, exist_ok=True)
        cat = hanami.catalog
        module = dataclasses.replace(cat.VOICE, dev_build=self.root / 'nowhere' / 'HanamiVoice.exe')
        self.helper = mock.Mock(side_effect=AssertionError('the helper is never run here'))
        self._patches = [mock.patch.dict(os.environ, {'HANAMI_PROGRAMS': str(self.root / 'Programs'),
                                                      'HANAMI_START_MENU': str(self.root / 'Start Menu'),
                                                      'HANAMI_RELEASE_SITE': self.site.url,
                                                      'HANAMI_RELEASE_KEY': self.site.key}),
                         mock.patch.object(cat, 'VOICE', module),
                         mock.patch.dict(cat.MODULE_BY_NAME, {module.name: module}),
                         mock.patch.object(cat, 'MODULES', (module,)),
                         mock.patch.object(hanami.voice, 'run_helper', self.helper),
                         mock.patch.object(hanami.voice, 'rename_cable', self.helper),
                         mock.patch.object(hanami.voice, 'cable_state', lambda: (True, True)),
                         mock.patch.object(hanami.voice, 'microphones', lambda: [])]
        for patch in self._patches:
            patch.start()
        super().setUp()
        import uuid
        self.controller.voice = hanami.voice.Engine(command=self.FAKE,
                                                    memory=f'Local\\HanamiVoiceSettingsTest-{uuid.uuid4().hex[:10]}')
        self.module = module

    def tearDown(self):
        import shutil
        self.controller.voice.stop(wait=1)
        s = self.controller.settings
        s.voice_on = False
        s.set_installed(self.module.name, None)
        if self.controller.settings_window is not None:
            self.controller.settings_window.close()
        super().tearDown()
        for patch in reversed(self._patches):
            patch.stop()
        self.site.close()
        shutil.rmtree(self.root, ignore_errors=True)

    def zipped(self) -> bytes:
        import zipfile
        path = self.root / 'HanamiVoice.zip'
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
            for item in sorted(MODULE_BUILD.rglob('*')):
                if item.is_file():
                    zf.write(item, f'HanamiVoice/{item.relative_to(MODULE_BUILD).as_posix()}')
        return path.read_bytes()

    def finish_job(self, seconds=90):
        name = self.module.name
        self.assertTrue(_wait(lambda: name not in self.controller.jobs, seconds), 'the job ended')

    def put_installed(self, version: str) -> None:
        folder = self.root / 'Programs' / 'HanamiVoice'
        folder.mkdir(parents=True)
        (folder / 'HanamiVoice.exe').write_bytes(b'MZ')
        self.controller.settings.set_installed(self.module.name, version, ['HanamiVoice.exe'])

    def test_install_and_remove(self):
        c, name = self.controller, self.module.name
        version = hanami.installer.exe_version(MODULE_BUILD / 'HanamiVoice.exe')
        self.site.publish('blossqt/hanami-voice', 'HanamiVoice', version, f'HanamiVoice-{version}-win64.zip',
                          self.zipped())
        self.assertFalse(hanami.voice.installed())
        c.show_settings('Noise suppression')
        window = c.settings_window
        self.assertEqual(window.module_status.text(), 'Noise suppression is not installed.')
        self.assertTrue(window.voice_controls.isHidden() and window.cable_section.isHidden())
        shown = []
        real = window.show_module

        def show_module(*args, **kw):
            shown.append(args[1] if len(args) > 1 else kw.get('busy', ''))
            real(*args, **kw)
        window.show_module = show_module
        window.module_install.click()
        self.assertIn(name, c.jobs)
        self.finish_job()
        self.assertEqual(c.problems.get(name, ''), '')
        record = c.settings.installed(name)
        self.assertEqual(record['version'], version)
        self.assertIn('HanamiVoice.exe', record['files'])
        self.assertIn('vbcable', record['files'])
        installed = self.root / 'Programs' / 'HanamiVoice'
        self.assertTrue((installed / 'vbcable' / 'VBCABLE_Setup_x64.exe').is_file())
        self.assertEqual(hanami.voice.engine_exe(), installed / 'HanamiVoice.exe', 'the engine, where it was put')
        self.assertEqual(list((self.root / 'Start Menu').iterdir()), [], 'no shortcut: it is a part of Hanami')
        self.assertTrue(any(s.startswith('Downloading noise suppression…') for s in shown), shown)
        self.assertIn('Verifying noise suppression…', shown)
        self.assertIn('Installing noise suppression…', shown)
        self.assertFalse(window.voice_controls.isHidden() or window.cable_section.isHidden())
        self.assertFalse(window.module_remove.isHidden())
        self.assertEqual(window.module_status.text(), f'Noise suppression {version} is installed.')
        self.assertEqual(self.told, [], 'nothing said from the tray: the page shows it')

        # Removing: off first, the engine stopped, VB-CABLE left as it is
        c.settings.voice_on = True
        c._voice_start()
        self.assertTrue(c.voice.alive())
        window.module_remove.click()
        self.assertFalse(c.settings.voice_on)
        self.assertFalse(c.voice.alive())
        self.assertFalse(window.voice_on.isChecked())
        self.finish_job()
        self.assertIsNone(c.settings.installed(name))
        self.assertFalse(installed.exists(), 'its folder, emptied, is gone')
        self.assertFalse(hanami.voice.installed())
        self.assertEqual(window.module_status.text(), 'Noise suppression is not installed.')
        self.assertTrue(window.voice_controls.isHidden())
        self.assertIn('Removing noise suppression…', shown)
        self.helper.assert_not_called()

    def test_a_failed_install_says_why(self):
        c = self.controller
        c.show_settings('Noise suppression')
        window = c.settings_window
        window.module_install.click()                       # (nothing published)
        self.finish_job()
        self.assertEqual(window.module_problem.text(), 'HanamiVoice has no release yet.')
        self.assertFalse(window.module_problem.isHidden())
        self.assertFalse(window.module_install.isHidden(), 'it can be tried again')

    def test_updated_quietly_the_engine_stopped_and_started_again(self):
        from unittest import mock
        from hanami import releases
        c, name = self.controller, self.module.name
        self.put_installed('1.1.0')
        c.settings.voice_on = True
        c._voice_start()
        self.assertTrue(c.voice.alive())
        first = c.voice.pid()
        staged = self.root / 'Programs' / 'HanamiVoice.new'
        staged.mkdir()
        while_placed = []

        def finish(app, staged, previous, home=None):
            while_placed.append(c.voice.alive())
            return ['HanamiVoice.exe', 'fe.q8']
        asset = releases.Asset('HanamiVoice-1.2.0-win64.zip', 1, '0' * 64, 'https://example.invalid/v.zip')
        release = releases.Release(name, '1.2.0', '', '', asset)
        update_hanami = c.settings.update_hanami
        try:
            c.settings.update_hanami = True
            with mock.patch.object(c, '_holding', lambda n: c.voice.alive()), \
                    mock.patch.object(hanami.installer, 'prepare', lambda app, rel, progress, cancel, have=None: staged), \
                    mock.patch.object(hanami.installer, 'finish', finish), \
                    mock.patch.object(hanami.theme, 'quiet_now', lambda: False):
                c._releases_checked({name: release})            # the normal check: it goes in by itself
                self.assertIn(name, c.jobs)
                self.assertEqual(c.jobs[name].kind, 'update')
                self.finish_job()
        finally:
            c.settings.update_hanami = update_hanami
        self.assertEqual(while_placed, [False], 'never swapped while the engine runs')
        self.assertTrue(c.voice.alive(), 'started again')
        self.assertNotEqual(c.voice.pid(), first)
        self.assertEqual(c.settings.installed(name)['version'], '1.2.0')
        self.assertEqual(self.told, [], 'quietly: nothing said')
        self.assertFalse(c.update_available(name))

    def test_not_updated_by_itself_with_hanamis_updates_off(self):
        from unittest import mock
        from hanami import releases
        c, name = self.controller, self.module.name
        self.put_installed('1.1.0')
        asset = releases.Asset('HanamiVoice-1.2.0-win64.zip', 1, '0' * 64, 'https://example.invalid/v.zip')
        update_hanami = c.settings.update_hanami
        try:
            c.settings.update_hanami = False
            with mock.patch.object(hanami.theme, 'quiet_now', lambda: False):
                c._releases_checked({name: releases.Release(name, '1.2.0', '', '', asset)})
            self.assertNotIn(name, c.jobs)
            self.assertTrue(c.update_available(name))
            self.assertEqual(self.told, [], 'not mentioned from the tray either')
        finally:
            c.settings.update_hanami = update_hanami

    def test_its_version_shows_and_it_can_be_checked_and_updated(self):
        from unittest import mock
        from hanami import releases
        c, name = self.controller, self.module.name
        self.put_installed('1.1.0')
        c.show_settings('Noise suppression')
        window = c.settings_window
        self.assertEqual(window.module_status.text(), 'Noise suppression 1.1.0 is installed.')
        self.assertEqual(window.module_update.text(), 'Check for updates')
        self.assertFalse(window.module_update.isHidden())
        with mock.patch.object(c, 'check_releases') as check:
            window.module_update.click()
        check.assert_called_once_with()
        asset = releases.Asset('HanamiVoice-1.2.0-win64.zip', 1, '0' * 64, 'https://example.invalid/v.zip')
        update_hanami = c.settings.update_hanami
        try:
            c.settings.update_hanami = False                    # not put in by itself
            with mock.patch.object(hanami.theme, 'quiet_now', lambda: False):
                c._releases_checked({name: releases.Release(name, '1.2.0', '', '', asset)})
        finally:
            c.settings.update_hanami = update_hanami
        self.assertEqual(window.module_status.text(), 'Noise suppression 1.1.0 is installed.')
        self.assertEqual(window.module_note.text(), 'Version 1.2.0 is available.')
        self.assertEqual(window.module_update.text(), 'Update')
        self.assertIn('noise suppression 1.2.0', c._newer_names(), 'Settings > Updates names it too')
        staged = self.root / 'Programs' / 'HanamiVoice.new'
        staged.mkdir()
        with mock.patch.object(hanami.installer, 'prepare', lambda app, rel, progress, cancel, have=None: staged), \
                mock.patch.object(hanami.installer, 'finish', lambda *a, **k: ['HanamiVoice.exe']):
            window.module_update.click()
            self.assertIn(name, c.jobs)
            self.assertEqual(c.jobs[name].kind, 'update')
            self.finish_job()
        self.assertEqual(window.module_status.text(), 'Noise suppression 1.2.0 is installed.')
        self.assertEqual(window.module_note.text(), 'Up to date.')
        self.assertEqual(window.module_update.text(), 'Check for updates')


if __name__ == '__main__':
    result = unittest.main(verbosity=2, exit=False).result
    hanami.theme.leave(0 if result.wasSuccessful() else 1)
