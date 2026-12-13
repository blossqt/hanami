r"""What Hanami does at sign-in before Qt loads (early.py).

    %LOCALAPPDATA%\HanamiBuild\venv\Scripts\python.exe tests\test_early.py
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
import winreg
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))

from PySide6.QtCore import QSettings  # noqa: E402

from hanami import early  # noqa: E402

KEY = r'Software\HanamiTests\Early'


def _delete_tree(root, path):
    try:
        with winreg.OpenKey(root, path) as key:
            while True:
                try:
                    child = winreg.EnumKey(key, 0)
                except OSError:
                    break
                _delete_tree(root, path + '\\' + child)
        winreg.DeleteKey(root, path)
    except OSError:
        pass


class ChosenTest(unittest.TestCase):
    """early.chosen reads what Settings (QSettings) wrote, straight from the registry."""

    def setUp(self):
        self.addCleanup(_delete_tree, winreg.HKEY_CURRENT_USER, r'Software\HanamiTests')
        self.store = QSettings('HanamiTests', 'Early')
        self.folder = Path(tempfile.mkdtemp())

    def test_the_chosen_apps_and_their_exes(self):
        keytap = self.folder / 'Keytap.exe'
        keytap.write_bytes(b'')
        self.store.setValue('startup/apps', json.dumps(['Keytap', 'Nonesuch']))
        self.store.setValue('apps/Keytap/exe', str(keytap))
        self.store.sync()
        self.assertEqual(early.chosen(KEY), [('Keytap', keytap)])

    def test_nothing_chosen(self):
        self.assertEqual(early.chosen(KEY), [])
        self.store.setValue('startup/apps', 'not json')
        self.store.sync()
        self.assertEqual(early.chosen(KEY), [])

    def test_only_at_sign_in(self):
        self.assertEqual(early.start_chosen(['Hanami.exe']), [])

    def test_marks(self):
        early.mark('a step')
        self.assertEqual(early.marks[-1][0], 'a step')
        self.assertGreaterEqual(early.marks[-1][1], 0)
        self.assertLess(early.marks[-1][1], 3600)          # counted from this process's creation


class LightTest(unittest.TestCase):
    def test_early_loads_no_qt(self):
        """It runs before Qt loads, so it must not load Qt itself."""
        code = ('import sys; sys.path.insert(0, %r); from hanami import early; early.chosen(); '
                'early.start_chosen(["x"]); print("PySide6" in sys.modules)' % str(ROOT / 'app'))
        done = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.stdout.strip(), 'False', done.stderr)


if __name__ == '__main__':
    os.environ.pop('HANAMI_SETTINGS', None)
    unittest.main()
