"""Desktop autostart, detached launch and singleton lifecycle in temporary profiles."""

import json
import os
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_setup
from reicloud_sync.config import Paths, ConfigError
from reicloud_sync.cleanup import uninstall
from reicloud_sync.tray_control import (
    HEADER, active, autostart_path, desktop_quote, enable, log_path,
    render_autostart, status, tray_lock, tray_lock_path, TrayAlreadyRunning,
)


class TrayControlTests(unittest.TestCase):
    invoke = test_setup.SetupTests.invoke

    def setUp(self):
        test_setup.SetupTests.setUp(self)
        self.paths = Paths.discover()
        self.paths.initialize()

    def test_status_and_disable_work_without_qt_and_do_not_create_stores(self):
        before = set(self.root.rglob('*'))
        with patch('reicloud_sync.tray_control.require_qt', side_effect=AssertionError('Qt loaded')):
            code, output = self.invoke('tray', 'status', '--json')
            self.assertEqual(code, 0, output)
            self.assertFalse(json.loads(output)['enabled'])
            self.assertEqual(self.invoke('tray', 'disable')[0], 0)
        self.assertEqual(before, set(self.root.rglob('*')))

    def test_enable_is_idempotent_and_no_start_is_persistent_only(self):
        with patch('reicloud_sync.tray_control.require_qt'), \
                patch('reicloud_sync.tray_control.start_background') as start:
            self.assertEqual(self.invoke('tray', 'enable', '--no-start')[0], 0)
            first = autostart_path(self.paths).read_text()
            self.assertEqual(self.invoke('tray', 'enable', '--no-start')[0], 0)
            self.assertEqual(autostart_path(self.paths).read_text(), first)
            start.assert_not_called()
        self.assertIn('tray" "--wait-for-tray"', first)
        self.assertNotIn('--background', first)
        self.assertEqual(self.invoke('tray', 'disable')[0], 0)
        self.assertFalse(status(self.paths)['enabled'])

    def test_headless_enable_defers_launch_and_missing_qt_does_not_enable(self):
        with patch('reicloud_sync.tray_control.importlib.util.find_spec', return_value=None):
            self.assertEqual(self.invoke('tray', 'enable', '--no-start')[0], 1)
        self.assertFalse(autostart_path(self.paths).exists())
        with patch('reicloud_sync.tray_control.require_qt'), \
                patch.dict(os.environ, {'DISPLAY': '', 'WAYLAND_DISPLAY': ''}), \
                patch('reicloud_sync.tray_control.start_background') as start:
            self.assertEqual(self.invoke('tray', 'enable')[0], 0)
            start.assert_not_called()
        self.assertTrue(status(self.paths)['enabled'])

    def test_invalid_flag_combinations_fail_without_writes(self):
        before = set(self.root.rglob('*'))
        for args in (('--no-start',), ('enable', '--background'), ('--json',),
                     ('status', '--wait-for-tray')):
            with self.subTest(args=args):
                self.assertEqual(self.invoke('tray', *args)[0], 1)
        self.assertEqual(before, set(self.root.rglob('*')))

    def test_other_profiles_and_unmanaged_entries_are_preserved(self):
        other = Paths(self.root / 'other', self.paths.state, self.paths.cache)
        self.assertNotEqual(autostart_path(self.paths), autostart_path(other))
        target = autostart_path(self.paths)
        target.parent.mkdir(parents=True)
        target.write_text('[Desktop Entry]\nName=Personal entry\n')
        before = target.read_text()
        with patch('reicloud_sync.tray_control.require_qt'):
            self.assertEqual(self.invoke('tray', 'enable', '--no-start')[0], 1)
        self.assertEqual(self.invoke('tray', 'disable')[0], 1)
        self.assertEqual(target.read_text(), before)
        target.unlink()
        outside = self.root / 'outside'
        outside.write_text(HEADER)
        target.symlink_to(outside)
        self.assertEqual(self.invoke('tray', 'disable')[0], 1)
        self.assertTrue(outside.exists())

    def test_profile_singleton_releases_after_exit_without_unlinking_inode(self):
        self.assertFalse(active(self.paths))
        other = Paths(self.root / 'other', self.paths.state, self.paths.cache)
        with tray_lock(self.paths):
            inode = tray_lock_path(self.paths).stat().st_ino
            self.assertTrue(active(self.paths))
            self.assertFalse(active(other))
            with self.assertRaises(TrayAlreadyRunning):
                with tray_lock(self.paths):
                    pass
        self.assertFalse(active(self.paths))
        self.assertEqual(tray_lock_path(self.paths).stat().st_ino, inode)

    def test_uninstall_removes_only_owned_autostart_and_wipe_waits_for_tray(self):
        with patch('reicloud_sync.tray_control.require_qt'):
            enable(self.paths, start=False)
        target = autostart_path(self.paths)
        plan = uninstall(self.paths, dry_run=True)
        self.assertEqual(plan['tray_autostart'], str(target))
        self.assertTrue(target.exists())
        with tray_lock(self.paths):
            with self.assertRaisesRegex(ConfigError, 'Quit the tray'):
                uninstall(self.paths, wipe=True, yes=True)
            self.assertTrue(self.paths.settings.exists())
        uninstall(self.paths)
        self.assertFalse(target.exists())
        self.assertTrue(self.paths.settings.exists())

    def test_background_launch_detaches_and_racing_launch_does_not_duplicate(self):
        script = """
import sys, time
from reicloud_sync.config import Paths
from reicloud_sync.tray_control import tray_lock
config = sys.argv[sys.argv.index('--config-dir') + 1]
with tray_lock(Paths.discover(config)):
    time.sleep(30)
"""
        real_popen = subprocess.Popen
        processes = []

        def spawn(*args, **kwargs):
            self.assertTrue(kwargs['start_new_session'])
            process = real_popen(*args, **kwargs)
            processes.append(process)
            return process

        try:
            with patch('reicloud_sync.tray_control.require_qt'), \
                    patch.dict(os.environ, {'DISPLAY': ':test'}), \
                    patch('reicloud_sync.tray_control.current_command', return_value=[sys.executable, '-c', script]), \
                    patch('reicloud_sync.tray_control.subprocess.Popen', side_effect=spawn):
                code, output = self.invoke('tray', '--background')
                self.assertEqual(code, 0, output)
                self.assertTrue(active(self.paths))
                self.assertEqual(self.invoke('tray', '--background')[0], 0)
                self.assertEqual(len(processes), 1)
                self.assertEqual(log_path(self.paths).stat().st_mode & 0o777, 0o600)
        finally:
            for process in processes:
                process.terminate()
                process.wait(timeout=5)
        self.assertFalse(active(self.paths))

    def test_desktop_entry_validates_and_escaping_does_not_inject_fields(self):
        for character in ('\n', '\r', '\t', '\x00'):
            with self.assertRaises(ConfigError):
                desktop_quote('bad' + character)
        if not shutil.which('desktop-file-validate'):
            self.skipTest('desktop-file-validate is unavailable')
        odd = Paths(self.root / ('spaces % "$' + chr(96) + '\\ profile'), self.paths.state, self.paths.cache)
        entry = self.root / 'tray.desktop'
        entry.write_text(render_autostart(odd))
        result = subprocess.run(['desktop-file-validate', str(entry)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_desktop_exec_round_trip_preserves_paths_and_profile_environment(self):
        if not shutil.which('gio'):
            self.skipTest('gio is unavailable')
        import time

        report = self.root / 'arguments.json'
        script = self.root / 'record.py'
        script.write_text(
            'import json, os, sys\nfrom pathlib import Path\n'
            f'Path({str(report)!r}).write_text(json.dumps([sys.argv[1:], '
            'os.environ["XDG_STATE_HOME"], os.environ["XDG_CACHE_HOME"]]))\n')
        odd = Paths(self.root / ('odd % "$' + chr(96) + '\\ profile'), self.paths.state, self.paths.cache)
        with patch('reicloud_sync.tray_control.current_command', return_value=[sys.executable, str(script)]):
            entry = self.root / 'roundtrip.desktop'
            entry.write_text(render_autostart(odd))
        result = subprocess.run(['gio', 'launch', str(entry)], capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        deadline = time.monotonic() + 3
        while not report.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(report.exists(), result.stderr)
        arguments, state, cache = json.loads(report.read_text())
        self.assertEqual(arguments, ['--config-dir', str(odd.config), 'tray', '--wait-for-tray'])
        self.assertEqual(state, str(odd.state.parent))
        self.assertEqual(cache, str(odd.cache.parent))

    def test_wipe_removes_owned_background_logs_and_preserves_other_profile(self):
        other = Paths(self.root / 'other', self.paths.state, self.paths.cache)
        own = log_path(self.paths)
        other_log = log_path(other)
        own.parent.mkdir(parents=True, exist_ok=True)
        own.write_text('owned')
        own.with_suffix('.log.1').write_text('owned backup')
        other_log.write_text('other profile')
        uninstall(self.paths, wipe=True, yes=True)
        self.assertFalse(own.exists())
        self.assertFalse(own.with_suffix('.log.1').exists())
        self.assertEqual(other_log.read_text(), 'other profile')

    def test_failed_launch_keeps_future_autostart_and_reports_current_failure(self):
        settings = self.paths.settings.read_bytes()
        with patch('reicloud_sync.tray_control.require_qt'), \
                patch.dict(os.environ, {'DISPLAY': ':test'}), \
                patch('reicloud_sync.tray_control.current_command',
                      return_value=[sys.executable, '-c', 'raise SystemExit(3)']):
            code, output = self.invoke('tray', 'enable')
        self.assertEqual(code, 1, output)
        self.assertIn('Tray exited during startup', output)
        self.assertIn(str(log_path(self.paths)), output)
        self.assertTrue(status(self.paths)['enabled'])
        self.assertFalse(active(self.paths))
        self.assertEqual(self.paths.settings.read_bytes(), settings)
