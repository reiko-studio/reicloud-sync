"""Stable CLI links must survive removal of the original tool environment."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_setup
from reicloud_sync.runtime import current_command, launcher_python
from reicloud_sync.service import render_unit, unit_path, installed_command, installed_python
from reicloud_sync.config import Paths


class RuntimeTests(unittest.TestCase):
    setUp = test_setup.SetupTests.setUp

    def tool(self, name):
        directory = self.root / name / 'bin'
        directory.mkdir(parents=True)
        python = directory / 'python'
        python.symlink_to(sys.executable)
        script = directory / 'reicloud'
        script.write_text(f'#!{python}\nimport json, sys\nprint(json.dumps([{name!r}, sys.argv[1:]]))\n')
        script.chmod(0o755)
        return python, script

    def test_stable_link_survives_reinstall_and_old_environment_removal(self):
        first_python, first = self.tool('first')
        second_python, second = self.tool('second')
        stable = self.root / '.local' / 'bin' / 'reicloud'
        stable.parent.mkdir(parents=True)
        stable.symlink_to(first)
        paths = Paths.discover()
        paths.initialize()
        with patch('reicloud_sync.runtime.Path.home', return_value=self.root), \
                patch('reicloud_sync.runtime.sys.executable', str(first_python)):
            command = current_command()
            content = render_unit(paths, jobs=3, watching=True)
        self.assertEqual(command, [str(stable)])
        self.assertNotIn(str(first_python), content)
        self.assertIn('Type=exec', content)
        self.assertIn('"3" "--watch"', content)
        unit = unit_path(paths)
        unit.parent.mkdir(parents=True)
        unit.write_text(content)
        self.assertEqual(installed_python(paths), first_python)
        args = installed_command(paths)
        self.assertEqual(json.loads(subprocess.check_output(args, text=True))[0], 'first')

        # Only the CLI link changes during replacement. Keep the original
        # generated unit and remove the old interpreter, just as rpy does.
        stable.unlink()
        stable.symlink_to(second)
        shutil.rmtree(first.parent.parent)
        self.assertEqual(installed_python(paths), second_python)
        result = json.loads(subprocess.check_output(installed_command(paths), text=True))
        self.assertEqual(result, ['second', ['--config-dir', str(paths.config), 'run', '--jobs', '3', '--watch']])

    def test_another_environment_on_path_is_not_silently_selected(self):
        first_python, first = self.tool('first')
        second_python, second = self.tool('second')
        stable = self.root / '.local' / 'bin' / 'reicloud'
        stable.parent.mkdir(parents=True)
        stable.symlink_to(second)
        # Both Python links point at the same base binary. Their venv paths
        # must still be treated as different installations.
        self.assertEqual(first_python.resolve(), second_python.resolve())
        with patch('reicloud_sync.runtime.Path.home', return_value=self.root), \
                patch('reicloud_sync.runtime.sys.executable', str(first_python)), \
                patch('reicloud_sync.runtime.sys.argv', [str(first)]), \
                patch('reicloud_sync.runtime.shutil.which', return_value=str(stable)):
            self.assertEqual(current_command(), [str(first_python), '-m', 'reicloud_sync'])

    def test_unqualified_command_can_use_custom_installed_bin_directory(self):
        python, script = self.tool('tool')
        stable = self.root / 'custom-bin' / 'reicloud'
        stable.parent.mkdir()
        stable.symlink_to(script)
        with patch('reicloud_sync.runtime.Path.home', return_value=self.root), \
                patch('reicloud_sync.runtime.sys.executable', str(python)), \
                patch('reicloud_sync.runtime.sys.argv', [str(stable)]):
            self.assertEqual(current_command(), [str(stable)])

    def test_legacy_unit_reports_missing_interpreter_for_repair(self):
        paths = Paths.discover()
        paths.initialize()
        from reicloud_sync.service import HEADER, control
        unit = unit_path(paths)
        unit.parent.mkdir(parents=True)
        python = self.root / 'removed-env' / 'bin' / 'python'
        unit.write_text(HEADER + f'[Service]\nExecStart="{python}" -m reicloud_sync run\n')
        self.assertEqual(installed_python(paths), python)
        with patch('reicloud_sync.service.systemctl') as systemctl:
            from reicloud_sync.config import ConfigError
            with self.assertRaisesRegex(ConfigError, 'executable is missing'):
                control(paths, 'start')
            systemctl.assert_not_called()

    def test_unsupported_launcher_shebang_is_not_guessed(self):
        script = self.root / 'wrapper'
        script.write_text('#!/usr/bin/env python\n')
        self.assertIsNone(launcher_python(script))
        script.write_text('not a script')
        self.assertIsNone(launcher_python(script))
