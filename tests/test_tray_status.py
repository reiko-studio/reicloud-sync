"""Status presentation stays testable with the base, Qt-free installation."""

import unittest

from reicloud_sync.tray_status import summarize


def row(name='workspace-dropbox', **changes):
    return dict(name=name, **(dict(phase='ready', runner_active=True, active=False,
                                 paused=False, filters_pending=False,
                                 remote_watch=True, remote_watcher='listening') | changes))


class TrayStatusTests(unittest.TestCase):
    def test_idle_running_job_ignores_historical_error(self):
        result = summarize([row(last_error='An old server failure')])
        self.assertEqual(result.state, 'idle')
        self.assertIn('Runner: running', result.jobs[0].details)

    def test_active_transfer_is_visible_even_without_a_runner_or_after_pause(self):
        self.assertEqual(summarize([row(active=True, runner_active=False, paused=True)]).state, 'syncing')

    def test_pending_exclusions_preempt_healthy_and_active_jobs(self):
        result = summarize([row('one', active=True), row('two', filters_pending=True)])
        self.assertEqual(result.state, 'attention')
        self.assertIn('Exclusions need review', result.jobs[1].details[1])

    def test_states_that_need_manual_intervention(self):
        for phase in ('invalid', 'needs_recovery', 'uninitialized'):
            with self.subTest(phase=phase):
                self.assertEqual(summarize([row(phase=phase)]).state, 'attention')
        result = summarize([row(phase='retryable_error', automatic_retry=False, error='Safety abort')])
        self.assertEqual(result.state, 'attention')
        self.assertIn('Safety abort', result.jobs[0].details)

    def test_retrying_has_error_and_next_run(self):
        result = summarize([row(phase='retryable_error', automatic_retry=True,
                                error='Provider request failed', next_run='2026-11-11T10:00:00+00:00')])
        self.assertEqual(result.state, 'retrying')
        self.assertIn('Provider request failed', result.jobs[0].details)
        self.assertIn('Next run: 2026-11-11T10:00:00+00:00', result.jobs[0].details)

    def test_stopped_and_paused_states(self):
        self.assertEqual(summarize([row(runner_active=False)]).state, 'stopped')
        self.assertEqual(summarize([row(paused=True)]).state, 'paused')
        self.assertEqual(summarize([row('one', paused=True), row('two')]).title,
                         'Running with paused jobs')

    def test_remote_watcher_warning_preserves_runner_information(self):
        result = summarize([row(remote_watcher='degraded')])
        self.assertEqual(result.state, 'warning')
        self.assertIn('Runner: running', result.jobs[0].details)
        self.assertEqual(summarize([row(remote_watch=False, remote_watcher='off')]).state, 'idle')

    def test_scheduler_failure_requires_attention(self):
        self.assertEqual(summarize([row(scheduler_error='Invalid schedule')]).state, 'attention')

    def test_empty_configuration_and_invalid_responses(self):
        self.assertEqual(summarize([]).title, 'No sync jobs configured')
        for invalid in ({}, [None], [{}], [{'name': 1}]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                summarize(invalid)
