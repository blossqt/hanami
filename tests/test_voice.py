r"""Noise suppression (voice.py): the memory it shares with its engine, starting, stopping and
watching the engine, where the module is, VB-CABLE's state (found by its adapter, renamed or not)
and its helper.

    %LOCALAPPDATA%\HanamiBuild\venv\Scripts\python.exe tests\test_voice.py

No test opens a microphone, plays a sound, starts the engine with --run, runs VB-CABLE's setup or
renames a device: the engine is a stand-in (fake_voice_engine.py) speaking the same memory, under a
name of the test's own - never Local\HanamiVoice; the helper is never started elevated (ShellExecuteEx
is a stand-in) and --rename-cable never runs. The real engine (the HanamiVoice module's,
HANAMI_VOICE_TEST_EXE, else Documents\HanamiVoice\dist\HanamiVoice's) is run only with --simulate (no
device), to prove the memory's layout is the one it reads and writes, and with --install-cable
against a changed pack under HANAMI_VOICE_NO_SETUP, which it refuses before anything else.
"""

import array
import ctypes
import ctypes.wintypes
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WORK = Path(tempfile.gettempdir()) / f'hvoice-{os.getpid()}'       # short: Python here has no long paths
os.environ['HANAMI_VOICE_MEMORY'] = f'Local\\HanamiVoiceTest-{uuid.uuid4().hex[:12]}'
sys.path.insert(0, str(ROOT / 'app'))

from hanami import audio, voice  # noqa: E402

# The interpreter itself, not a venv's launcher: a launcher's child would outlive terminate().
PYTHON = getattr(sys, '_base_executable', sys.executable) or sys.executable
FAKE = [PYTHON, '-I', str(HERE / 'fake_voice_engine.py')]
FLAGS = 0x00004000 | 0x08000000           # BELOW_NORMAL_PRIORITY_CLASS | CREATE_NO_WINDOW
MODULE = Path.home() / 'Documents' / 'HanamiVoice'
MODULE_EXE = Path(os.environ.get('HANAMI_VOICE_TEST_EXE') or MODULE / 'dist' / 'HanamiVoice' / 'HanamiVoice.exe')


def wait_until(test, seconds=10.0, every=0.02):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(every)
    return bool(test())


def unique() -> str:
    return f'Local\\HanamiVoiceTest-{uuid.uuid4().hex[:12]}'


def tearDownModule():
    shutil.rmtree(WORK, ignore_errors=True)


class _Engines(unittest.TestCase):
    def setUp(self):
        self.engines = []

    def engine(self, mode='normal') -> voice.Engine:
        os.environ['FAKE_VOICE_MODE'] = mode
        engine = voice.Engine(command=FAKE, memory=unique())
        self.engines.append(engine)
        return engine

    def tearDown(self):
        for engine in self.engines:
            engine.stop(wait=1)
            if engine._block is not None:
                engine._block.close()
        os.environ.pop('FAKE_VOICE_MODE', None)


class BlockTests(unittest.TestCase):
    def test_the_layout_is_the_engines(self):
        block = voice.Block(unique())
        try:
            self.assertEqual(block.name[:6], 'Local\\')
            self.assertNotEqual(block.name, voice.DEFAULT_MEMORY)
            block.prepare(2, 'endpoint{1}')
            status = block.read()
            self.assertEqual((status.level, status.stop, status.state, status.mic_id), (2, False, 0, 'endpoint{1}'))
            self.assertEqual(status.seq, 2, 'written between two steps of config_seq')
            raw = bytes(block._map[48:48 + 22]).decode('utf-16-le')
            self.assertEqual(raw, 'endpoint{1}', 'mic_id at 48, in UTF-16')
            block.set_mic('')
            self.assertEqual((block.read().mic_id, block.read().seq), ('', 4))
            block.set_level(7)
            self.assertEqual(block.read().level, 0, 'only 0, 1 or 2')
            block.set_stop(True)
            self.assertEqual(bytes(block._map[12:16]), b'\x01\x00\x00\x00')
            block._map[1072:1072 + 8] = 'Mic\x00'.encode('utf-16-le')
            self.assertEqual(block.read().mic_name, 'Mic')
            long = 'x' * 600
            block.set_mic(long)
            self.assertEqual(len(block.read().mic_id), 511, 'kept within its 512 characters, ended')
        finally:
            block.close()

    def test_tests_never_use_the_real_name(self):
        self.assertNotEqual(voice.memory_name(), voice.DEFAULT_MEMORY)
        self.assertEqual(voice.Engine().block().name, voice.memory_name())


class RealEngineLayoutTests(unittest.TestCase):
    """The real engine, with --simulate (no device): the memory as Hanami reads and writes it."""

    @classmethod
    def setUpClass(cls):
        if not MODULE_EXE.is_file():
            raise unittest.SkipTest(f'no HanamiVoice build: {MODULE_EXE} (build it in {MODULE})')
        cls.exe = MODULE_EXE
        cls.input = WORK / 'quiet.f32'
        cls.input.parent.mkdir(parents=True, exist_ok=True)
        noise = random.Random(1)
        with open(cls.input, 'wb') as file:
            array.array('f', (noise.uniform(-0.01, 0.01) for _ in range(48000 * 30))).tofile(file)

    def test_level_stop_and_state(self):
        block = voice.Block(unique())
        try:
            block.prepare(0, '')
            process = subprocess.Popen([str(self.exe), '--simulate', str(self.input), str(WORK / 'out.f32'),
                                        '--memory', block.name, '--speed', '1'],
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=FLAGS)
            try:
                self.assertTrue(wait_until(lambda: block.read().heartbeat > 20, 30), 'it beats')
                status = block.read()
                self.assertTrue(status.ready, 'its magic and layout')
                self.assertEqual((status.state, status.pid), (voice.RUNNING, process.pid))
                block.set_level(2)
                self.assertEqual(block.read().level, 2)
                block.set_stop(True)
                process.wait(15)
                self.assertEqual(process.returncode, 0)
                self.assertEqual(block.read().state, voice.STOPPED)
            finally:
                if process.poll() is None:
                    process.kill()
                process.communicate()
        finally:
            block.close()


class EngineTests(_Engines):
    def test_start_status_level_microphone_and_stop(self):
        engine = self.engine()
        self.assertTrue(engine.start(1, ''))
        self.assertTrue(wait_until(lambda: engine.status().state == voice.RUNNING and engine.status().mic_name))
        status = engine.status()
        self.assertTrue(status.ready)
        self.assertEqual(status.level, 1)
        self.assertEqual(voice.status_line(True, True, True, engine), 'Active. Fake Mic. Delay 30 ms.')
        engine.set_level(2)
        self.assertEqual(engine.status().level, 2, 'live')
        engine.set_mic('{0.0.1.00000000}.{abc}')
        self.assertTrue(wait_until(lambda: engine.status().mic_name == 'Mic {0.0.1.00000000}.{abc}'),
                        'the engine took the new microphone')
        self.assertTrue(engine.start(2, '{0.0.1.00000000}.{abc}'), 'a second start leaves it running')
        pid = engine.pid()
        started = time.monotonic()
        engine.stop()
        self.assertLess(time.monotonic() - started, 1.5, 'it ended by itself, told to stop')
        self.assertEqual(engine.status().state, voice.STOPPED)
        self.assertFalse(engine.alive())
        self.assertFalse(pid and str(pid) in subprocess.run(['tasklist', '/fi', f'pid eq {pid}', '/nh'],
                                                            capture_output=True, text=True,
                                                            creationflags=FLAGS).stdout)
        self.assertEqual(engine.watch(), '', 'not watched once stopped')

    def test_started_again_after_a_stop(self):
        engine = self.engine()
        engine.start(0, '')
        self.assertTrue(wait_until(lambda: engine.status().state == voice.RUNNING))
        engine.stop()
        engine.start(0, '')
        self.assertTrue(wait_until(lambda: engine.status().state == voice.RUNNING),
                        'stop is cleared for the new one')
        self.assertFalse(engine.status().stop)

    def test_a_hung_engine_is_ended_and_started_again(self):
        engine = self.engine('hang')
        engine.start(0, '')
        self.assertTrue(wait_until(lambda: engine.status().heartbeat > 0))
        time.sleep(0.5)                                     # its heartbeat has stopped
        now = time.monotonic()
        self.assertEqual(engine.watch(now), '')            # (the beat it last had, from now)
        self.assertEqual(engine.watch(now + voice.STALL - 1), '', 'not yet')
        first = engine._process
        self.assertEqual(engine.watch(now + voice.STALL + 0.1), 'hung')
        self.assertIsNotNone(first.poll(), 'ended')
        self.assertAlmostEqual(engine._restart_at - (now + voice.STALL + 0.1), voice.FIRST_WAIT, delta=0.01)
        self.assertIn('restarts in', voice.status_line(True, True, True, engine))
        self.assertEqual(engine.watch(now + voice.STALL + voice.FIRST_WAIT + 0.3), 'restarted')
        self.assertTrue(engine.alive())
        self.assertIsNot(engine._process, first)

    def test_an_engine_that_ends_is_started_again_with_longer_waits(self):
        engine = self.engine('crash')
        engine.start(0, '')
        waits = []
        for _ in range(3):
            self.assertTrue(wait_until(lambda: not engine.alive()))
            self.assertEqual(engine.watch(), 'ended')
            waits.append(round(engine.restart_in()))
            self.assertEqual(engine.watch(), 'waiting')
            self.assertEqual(engine.watch(time.monotonic() + 61), 'restarted')
        self.assertEqual(waits, [2, 4, 8])
        engine._wait = 0
        seen = []
        for _ in range(8):
            engine._schedule(0)
            seen.append(engine._wait)
        self.assertEqual(seen, [2, 4, 8, 16, 32, 60, 60, 60])

    def test_a_model_that_did_not_load_is_not_retried(self):
        engine = self.engine('model')
        engine.start(0, '')
        self.assertTrue(wait_until(lambda: not engine.alive()))
        self.assertEqual(engine.watch(), 'failed')
        self.assertEqual(engine.watch(), '')
        self.assertIsNone(engine.restart_in())
        self.assertEqual(voice.status_line(True, True, True, engine),
                         'The noise model did not load. Remove noise suppression and install it again.')

    def test_one_that_ignores_stop_is_ended(self):
        engine = self.engine('hang')                         # (ignores stop)
        engine.start(0, '')
        self.assertTrue(wait_until(lambda: engine.status().heartbeat > 0))
        process = engine._process
        engine.stop(wait=0.3)
        self.assertIsNotNone(process.poll())

    def test_no_microphone(self):
        engine = self.engine('nomic')
        engine.start(0, '')
        self.assertTrue(wait_until(lambda: engine.status().state == voice.NO_MICROPHONE))
        self.assertEqual(voice.status_line(True, True, True, engine), 'No microphone detected.')

    def test_a_second_engine_for_the_same_memory_ends(self):
        engine = self.engine()
        engine.start(0, '')
        self.assertTrue(wait_until(lambda: engine.status().state == voice.RUNNING))
        second = subprocess.run([*FAKE, '--run', '--memory', engine.block().name, '--parent', str(os.getpid())],
                                creationflags=FLAGS, timeout=30)
        self.assertEqual(second.returncode, 5)

    def test_the_engine_ends_with_its_parent(self):
        name = unique()
        block = voice.Block(name)
        try:
            parent = subprocess.Popen([PYTHON, '-I', '-c', 'import time; time.sleep(30)'], creationflags=FLAGS)
            os.environ['FAKE_VOICE_MODE'] = 'normal'
            child = subprocess.Popen([*FAKE, '--run', '--memory', name, '--parent', str(parent.pid)],
                                     creationflags=FLAGS)
            self.assertTrue(wait_until(lambda: block.read().state == voice.RUNNING))
            parent.kill()
            parent.wait(10)
            child.wait(10)
            self.assertEqual(block.read().state, voice.STOPPED)
        finally:
            block.close()


class StatusLineTests(unittest.TestCase):
    def test_lines(self):
        engine = voice.Engine(command=FAKE, memory=unique())
        self.assertEqual(voice.status_line(True, False, True, engine), 'Noise suppression is not installed.')
        self.assertEqual(voice.status_line(False, True, False, engine), 'VB-CABLE is not installed.')
        self.assertEqual(voice.status_line(False, True, True, engine), 'Off.')
        self.assertEqual(voice.status_line(True, True, True, engine), 'Starting.')

    def test_the_hint_names_the_microphone_as_windows_does(self):
        self.assertEqual(voice.hint(True), 'In Discord and other apps, select Hanami Microphone as the microphone '
                                           'and turn off their noise suppression.')
        self.assertEqual(voice.hint(False), 'In Discord and other apps, select CABLE Output (VB-Audio Virtual Cable) '
                                            'as the microphone and turn off their noise suppression.')


class ModuleFolderTests(unittest.TestCase):
    """Where the engine is: the module's install folder (catalog.programs()), else this PC's build of
    the module (catalog.VOICE.dev_build) - never beside Hanami any more."""

    def setUp(self):
        import dataclasses
        from hanami import catalog
        self.catalog = catalog
        self.root = WORK / f'module-{self._testMethodName}'
        shutil.rmtree(self.root, ignore_errors=True)
        self.programs, self.built = self.root / 'Programs', self.root / 'Documents' / 'HanamiVoice' / 'dist' / 'HanamiVoice'
        self._env = mock.patch.dict(os.environ, {'HANAMI_PROGRAMS': str(self.programs)})
        self._env.start()
        self._voice = mock.patch.object(catalog, 'VOICE', dataclasses.replace(catalog.VOICE,
                                                                             dev_build=self.built / 'HanamiVoice.exe'))
        self._voice.start()

    def tearDown(self):
        self._voice.stop()
        self._env.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def put(self, folder: Path) -> None:
        (folder / 'vbcable').mkdir(parents=True)
        (folder / 'HanamiVoice.exe').write_bytes(b'MZ')
        (folder / 'vbcable' / voice.CABLE_SETUP).write_bytes(b'MZ')

    def test_not_installed(self):
        self.assertFalse(voice.installed())
        self.assertEqual(voice.module_folder(), self.programs / 'HanamiVoice', 'where it would be installed')
        self.assertFalse(voice.Engine().available())
        self.assertFalse(voice.cable_bundled())

    def test_installed_by_hanami(self):
        self.put(self.programs / 'HanamiVoice')
        self.put(self.built)
        self.assertTrue(voice.installed())
        self.assertEqual(voice.engine_exe(), self.programs / 'HanamiVoice' / 'HanamiVoice.exe', 'the install first')
        self.assertEqual(voice.cable_folder(), self.programs / 'HanamiVoice' / 'vbcable')
        self.assertTrue(voice.cable_bundled())
        self.assertTrue(voice.Engine().available())

    def test_built_here(self):
        self.put(self.built)
        self.assertEqual(voice.engine_exe(), self.built / 'HanamiVoice.exe')

    def test_the_module_in_the_catalog(self):
        from hanami import catalog
        module = catalog.find('HanamiVoice')
        self.assertTrue(module.module)
        self.assertNotIn(module, catalog.SUITE, 'no card')
        self.assertNotIn('HanamiVoice', catalog.BY_NAME)
        self.assertEqual((module.repo, module.exe_name), ('blossqt/hanami-voice', 'HanamiVoice.exe'))
        key = json.loads((MODULE / 'build' / 'release.json').read_text(encoding='utf-8'))['public_key'] \
            if (MODULE / 'build' / 'release.json').is_file() else module.public_key
        self.assertEqual(module.public_key, key, 'the key its release.json records')
        self.assertFalse((ROOT / 'voice').exists(), 'Hanami carries no engine of its own')
        self.assertNotIn('voice', (ROOT / 'build' / 'build_app.ps1').read_text(encoding='utf-8').lower())


def _endpoint(capture, desc, interface, eid=None):
    return voice.Endpoint(capture, eid or desc, f'{desc} ({interface})', desc, interface)


class DeviceTests(unittest.TestCase):
    CABLE = 'VB-Audio Virtual Cable'

    def test_vb_audio_devices_are_no_microphone_to_choose(self):
        found = [audio.Output('a', 'Wireless Mic Rx'), audio.Output('b', 'CABLE Output (VB-Audio Virtual Cable)'),
                 audio.Output('c', 'VoiceMeeter Out B1 (VB-Audio VoiceMeeter VAIO)'),
                 audio.Output('d', 'Hanami Microphone (VB-Audio Virtual Cable)')]
        with mock.patch.object(audio, 'inputs', lambda: found):
            self.assertEqual([m.name for m in voice.microphones()], ['Wireless Mic Rx'])

    def test_vb_cable_found_by_its_adapter(self):
        plain = [_endpoint(True, 'CABLE Output', self.CABLE), _endpoint(False, 'CABLE Input', self.CABLE),
                 _endpoint(False, 'CABLE In 16 Ch', self.CABLE), _endpoint(False, 'Speakers', 'Realtek(R) Audio')]
        self.assertEqual(voice.cable_state(plain), (True, False))
        renamed = [_endpoint(True, 'Hanami Microphone', self.CABLE), _endpoint(False, 'Hanami Microphone Feed', self.CABLE),
                   _endpoint(False, 'CABLE In 16 Ch', self.CABLE)]
        self.assertEqual(voice.cable_state(renamed), (True, True), 'renamed, still VB-CABLE')
        chosen_by_user = [_endpoint(True, 'Stream mic', self.CABLE), _endpoint(False, 'Feed', self.CABLE)]
        self.assertEqual(voice.cable_state(chosen_by_user), (True, False), 'named by hand: there, not as Hanami names it')
        half = [_endpoint(True, 'Hanami Microphone', self.CABLE), _endpoint(False, 'CABLE Input', self.CABLE)]
        self.assertEqual(voice.cable_state(half), (True, False), 'both, or it is not renamed')
        others = [_endpoint(False, 'CABLE Input', 'Some Other Driver'),
                  _endpoint(False, 'VoiceMeeter Input', 'VB-Audio VoiceMeeter VAIO'),
                  _endpoint(True, 'CABLE Output', self.CABLE)]
        self.assertEqual(voice.cable_state(others), (False, False), 'its input, by its adapter, not a name')
        with mock.patch.object(voice, 'endpoints', lambda: renamed):
            self.assertTrue(voice.cable_installed())
        with mock.patch.object(voice, 'endpoints', mock.Mock(side_effect=OSError('no audio'))):
            self.assertEqual(voice.cable_state(), (False, False))

    def test_the_real_lists(self):
        """Windows' own lists, read only: no device is opened."""
        self.assertIsInstance(audio.inputs(), list)
        found = voice.endpoints()
        self.assertTrue(found, 'endpoints listed')
        self.assertTrue(all(e.id.startswith('{') and e.name for e in found))
        self.assertTrue(any(e.interface for e in found), 'their adapters read')
        for e in found:
            if e.interface and e.desc:
                self.assertEqual(e.name, f'{e.desc} ({e.interface})', 'what Windows shows: "<desc> (<adapter>)"')
        installed, renamed = voice.cable_state(found)
        self.assertIsInstance(installed, bool)
        self.assertIsInstance(renamed, bool)


class HelperTests(unittest.TestCase):
    """HanamiVoice.exe as VB-CABLE's helper: never started elevated here (ShellExecuteEx is a
    stand-in), --rename-cable never run (subprocess.run is a stand-in)."""

    def setUp(self):
        self.asked = []
        self.answer = {'code': 0, 'ok': True, 'error': 0}

        def shell_execute(pointer):
            info = ctypes.cast(pointer, ctypes.POINTER(voice._ShellExecuteInfo)).contents
            self.asked.append((info.lpVerb, info.lpFile, info.lpParameters, info.lpDirectory))
            if not self.answer['ok']:
                ctypes.set_last_error(self.answer['error'])
                return False
            info.hProcess = 1234
            return True

        self._shell = mock.patch.object(voice, '_shell', mock.Mock(ShellExecuteExW=shell_execute))
        self._shell.start()
        kernel = mock.Mock()
        kernel.GetExitCodeProcess = lambda handle, pointer: setattr(
            ctypes.cast(pointer, ctypes.POINTER(ctypes.wintypes.DWORD)).contents, 'value', self.answer['code'])
        self._kernel = mock.patch.object(voice, '_kernel', kernel)
        self._kernel.start()
        self.exe = WORK / 'helper' / 'HanamiVoice.exe'
        self.exe.parent.mkdir(parents=True, exist_ok=True)
        self.exe.write_bytes(b'MZ')

    def tearDown(self):
        self._kernel.stop()
        self._shell.stop()

    def test_arguments(self):
        for action, flag in (('install', '--install-cable'), ('remove', '--remove-cable'), ('rename', '--rename-cable')):
            self.assertEqual(voice.run_helper(action, self.exe), voice.DONE)
            self.assertEqual(self.asked[-1], ('runas', str(self.exe), flag, str(self.exe.parent)))
        with self.assertRaises(ValueError):
            voice.run_helper('format', self.exe)
        self.assertEqual(voice.run_helper('install', WORK / 'nowhere' / 'HanamiVoice.exe'), voice.NOT_STARTED)
        self.assertEqual(len(self.asked), 3, 'not started without the module')

    def test_answers(self):
        self.answer['code'] = voice.NOT_NAMED
        self.assertEqual(voice.run_helper('install', self.exe), voice.NOT_NAMED)
        self.answer.update(ok=False, error=1223)
        self.assertEqual(voice.run_helper('install', self.exe), voice.CANCELLED, 'the permission refused')
        self.answer.update(error=2)
        self.assertEqual(voice.run_helper('install', self.exe), voice.NOT_STARTED)

    def test_messages(self):
        m = voice.helper_message
        self.assertEqual(m('install', voice.DONE), 'Restart Windows to finish installing VB-CABLE.')
        self.assertEqual(m('install', voice.NOT_NAMED), 'Restart Windows to finish installing VB-CABLE.')
        self.assertEqual(m('remove', voice.DONE), 'Restart Windows to finish removing VB-CABLE.')
        self.assertEqual(m('install', voice.CANCELLED), '')
        self.assertEqual(m('install', voice.FILES_CHANGED),
                         'The VB-CABLE setup files are damaged. Remove noise suppression and install it again.')
        self.assertEqual(m('install', voice.SETUP_FAILED), 'The VB-CABLE setup failed.')
        self.assertEqual(m('install', 99), 'The VB-CABLE setup failed (code 99).')
        self.assertEqual(m('install', voice.NOT_STARTED), 'The VB-CABLE setup did not start.')
        self.assertEqual(m('rename', voice.DONE), '')
        self.assertEqual(m('rename', voice.NOT_NAMED), 'The VB-CABLE devices were not found. Restart Windows and try again.')
        self.assertEqual(m('rename', voice.ACCESS_DENIED), 'The VB-CABLE devices were not renamed (code 26).')
        for action in ('install', 'remove', 'rename'):
            for code in (voice.DONE, voice.NOT_NAMED, voice.FILES_CHANGED, voice.ACCESS_DENIED, 7):
                text = m(action, code)
                self.assertNotRegex(text, r"n't|\bplease\b", 'the suite\'s wording')

    def test_renaming_without_permission(self):
        ran = []

        def run(args, **kw):
            ran.append((args, kw.get('creationflags')))
            return subprocess.CompletedProcess(args, voice.ACCESS_DENIED)
        with mock.patch.object(voice.subprocess, 'run', run):
            self.assertEqual(voice.rename_cable(self.exe), voice.ACCESS_DENIED)
            self.assertEqual(voice.rename_cable(WORK / 'nowhere.exe'), voice.NOT_STARTED)
        self.assertEqual(ran[0][0], [str(self.exe), '--rename-cable'])
        self.assertTrue(ran[0][1] & 0x08000000, 'no window')
        self.assertEqual(self.asked, [], 'never elevated')


class RealHelperTests(unittest.TestCase):
    """The module's real helper, only where it refuses before anything else: a changed pack."""

    @classmethod
    def setUpClass(cls):
        if not MODULE_EXE.is_file():
            raise unittest.SkipTest(f'no HanamiVoice build: {MODULE_EXE}')
        if ctypes.windll.shell32.IsUserAnAdmin():
            raise unittest.SkipTest('elevated: --install-cable would get past its administrator check')

    def test_a_changed_pack_is_refused(self):
        folder = WORK / 'changed-pack'
        shutil.copytree(MODULE_EXE.parent / 'vbcable', folder, dirs_exist_ok=True)
        target = folder / 'vbaudio_cable64_win10.sys'
        data = bytearray(target.read_bytes())
        data[100] ^= 1
        target.write_bytes(bytes(data))
        env = dict(os.environ, HANAMI_VOICE_NO_SETUP='1')
        done = subprocess.run([str(MODULE_EXE), '--install-cable', '--cable-folder', str(folder)], env=env,
                              creationflags=FLAGS, timeout=60)
        self.assertEqual(done.returncode, voice.FILES_CHANGED)
        self.assertEqual(voice.helper_message('install', done.returncode),
                         'The VB-CABLE setup files are damaged. Remove noise suppression and install it again.')


class PendingTests(unittest.TestCase):
    def test_pending_waits_for_a_restart_of_windows(self):
        self.assertEqual(voice.pending(['install', voice.boot_time()]), 'install')
        self.assertEqual(voice.pending(['remove', voice.boot_time() - 30]), 'remove')
        self.assertEqual(voice.pending(['install', voice.boot_time() - 86400]), '', 'Windows has restarted since')
        self.assertEqual(voice.pending(None), '')
        self.assertEqual(voice.pending(['format', voice.boot_time()]), '')


if __name__ == '__main__':
    try:
        p = __import__('ctypes').windll.kernel32
        p.SetPriorityClass(p.GetCurrentProcess(), 0x00004000)          # below normal
    except OSError:
        pass
    unittest.main(verbosity=2)
