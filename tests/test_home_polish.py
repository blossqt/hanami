"""Home layout, discovery, app status and safe actions. Offscreen and no app controller."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

WORK = Path(tempfile.mkdtemp(prefix='hanami-home-'))
os.environ.update(QT_QPA_PLATFORM='offscreen', HANAMI_SETTINGS=str(WORK / 'hanami.ini'),
                  HANAMI_FEEL_LOG=str(WORK / 'feel.log'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

qt = QApplication.instance() or QApplication([])

from hanami.ui.launcher import CardState, LauncherWindow  # noqa: E402


class HomeTests(unittest.TestCase):
    def setUp(self):
        self.window = LauncherWindow()
        self.addCleanup(self.window.close)
        self.addCleanup(self.window.deleteLater)
        self.home = self.window.home
        self.window.resize(910, 520)
        self.window.show()
        self.window.go_home()
        self.refresh()

    def refresh(self):
        self.home.refresh()
        for _ in range(3):
            qt.processEvents()

    def set_state(self, name='Grabbit', **kwargs):
        self.window.cards[name].show_state(CardState(exe=Path('Example.exe'), **kwargs))
        self.refresh()

    def shown(self):
        return [self.home.tiles[n] for n in self.home.names if self.home.tiles[n].isVisible()]

    def test_first_launch_describes_each_app_and_opens_details(self):
        self.assertTrue(self.home.discover)
        self.assertFalse(self.home.notice.isVisible())
        labels = {tile.status.text() for tile in self.shown()}
        self.assertEqual(len(labels), len(self.home.names))
        self.assertNotIn('View app', labels)
        self.assertTrue(all('View details' in tile.accessibleDescription() for tile in self.shown()))
        opened = []
        self.window.manage_apps.connect(opened.append)
        self.home.tiles['Keyglow'].click()
        self.assertEqual(opened, ['Keyglow'])

    def test_compact_pages_and_reflow(self):
        self.window.resize(560, 400)
        self.refresh()
        self.assertTrue(self.home.page_count.isVisible())
        self.assertEqual(self.home.page_count.text(), '1 of 2')
        self.assertFalse(self.home.previous.isEnabled())
        self.assertTrue(self.home.next_page.isEnabled())
        first = self.shown()
        self.home.next_page.click()
        self.assertEqual(self.home.page_count.text(), '2 of 2')
        self.assertFalse(self.home.next_page.isEnabled())
        self.assertTrue(self.home.previous.isEnabled())
        self.assertEqual([tile.name for tile in first + self.shown()], self.home.names)
        self.window.resize(910, 520)
        self.refresh()
        self.assertEqual(self.home.offset, 0)
        self.assertFalse(self.home.page_count.isVisible())
        self.assertEqual(len(self.shown()), len(self.home.names))

    def test_tile_order_and_bounds(self):
        for name in self.window.cards:
            self.set_state(name)
        self.home.move_pin('Dockline', 'Keytap')
        self.assertEqual(self.home.names[0], 'Dockline')
        for size in ((560, 400), (910, 520), (880, 620), (1200, 760)):
            self.window.resize(*size)
            self.refresh()
            visible = self.shown()
            chain = []
            item = self.home.all_apps
            while True:
                item = item.nextInFocusChain()
                if item is self.home.all_apps:
                    break
                if item in visible and item.focusPolicy() & Qt.TabFocus:
                    chain.append(item)
            self.assertEqual(chain, visible)
            for idx, tile in enumerate(visible):
                self.assertTrue(self.home.grid.rect().contains(tile.geometry()))
                for previous in visible[:idx]:
                    self.assertFalse(tile.geometry().intersects(previous.geometry()))

    def test_failed_check_can_retry_without_install(self):
        checks, installs, opens = [], [], []
        self.window.check_app.connect(checks.append)
        self.window.install_app.connect(installs.append)
        self.window.open_app.connect(opens.append)
        self.set_state(running=True, update=True, check_failed=True, problem='private details')
        self.assertIn('Could not check', self.home.headline.text())
        self.assertNotIn('private details', self.home.action.accessibleDescription())
        self.assertIn('still running', self.home.detail.text())
        self.assertEqual(self.home.action.text(), 'Retry')
        self.home.action.click()
        self.home.tiles['Grabbit'].click()
        self.assertEqual(checks, ['Grabbit'])
        self.assertEqual(installs, [])
        self.assertEqual(opens, ['Grabbit'])
        self.set_state(running=True)
        self.assertFalse(self.home.notice.isVisible())

    def test_retry_shows_activity_and_reenables_after_failure(self):
        self.set_state(check_failed=True, problem='network')
        card = self.window.cards['Grabbit']
        card.show_note('Checking for updates')
        self.refresh()
        self.assertIn('Checking for Grabbit', self.home.headline.text())
        self.assertFalse(self.home.action.isEnabled())
        card.show_note('network', 6000)
        self.refresh()
        self.assertTrue(self.home.action.isEnabled())
        self.assertEqual(self.home.action.text(), 'Retry')
        self.assertNotIn('network', self.home.action.accessibleDescription())

    def test_other_failures_only_offer_review(self):
        details, installs = [], []
        self.window.manage_apps.connect(details.append)
        self.window.install_app.connect(installs.append)
        self.set_state(problem='private details', update=True)
        self.assertEqual(self.home.action.text(), 'Review')
        self.assertNotIn('private details', self.home.action.accessibleDescription())
        self.home.action.click()
        self.assertEqual(details, ['Grabbit'])
        self.assertEqual(installs, [])

    def test_busy_status_and_close_instructions(self):
        self.window.resize(560, 400)
        self.set_state('Homework Hub', busy='download', done=567, total=1000)
        self.assertIn('56%', self.home.detail.text())
        self.assertIn('56%', self.home.tiles['Homework Hub'].status.text())
        for phase in ('unpack', 'quit', 'check'):
            self.set_state('Homework Hub', busy=phase, done=1000, total=1000)
            self.assertNotIn('100%', self.home.detail.text())
            if phase == 'quit':
                self.assertIn('Close Homework Hub', self.home.detail.text())
            self.assertTrue(self.home.rect().contains(self.home.notice.geometry()))
            self.assertFalse(self.home.grid.geometry().intersects(self.home.notice.geometry()))
            self.assertTrue(self.home.notice.rect().contains(self.home.action.geometry()))

    def test_notice_tracks_tile_bottom_and_latest_action(self):
        self.window.resize(880, 620)
        installs = []
        self.window.install_app.connect(installs.append)
        self.set_state(update=True, latest='1.2')
        self.assertLessEqual(self.home.notice.y() - self.home.grid.geometry().bottom(), 18)
        self.home.action.click()
        self.assertEqual(installs, ['Grabbit'])
        self.set_state('Keytap', update=True, latest='1.1')
        self.assertEqual(self.home.headline.text(), '2 updates available')
        self.home.action.click()
        self.assertEqual(self.window.category, 'Updates')
        self.assertEqual(installs, ['Grabbit'])


if __name__ == '__main__':
    unittest.main()
