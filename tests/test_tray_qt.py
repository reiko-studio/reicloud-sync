"""Optional offscreen Qt checks for rendering and asynchronous status polling."""

import importlib.util
import unittest
from unittest.mock import patch

import test_setup

HAS_QT = importlib.util.find_spec('PySide6') is not None


@unittest.skipUnless(HAS_QT, 'Install the tray extra to run Qt tests')
class TrayQtTests(unittest.TestCase):
    setUp = test_setup.SetupTests.setUp

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def monitor(self):
        from reicloud_sync.config import Paths
        from reicloud_sync.tray import TrayMonitor
        paths = Paths.discover()
        paths.initialize()
        monitor = TrayMonitor(paths, self.app)
        self.addCleanup(monitor.close)
        return monitor

    def test_every_state_renders_at_small_and_large_sizes(self):
        from reicloud_sync.tray import status_icon, COLORS
        for state in COLORS:
            icon = status_icon(state)
            for size in (16, 22, 32, 64):
                with self.subTest(state=state, size=size):
                    pixmap = icon.pixmap(size, size)
                    self.assertFalse(pixmap.isNull())
                    self.assertGreater(pixmap.width(), 0)

    def test_poll_reads_cli_without_creating_sync_history(self):
        from PySide6.QtCore import QEventLoop, QTimer
        monitor = self.monitor()
        loop = QEventLoop()
        deadline = QTimer()
        deadline.setSingleShot(True)
        deadline.timeout.connect(loop.quit)
        monitor.process.finished.connect(loop.quit)
        monitor.refresh()
        deadline.start(5000)
        loop.exec()
        deadline.stop()
        self.assertEqual(monitor.snapshot.title, 'No sync jobs configured')
        self.assertFalse((monitor.paths.state / 'pairs').exists())

    def test_menu_shows_plain_text_and_contextual_actions(self):
        from reicloud_sync.tray_status import summarize
        monitor = self.monitor()
        monitor.update(summarize([dict(name='notes', phase='ready', runner_active=True,
                                       active=False, filters_pending=True)]))
        self.assertEqual(monitor.snapshot.state, 'attention')
        actions = monitor.menu.actions()
        self.assertFalse(actions[0].isEnabled())
        details = actions[1].menu().actions()
        self.assertIn('Review exclusions…', [action.text() for action in details if action.isEnabled()])
        self.assertNotIn('Preview retry…', [action.text() for action in details])
        self.assertIn('\n', monitor.tray.toolTip())
        self.assertNotIn('<qt>', monitor.tray.toolTip())
        self.assertNotIn('<br>', monitor.tray.toolTip())
        self.assertEqual(actions[-1].text(), 'Quit status indicator')
        self.assertTrue(actions[-1].isEnabled())

    def test_no_display_fails_before_constructing_qapplication(self):
        from reicloud_sync.config import ConfigError, Paths
        from reicloud_sync.tray import run_tray
        with patch.dict('os.environ', {'DISPLAY': '', 'WAYLAND_DISPLAY': ''}):
            with patch('reicloud_sync.tray.QApplication') as application:
                with self.assertRaisesRegex(ConfigError, 'graphical desktop'):
                    run_tray(Paths.discover())
                application.assert_not_called()


    def test_missing_tray_host_has_actionable_error(self):
        from reicloud_sync.config import ConfigError, Paths
        from reicloud_sync.tray import run_tray
        with patch.dict('os.environ', {'DISPLAY': ':test'}):
            with patch('reicloud_sync.tray.QApplication', return_value=self.app):
                with patch('reicloud_sync.tray.QSystemTrayIcon.isSystemTrayAvailable', return_value=False):
                    with self.assertRaisesRegex(ConfigError, 'No system tray'):
                        paths = Paths.discover()
                        paths.initialize()
                        run_tray(paths)

    def test_status_reader_follows_replaced_tool_launcher(self):
        import json
        import sys
        from PySide6.QtCore import QEventLoop, QTimer

        stable = self.root / 'reicloud'
        first = self.root / 'first'
        second = self.root / 'second'
        for script in (first, second):
            payload = json.dumps([{'name': script.name, 'phase': 'ready', 'runner_active': False}])
            script.write_text(f'#!{sys.executable}\nprint({payload!r})\n')
            script.chmod(0o755)
        stable.symlink_to(first)
        with patch('reicloud_sync.tray.current_command', return_value=[str(stable)]):
            monitor = self.monitor()
        for expected in ('first', 'second'):
            if expected == 'second':
                stable.unlink()
                stable.symlink_to(second)
                first.unlink()
            loop = QEventLoop()
            timeout = QTimer()
            timeout.setSingleShot(True)
            timeout.timeout.connect(loop.quit)
            monitor.process.finished.connect(loop.quit)
            monitor.refresh()
            timeout.start(5000)
            loop.exec()
            timeout.stop()
            monitor.process.finished.disconnect(loop.quit)
            self.assertEqual(monitor.snapshot.jobs[0].name, expected)

    def test_duplicate_foreground_launch_exits_without_creating_qt_application(self):
        from reicloud_sync.config import Paths
        from reicloud_sync.tray import run_tray
        from reicloud_sync.tray_control import tray_lock
        paths = Paths.discover()
        paths.initialize()
        with patch.dict('os.environ', {'DISPLAY': ':test'}), tray_lock(paths):
            with patch('reicloud_sync.tray.QApplication') as application:
                self.assertEqual(run_tray(paths), 0)
                application.assert_not_called()

    def test_desktop_startup_waits_for_host_and_bounds_missing_host(self):
        from unittest.mock import MagicMock
        from reicloud_sync.config import Paths
        from reicloud_sync.tray import run_event_loop

        for available, elapsed, expected in ((True, 1, 0), (False, 61, 1)):
            with self.subTest(available=available):
                app, timer, monitor = MagicMock(), MagicMock(), MagicMock()

                def event_loop():
                    timer.timeout.connect.call_args.args[0]()
                    return expected

                app.exec.side_effect = event_loop
                with patch('reicloud_sync.tray.QApplication', return_value=app), \
                        patch('reicloud_sync.tray.QTimer', return_value=timer), \
                        patch('reicloud_sync.tray.TrayMonitor', return_value=monitor), \
                        patch('reicloud_sync.tray.QSystemTrayIcon.isSystemTrayAvailable', side_effect=[False, available]), \
                        patch('reicloud_sync.tray.time.monotonic', side_effect=[0, elapsed]):
                    self.assertEqual(run_event_loop(Paths.discover(), wait_for_tray=True), expected)
                if available:
                    app.exit.assert_not_called()
                else:
                    app.exit.assert_called_once_with(1)
                timer.stop.assert_called()
