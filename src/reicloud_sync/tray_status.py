"""Read-only presentation of CLI status, usable without a Qt installation."""

from dataclasses import dataclass

LABELS = {
    'attention': 'Needs attention',
    'syncing': 'Syncing',
    'retrying': 'Waiting to retry',
    'warning': 'Running with warnings',
    'paused': 'Paused',
    'stopped': 'Stopped',
    'idle': 'Running, idle',
}
PRIORITY = ('attention', 'syncing', 'retrying', 'warning', 'stopped', 'paused', 'idle')


@dataclass(frozen=True)
class JobSummary:
    name: str
    state: str
    details: tuple[str, ...]
    actions: tuple[str, ...] = ()
    revision: tuple = ()


@dataclass(frozen=True)
class TraySnapshot:
    state: str
    title: str
    jobs: tuple[JobSummary, ...] = ()


def job_summary(row):
    """Keep blocked jobs visible even while unrelated jobs are transferring."""
    phase = row.get('phase')
    reason = None
    if row.get('filters_pending'):
        state, reason = 'attention', 'Exclusions need review and application.'
    elif phase in ('invalid', 'needs_recovery', 'uninitialized'):
        state = 'attention'
        reason = row.get('error') or ('Initialize this job.' if phase == 'uninitialized' else 'Inspect status before recovery.')
    elif row.get('scheduler_error'):
        state, reason = 'attention', row['scheduler_error']
    elif phase == 'retryable_error' and not row.get('automatic_retry'):
        state, reason = 'attention', row.get('error') or 'Sync requires manual intervention.'
    elif row.get('active'):
        # Pause takes effect after an active transfer finishes.
        state = 'syncing'
    elif row.get('paused'):
        state = 'paused'
    elif not row.get('runner_active'):
        state = 'stopped'
    elif phase == 'retryable_error':
        state, reason = 'retrying', row.get('error') or 'Retrying with saved history.'
    elif row.get('remote_watch') and row.get('remote_watcher') != 'listening':
        state, reason = 'warning', 'Remote watcher: ' + str(row.get('remote_watcher', 'unknown'))
    elif phase == 'ready':
        state = 'idle'
    else:
        state, reason = 'attention', 'Unknown sync state. Inspect CLI status.'

    details = [LABELS[state]]
    if reason:
        details.append(str(reason))
    details.append('Runner: ' + ('running' if row.get('runner_active') else 'stopped'))
    if row.get('remote_watch'):
        details.append('Remote watcher: ' + str(row.get('remote_watcher', 'unknown')))
    details.append('Last success: ' + str(row.get('last_success') or 'never'))
    if row.get('next_run'):
        details.append('Next run: ' + str(row['next_run']))
    actions = ['logs']
    if phase != 'invalid' and row.get('active') is False:
        if row.get('filters_pending') and phase != 'uninitialized':
            actions.append('exclusions')
        elif not row.get('paused') and (phase == 'retryable_error'
                or (phase == 'needs_recovery' and row.get('operation') == 'sync'
                    and row.get('last_success'))):
            actions.append('retry')
        elif phase == 'ready' and not row.get('paused'):
            actions.append('sync')
        actions.append('resume' if row.get('paused') else 'pause')
    revision = (phase, row.get('finished'), row.get('last_success'), row.get('active'),
                row.get('paused'), row.get('remote'), row.get('local'),
                tuple(row.get('exclusions', ())), tuple(row.get('managed_exclusions', ())))
    return JobSummary(row['name'], state, tuple(details), tuple(actions), revision)


def summarize(rows):
    """Aggregate current conditions, without treating an old last_error as active."""
    if not isinstance(rows, list) or any(not isinstance(row, dict) or not isinstance(row.get('name'), str) for row in rows):
        raise ValueError('Invalid status response.')
    if not rows:
        return TraySnapshot('stopped', 'No sync jobs configured')
    jobs = tuple(job_summary(row) for row in rows)
    state = min((job.state for job in jobs), key=PRIORITY.index)
    title = LABELS[state]
    if state == 'paused' and any(job.state == 'idle' for job in jobs):
        title = 'Running with paused jobs'
    return TraySnapshot(state, title, jobs)
