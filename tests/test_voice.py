r"""Noise suppression (voice.py): the memory it shares with its engine, starting, stopping and
watching the engine, VB-CABLE's state and its setup's checks.

    %LOCALAPPDATA%\HanamiBuild\venv\Scripts\python.exe tests\test_voice.py

No test opens a microphone, plays a sound, starts the engine with --run or runs VB-CABLE's setup:
the engine is a stand-in (fake_voice_engine.py) speaking the same memory, under a name of the
test's own - never Local\HanamiVoice. The real engine is run only with --simulate (no device), to
prove the memory's layout is the one it reads and writes; it is built into a temporary folder
(or HANAMI_VOICE_TEST_EXE names one built already).
"""

import array
import hashlib
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
import zipfile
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
CABLE_ZIP = Path(os.environ.get('LOCALAPPDATA', '')) / 'HanamiBuild' / 'downloads' / 'VBCABLE_Driver_Pack46.zip'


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
        exe = os.environ.get('HANAMI_VOICE_TEST_EXE')
        if exe:
            cls.exe = Path(exe)
        else:
            out = WORK / 'engine'
            r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                                str(ROOT / 'voice' / 'build.ps1'), '-Out', str(out)],
                               capture_output=True, text=True, creationflags=FLAGS, timeout=1500)
            if r.returncode != 0:
                raise RuntimeError('the engine did not build:\n' + r.stdout + r.stderr)
            cls.exe = out / 'HanamiVoice.exe'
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
                         'The noise model did not load. Reinstall Hanami.')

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
        self.assertEqual(voice.status_line(True, False, True, engine), 'Not in this build of Hanami.')
        self.assertEqual(voice.status_line(False, True, False, engine), 'VB-CABLE is not installed.')
        self.assertEqual(voice.status_line(False, True, True, engine), 'Off.')
        self.assertEqual(voice.status_line(True, True, True, engine), 'Starting.')


class DeviceTests(unittest.TestCase):
    def test_vb_audio_devices_are_no_microphone_to_choose(self):
        found = [audio.Output('a', 'Wireless Mic Rx'), audio.Output('b', 'CABLE Output (VB-Audio Virtual Cable)'),
                 audio.Output('c', 'VoiceMeeter Out B1 (VB-Audio VoiceMeeter VAIO)')]
        with mock.patch.object(audio, 'inputs', lambda: found):
            self.assertEqual([m.name for m in voice.microphones()], ['Wireless Mic Rx'])

    def test_vb_cable_is_its_input(self):
        with mock.patch.object(audio, 'outputs', lambda: [audio.Output('x', 'CABLE Input (VB-Audio Virtual Cable)')]):
            self.assertTrue(voice.cable_installed())
        with mock.patch.object(audio, 'outputs', lambda: [audio.Output('x', 'Speakers (Realtek(R) Audio)')]):
            self.assertFalse(voice.cable_installed())

    def test_the_real_lists(self):
        """Windows' own lists, read only: no device is opened."""
        self.assertIsInstance(audio.inputs(), list)
        self.assertIsInstance(voice.cable_installed(), bool)


class SetupTests(unittest.TestCase):
    """VB-CABLE's setup is never run: only what comes before it is."""

    def setUp(self):
        self._shell = mock.patch.object(voice, '_shell', mock.Mock(side_effect=AssertionError('the setup ran')))
        self._shell.start()
        self.folder = Path(tempfile.mkdtemp(prefix='hvcable-', dir=tempfile.gettempdir()))

    def tearDown(self):
        self._shell.stop()
        shutil.rmtree(self.folder, ignore_errors=True)

    def test_not_in_this_build(self):
        self.assertEqual(voice.run_setup('install', self.folder), 'This build of Hanami does not include VB-CABLE.')
        self.assertFalse(voice.cable_bundled(self.folder))

    def test_changed_files_are_not_run(self):
        (self.folder / voice.CABLE_SETUP).write_bytes(b'MZ not the setup')
        self.assertTrue(voice.cable_bundled(self.folder))
        self.assertEqual(voice.run_setup('install', self.folder),
                         'The VB-CABLE setup files are damaged. Reinstall Hanami.')
        self.assertEqual(voice.run_setup('remove', self.folder),
                         'The VB-CABLE setup files are damaged. Reinstall Hanami.')
        with self.assertRaises(ValueError):
            voice.run_setup('format', self.folder)

    @unittest.skipUnless(CABLE_ZIP.is_file(), 'the VB-CABLE pack has not been downloaded')
    def test_the_pinned_pack(self):
        with zipfile.ZipFile(CABLE_ZIP) as pack:
            self.assertEqual(sorted(pack.namelist(), key=str.lower), sorted(voice.CABLE_FILES, key=str.lower),
                             'every file of the pack is pinned')
            pack.extractall(self.folder)
        self.assertTrue(voice.verify_cable(self.folder))
        sys_file = self.folder / 'vbaudio_cable64_win10.sys'
        data = bytearray(sys_file.read_bytes())
        data[100] ^= 1
        sys_file.write_bytes(bytes(data))
        self.assertFalse(voice.verify_cable(self.folder), 'one changed byte')
        self.assertEqual(voice.run_setup('install', self.folder),
                         'The VB-CABLE setup files are damaged. Reinstall Hanami.')
        sys_file.unlink()
        self.assertFalse(voice.verify_cable(self.folder), 'one missing file')
        build = (ROOT / 'build' / 'build_app.ps1').read_text(encoding='utf-8')
        self.assertIn(hashlib.sha256(CABLE_ZIP.read_bytes()).hexdigest(), build, 'the pack build_app.ps1 pins')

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
