"""Offline Windows setup compatibility with Hanami's existing update readers."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'build'), str(ROOT / 'app')]
import release
import setup_payload
from hanami import catalog, installer


class SetupTest(unittest.TestCase):
    def test_installer_is_an_update_and_supports_ranges(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            package = root / 'source.zip'
            data = {'Hanami.exe': b'app', 'folder/blank': b'', 'folder/petal.txt': b'petal' * 400}
            with zipfile.ZipFile(package, 'w', zipfile.ZIP_DEFLATED) as z:
                for name, value in data.items():
                    z.writestr('Hanami/' + name, value)
            exe = root / 'Hanami-Setup.exe'
            exe.write_bytes(b'MZ' + package.read_bytes() + bytes(70000))
            setup_payload.expose_archive(exe, package)
            staged = installer.stage(catalog.HANAMI, exe, staged=root / 'staged')
            index = json.loads(release.list_files(exe).read_text(encoding='utf8'))
            self.assertEqual({entry['name'] for entry in index['files']}, set(data))
            for item in index['files']:
                import zlib
                start = item['at']
                raw = exe.read_bytes()[start:start + item['packed']]
                content = zlib.decompress(raw, -15)
                self.assertEqual(content, data[item['name']])
                self.assertEqual((staged / item['name']).read_bytes(), content)
                self.assertEqual(hashlib.sha256(content).hexdigest(), item['sha256'])

    def test_refuses_missing_payload(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            package = root / 'source.zip'
            with zipfile.ZipFile(package, 'w') as z:
                z.writestr('Hanami/Hanami.exe', b'expected')
            exe = root / 'setup.exe'
            exe.write_bytes(b'MZ' + bytes(512))
            with self.assertRaises(ValueError):
                setup_payload.expose_archive(exe, package)
            self.assertEqual(exe.stat().st_size, 514)


if __name__ == '__main__':
    unittest.main()
