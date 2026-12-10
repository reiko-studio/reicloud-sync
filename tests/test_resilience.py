"""Exercise recovery using real rclone snapshots and injected provider failures."""

import shutil
import subprocess
import unittest
from unittest.mock import patch

import test_sync
from reicloud_sync.sync import read_state, write_state, history_available


class ResilienceTests(unittest.TestCase):
    setUp = test_sync.SyncTests.setUp
    invoke = test_sync.SyncTests.invoke
    run_local = test_sync.SyncTests.run_local
    initialize = test_sync.SyncTests.initialize
    saved_status = test_sync.SyncTests.saved_status
    snapshot = test_sync.SyncTests.snapshot
    assertSuccess = test_sync.SyncTests.assertSuccess

    def test_listing_server_error_retries_without_resync(self):
        self.initialize()
        success = self.saved_status()['last_success']
        diagnostic = ('INFO : lock file renewed for 2m\nINFO : Checking access health\n'
                      'ERROR : error reading source directory: <title>Dropbox - 500</title>\n'
                      'ERROR : Bisync aborted. Error is retryable without --resync due to --resilient mode.')
        original = self.run_local

        def fail_listing(paths, *args, **kwargs):
            if args[0] == 'bisync':
                self.assertIn('--resilient', args)
                self.assertIn('--recover', args)
                raise subprocess.CalledProcessError(7, ['rclone'], stderr=diagnostic)
            return original(paths, *args, **kwargs)

        with patch('reicloud_sync.cli.rclone', side_effect=fail_listing):
            self.assertEqual(self.invoke('sync', 'test')[0], 1)
        state = self.saved_status()
        self.assertEqual(state['phase'], 'retryable_error')
        self.assertTrue(state['automatic_retry'])
        self.assertEqual(state['failure_kind'], 'transient')
        self.assertEqual(state['last_success'], success)
        (self.remote / 'later.txt').write_text('after server recovered')
        self.assertSuccess('sync', 'test')
        self.assertEqual((self.local / 'later.txt').read_text(), 'after server recovered')
        self.assertEqual(self.snapshot(self.local), self.snapshot(self.remote))

    def test_generic_listing_error_honors_resilient_retry(self):
        self.initialize()
        success = self.saved_status()['last_success']
        original = self.run_local
        diagnostic = (
            'ERROR : phd/project/.git/info: error reading destination directory: unexpected error occurred\n'
            'ERROR : Bisync critical error: march failed with 2 error(s): first error: unexpected error occurred\n'
            'ERROR : Bisync aborted. Error is retryable without --resync due to --resilient mode.')

        def fail_listing(paths, *args, **kwargs):
            if args[0] == 'bisync':
                raise subprocess.CalledProcessError(7, ['rclone'], stderr=diagnostic)
            return original(paths, *args, **kwargs)

        with patch('reicloud_sync.cli.rclone', side_effect=fail_listing):
            self.assertEqual(self.invoke('sync', 'test')[0], 1)
        state = self.saved_status()
        self.assertEqual(state['phase'], 'retryable_error')
        self.assertTrue(state['automatic_retry'])
        self.assertEqual(state['last_success'], success)
        (self.remote / 'later.txt').write_text('provider recovered')
        self.assertSuccess('sync', 'test')
        self.assertEqual(self.snapshot(self.local), self.snapshot(self.remote))
        for call in self.calls:
            if call[0] == 'bisync' and '--recover' in call:
                self.assertNotIn('--resync', call)

    def test_backup_history_recovers_move_and_preserves_deletions(self):
        self.initialize()
        folder = self.remote / 'old'
        folder.mkdir()
        (folder / 'file.txt').write_text('moved contents')
        self.assertSuccess('sync', 'test')
        self.assertSuccess('sync', 'test')
        workdir = self.directory / 'bisync'
        self.assertTrue(list(workdir.glob('*.path1.lst-old')))
        # Model a run interrupted after normal snapshots were invalidated.
        # The backup files are real rclone output, not invented listing data.
        for listing in workdir.glob('*.lst'):
            listing.rename(listing.with_name(listing.name + '-err'))
        projects = self.remote / 'projects'
        projects.mkdir()
        folder.rename(projects / 'new')
        (self.remote / 'remote.txt').unlink()
        state = read_state(self.directory)
        state.update(phase='running', operation='sync', recovery_enabled=True)
        write_state(self.directory, state)
        self.assertEqual(self.saved_status()['phase'], 'retryable_error')
        before = self.snapshot(self.directory)
        self.assertSuccess('sync', 'test', '--dry-run')
        self.assertEqual(before, self.snapshot(self.directory))
        self.assertTrue((self.local / 'old' / 'file.txt').exists())
        self.assertSuccess('sync', 'test')
        self.assertFalse((self.local / 'old').exists())
        self.assertFalse((self.local / 'remote.txt').exists())
        self.assertEqual((self.local / 'projects' / 'new' / 'file.txt').read_text(), 'moved contents')
        self.assertEqual(self.snapshot(self.local), self.snapshot(self.remote))
        for call in self.calls:
            if call[0] == 'bisync' and '--recover' in call:
                self.assertNotIn('--resync-mode', call)
                self.assertNotIn('--resync', call)

    def test_corrupt_backup_is_rejected_by_rclone(self):
        self.initialize()
        self.assertSuccess('sync', 'test')
        workdir = self.directory / 'bisync'
        for listing in workdir.glob('*.lst'):
            listing.unlink()
        for backup in workdir.glob('*.lst-old'):
            backup.write_text('not a valid bisync listing\n')
        before = [self.snapshot(root) for root in (self.local, self.remote)]
        self.assertEqual(self.invoke('sync', 'test')[0], 1)
        self.assertFalse(self.saved_status()['automatic_retry'])
        self.assertEqual(before, [self.snapshot(root) for root in (self.local, self.remote)])

    def test_unpaired_or_failed_listings_are_not_recovery_history(self):
        workdir = self.directory / 'bisync'
        workdir.mkdir(parents=True)
        for name in ('first.path1.lst-old', 'other.path2.lst-old',
                     'first.path1.lst-err', 'first.path2.lst-err'):
            (workdir / name).write_text('untrusted')
        self.assertFalse(history_available(workdir))

    def test_transient_cause_without_snapshots_does_not_auto_retry(self):
        self.initialize()
        original = self.run_local

        def fail_without_history(paths, *args, **kwargs):
            if args[0] == 'bisync':
                shutil.rmtree(self.directory / 'bisync')
                raise subprocess.CalledProcessError(7, ['rclone'], stderr=(
                    'Bisync aborted. Error is retryable without --resync due to --resilient mode.'))
            return original(paths, *args, **kwargs)

        with patch('reicloud_sync.cli.rclone', side_effect=fail_without_history):
            self.assertEqual(self.invoke('sync', 'test')[0], 1)
        self.assertEqual(self.saved_status()['phase'], 'needs_recovery')
        self.assertFalse(self.saved_status()['automatic_retry'])

    def test_rejected_filename_is_actionable_in_status(self):
        self.initialize()
        original = self.run_local

        def reject(paths, *args, **kwargs):
            if args[0] == 'bisync':
                raise subprocess.CalledProcessError(
                    7, ['rclone'], stderr='ERROR : slides/.~talk.pptx: Failed to copy: path/disallowed_name')
            return original(paths, *args, **kwargs)

        with patch('reicloud_sync.cli.rclone', side_effect=reject):
            self.assertEqual(self.invoke('sync', 'test')[0], 1)
        state = self.saved_status()
        self.assertEqual(state['failure_kind'], 'unsupported_name')
        self.assertIn('slides/.~talk.pptx', state['error'])
        self.assertIn('exclusions', state['error'])
        self.assertFalse(state['automatic_retry'])
        self.assertEqual(state['last_error'], state['error'])
        output = self.invoke('status', 'test')[1]
        self.assertIn('Failure kind: unsupported_name', output)
        self.assertIn('Rclone exit: 7', output)

    def test_status_summary_redacts_credentials_and_limits_response_size(self):
        self.initialize()
        original = self.run_local
        diagnostic = ('ERROR : access_token=secret\n'
                      'ERROR : file.txt: ' + 'x' * 5000)

        def fail(paths, *args, **kwargs):
            if args[0] == 'bisync':
                raise subprocess.CalledProcessError(7, ['rclone'], stderr=diagnostic)
            return original(paths, *args, **kwargs)

        with patch('reicloud_sync.cli.rclone', side_effect=fail):
            self.assertEqual(self.invoke('sync', 'test')[0], 1)
        state = self.saved_status()
        self.assertNotIn('secret', str(state))
        self.assertLessEqual(len(state['diagnostic']), 1000)
        self.assertIn('file.txt', state['diagnostic'])


    def test_lock_lease_is_respected_then_recovery_uses_backup(self):
        import json
        from datetime import datetime, timedelta, timezone

        self.initialize()
        self.assertSuccess('sync', 'test')
        workdir = self.directory / 'bisync'
        listing = next(workdir.glob('*.path1.lst'))
        lock = listing.with_name(listing.name.removesuffix('.path1.lst') + '.lck')
        # A future lease must not be removed, even though our Reicloud flock
        # is free. Rclone itself determines when the lease has expired.
        lease = {
            'Session': str(lock.with_suffix('')),
            'PID': '99999999',
            'TimeRenewed': datetime.now(timezone.utc).isoformat(),
            'TimeExpires': (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat(),
        }
        lock.write_text(json.dumps(lease))
        before = lock.read_bytes()
        self.assertEqual(self.invoke('sync', 'test')[0], 1)
        self.assertEqual(lock.read_bytes(), before)
        self.assertEqual(self.saved_status()['failure_kind'], 'locked')
        self.assertTrue(self.saved_status()['automatic_retry'])
        lease['TimeExpires'] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        lock.write_text(json.dumps(lease))
        (self.remote / 'remote.txt').unlink()
        self.assertSuccess('sync', 'test')
        self.assertFalse(lock.exists())
        self.assertFalse((self.local / 'remote.txt').exists())
        self.assertEqual(self.snapshot(self.local), self.snapshot(self.remote))

    def test_move_failure_resumes_from_backup_without_resurrecting_old_path(self):
        self.initialize()
        old = self.remote / 'old-project'
        old.mkdir()
        (old / 'code.py').write_text('important contents')
        self.assertSuccess('sync', 'test')
        self.assertSuccess('sync', 'test')
        success = self.saved_status()['last_success']
        original = self.run_local

        def move_during_sync(paths, *args, **kwargs):
            if args[0] == 'bisync':
                projects = self.remote / 'projects'
                projects.mkdir()
                old.rename(projects / 'project')
                # Model rclone's critical-error invalidation after the source
                # vanishes during apply. Keep its real -old backup untouched.
                for listing in (self.directory / 'bisync').glob('*.lst'):
                    listing.rename(listing.with_name(listing.name + '-err'))
                raise subprocess.CalledProcessError(
                    7, ['rclone'], stderr='ERROR : old-project/src: error reading source directory: directory not found')
            return original(paths, *args, **kwargs)

        with patch('reicloud_sync.cli.rclone', side_effect=move_during_sync):
            self.assertEqual(self.invoke('sync', 'test')[0], 1)
        state = self.saved_status()
        self.assertEqual(state['failure_kind'], 'source_changed')
        self.assertEqual(state['phase'], 'retryable_error')
        self.assertTrue(state['automatic_retry'])
        self.assertEqual(state['last_success'], success)
        self.assertSuccess('sync', 'test')
        self.assertFalse((self.local / 'old-project').exists())
        self.assertFalse((self.remote / 'old-project').exists())
        self.assertEqual((self.local / 'projects' / 'project' / 'code.py').read_text(), 'important contents')
        self.assertEqual(self.snapshot(self.local), self.snapshot(self.remote))
