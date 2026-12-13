r"""Starting with Windows through a sign-in task (suitestart.py), not the Run key's slow queue.

    %LOCALAPPDATA%\HanamiBuild\venv\Scripts\python.exe tests\test_suitestart.py

The Run key is a test key of its own here. Most tests stand in for schtasks; RealTaskTest makes,
reads and removes one real task (named "HanamiTest ..."), which starts nothing but `python -c pass`.
"""

import os
import re
import subprocess
import sys
import tempfile
import unittest
import winreg
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))

from hanami import suitestart  # noqa: E402

TEST_KEY = r'Software\HanamiTests\Run'


class FakeScheduler:
    """schtasks, as far as suitestart uses it: tasks kept here by name."""

    def __init__(self, can_make=True):
        self.tasks: dict[str, str] = {}
        self.can_make = can_make
        self.calls: list[tuple] = []

    def __call__(self, *args):
        self.calls.append(args)
        verb, name = args[0], args[2]
        if verb == '/Query':
            if name in self.tasks:
                return subprocess.CompletedProcess(args, 0, self.tasks[name], '')
            return subprocess.CompletedProcess(args, 1, '', 'ERROR: The system cannot find the file specified.')
        if verb == '/Create':
            if not self.can_make:
                return subprocess.CompletedProcess(args, 1, '', 'ERROR: Access is denied.')
            self.tasks[name] = Path(args[4]).read_text(encoding='utf-16')
            return subprocess.CompletedProcess(args, 0, 'SUCCESS', '')
        if verb == '/Delete':
            self.tasks.pop(name, None)
            return subprocess.CompletedProcess(args, 0, '', '')
        raise AssertionError(args)


class SwitchTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.exe = Path(self.folder) / 'Tester.exe'
        self.exe.write_bytes(b'')
        self.scheduler = FakeScheduler()
        patches = [mock.patch.object(suitestart, 'RUN_KEY', TEST_KEY),
                   mock.patch.object(suitestart, '_schtasks', self.scheduler),
                   mock.patch.object(suitestart, 'command',
                                     lambda args=(): (str(self.exe), list(args), self.folder)),
                   mock.patch.dict(os.environ, {'SUITESTART_ANY': '1'})]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self._clear_key)

    def _clear_key(self):
        for key in (TEST_KEY, TEST_KEY.rsplit('\\', 1)[0]):     # its Run key, then Software\HanamiTests
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
            except OSError:
                pass

    def _run_entry(self, value):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, TEST_KEY) as key:
            winreg.SetValueEx(key, 'Tester', 0, winreg.REG_SZ, value)

    def test_turning_on_makes_a_task_and_no_run_entry(self):
        self.assertFalse(suitestart.is_on('Tester'))
        self.assertTrue(suitestart.turn_on('Tester', ('--startup',)))
        self.assertTrue(suitestart.is_on('Tester'))
        self.assertIsNone(suitestart.run_entry('Tester'))
        xml = self.scheduler.tasks['Tester at sign-in']
        self.assertIn('<LogonTrigger>', xml)
        self.assertIn('<Priority>4</Priority>', xml)              # not a task's below-normal default
        self.assertIn('<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>', xml)
        self.assertIn('<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>', xml)
        self.assertIn('<RunLevel>LeastPrivilege</RunLevel>', xml)
        self.assertNotIn('<Delay>', xml)
        self.assertEqual(suitestart.task_program('Tester'), (str(self.exe), '--startup'))

    def test_turning_on_again_leaves_a_task_that_points_here(self):
        suitestart.turn_on('Tester', ('--startup',))
        made = sum(call[0] == '/Create' for call in self.scheduler.calls)
        suitestart.turn_on('Tester', ('--startup',))
        self.assertEqual(sum(call[0] == '/Create' for call in self.scheduler.calls), made)

    def test_turning_off_removes_both(self):
        suitestart.turn_on('Tester')
        self._run_entry(f'"{self.exe}"')
        suitestart.turn_off('Tester')
        self.assertFalse(suitestart.is_on('Tester'))
        self.assertEqual(self.scheduler.tasks, {})

    def test_no_task_here_falls_back_to_the_run_key(self):
        self.scheduler.can_make = False
        self.assertFalse(suitestart.turn_on('Tester', ('--startup',)))
        self.assertEqual(suitestart.run_entry('Tester'), f'{self.exe} --startup')
        self.assertTrue(suitestart.is_on('Tester'))

    def test_refresh_moves_this_copys_run_entry_to_a_task(self):
        self._run_entry(f'"{self.exe}" --startup')
        suitestart.refresh('Tester', ('--startup',))
        self.assertIsNone(suitestart.run_entry('Tester'))
        self.assertIn('Tester at sign-in', self.scheduler.tasks)

    def test_refresh_takes_over_an_entry_whose_program_is_gone(self):
        self._run_entry(r'"C:\nowhere\old scratch\Tester.exe"')
        suitestart.refresh('Tester')
        self.assertIsNone(suitestart.run_entry('Tester'))
        self.assertEqual(suitestart.task_program('Tester'), (str(self.exe), ''))

    def test_refresh_leaves_another_copys_entry_be(self):
        other = Path(self.folder) / 'other' / 'Tester.exe'
        other.parent.mkdir()
        other.write_bytes(b'')
        self._run_entry(f'"{other}"')
        suitestart.refresh('Tester')
        self.assertEqual(suitestart.run_entry('Tester'), f'"{other}"')
        self.assertEqual(self.scheduler.tasks, {})

    def test_refresh_points_a_gone_copys_task_here(self):
        with mock.patch.object(suitestart, 'command',
                               lambda args=(): (r'C:\gone\Tester.exe', list(args), r'C:\gone')):
            suitestart.turn_on('Tester')
        suitestart.refresh('Tester', ('--startup',))
        self.assertEqual(suitestart.task_program('Tester'), (str(self.exe), '--startup'))

    def test_refresh_does_nothing_when_it_is_off(self):
        suitestart.refresh('Tester')
        self.assertEqual(self.scheduler.tasks, {})
        self.assertIsNone(suitestart.run_entry('Tester'))

    def test_a_console_run_leaves_the_sign_in_entry_be(self):
        self._run_entry(f'"{self.exe}"')
        with mock.patch.dict(os.environ, {'SUITESTART_ANY': ''}):
            suitestart.refresh('Tester')
        self.assertEqual(suitestart.run_entry('Tester'), f'"{self.exe}"')

    def test_program_of_a_command_line(self):
        self.assertEqual(suitestart.program_of(r'"C:\a b\x.exe" --startup'), r'C:\a b\x.exe')
        self.assertEqual(suitestart.program_of(r'C:\ab\x.exe --startup'), r'C:\ab\x.exe')


class RealTaskTest(unittest.TestCase):
    """One real task, made unelevated as each app makes its own, read back and removed."""

    def test_a_real_sign_in_task(self):
        folder = tempfile.mkdtemp()
        with mock.patch.object(suitestart, 'TASK_PREFIX', 'HanamiTest '), \
                mock.patch.object(suitestart, 'RUN_KEY', TEST_KEY), \
                mock.patch.object(suitestart, 'command',
                                  lambda args=(): (sys.executable, ['-c', 'pass', *args], folder)):
            try:
                self.assertTrue(suitestart.turn_on('Tester', ('--startup',)))
                self.assertEqual(suitestart.task_program('Tester'), (sys.executable, '-c pass --startup'))
                shown = subprocess.run(['schtasks', '/Query', '/TN', 'HanamiTest Tester at sign-in', '/XML'],
                                       capture_output=True, text=True).stdout
                self.assertTrue(re.search(r'<Priority>4</Priority>', shown))
                self.assertIn('<LogonTrigger>', shown)
                self.assertTrue(suitestart.is_on('Tester'))
            finally:
                suitestart.turn_off('Tester')
                SwitchTest._clear_key(self)
            self.assertFalse(suitestart.is_on('Tester'))


if __name__ == '__main__':
    unittest.main()
