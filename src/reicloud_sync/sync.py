"""Manual bisync orchestration with durable state and conservative recovery."""

from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import tempfile

from .config import ConfigError
from .pairs import find_pair, make_pair
from .logging import get_cli_logger
from .scheduling import read_schedule, runner_active
from .exclusions import pending, fingerprint, filter_arguments, selection, managed_patterns
from .activity import activity_scope, sanitize
from .initialization import plan_init, create_roots, preview_roots, remote_directory

MARKER = '.reicloud-sync-access'


def now():
    return datetime.now(timezone.utc).isoformat()


def state_dir(paths, pair):
    identity = json.dumps([str(paths.config.resolve()), pair.local, pair.remote])
    digest = hashlib.sha256(identity.encode()).hexdigest()[:24]
    return paths.state / 'pairs' / digest


def read_state(directory):
    try:
        data = json.loads((directory / 'status.json').read_text())
    except FileNotFoundError:
        return {'phase': 'uninitialized', 'last_success': None}
    except (ValueError, OSError) as error:
        raise ConfigError(f'Cannot read sync state: {error}') from None
    if not isinstance(data, dict) or data.get('phase') not in ('running', 'ready', 'retryable_error', 'needs_recovery'):
        raise ConfigError('Invalid sync state; inspect status.json before continuing.')
    return data


def write_state(directory, data, *, filename="status.json"):
    target_name = filename
    filename = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', dir=directory, delete=False) as stream:
            filename = stream.name
            json.dump(data, stream, indent=2)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(filename, directory / target_name)
        descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    finally:
        if filename and os.path.exists(filename):
            os.unlink(filename)


@contextmanager
def pair_lock(directory):
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (directory / 'run.lock').open('a') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ConfigError('This pair already has a running operation.') from None
        yield stream.fileno()



def history_available(workdir):
    """Recognize paired snapshots, leaving their contents for rclone to validate."""
    # Never turn .lst-err files back into trusted history ourselves. Rclone owns
    # validation and restoration of its -old backups. Matching stems matters:
    # a Path1 from one run must not be combined with an unrelated Path2.
    for suffix in ('.lst', '.lst-old'):
        for first in workdir.glob(f'*.path1{suffix}'):
            second = first.with_name(first.name.removesuffix(f'.path1{suffix}') + f'.path2{suffix}')
            if first.is_file() and second.is_file() and not first.is_symlink() and not second.is_symlink():
                return True
    return False


def interrupted_state(directory, state):
    """Resolve an abandoned worker without treating its last attempt as success."""
    if state['phase'] != 'running':
        return state
    resumable = (state.get('operation') == 'sync' and state.get('last_success')
                 and state.get('recovery_enabled') and history_available(directory / 'bisync'))
    message = 'Previous sync was interrupted; retrying with saved history.' if resumable else 'Previous operation was interrupted.'
    return dict(state, phase='retryable_error' if resumable else 'needs_recovery',
                failure_kind='interrupted', automatic_retry=bool(resumable),
                error=message, last_error=message)


def status(paths, name):
    pair = find_pair(paths, name)
    directory = state_dir(paths, pair)
    state = read_state(directory)
    active = False
    try:
        with (directory / 'run.lock').open('r') as stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                active = True
    except FileNotFoundError:
        pass
    if not active:
        state = interrupted_state(directory, state)
    control = read_control(directory)
    schedule = read_schedule(directory)
    running = runner_active(paths)
    next_run = schedule.get('next_run') if (running and not control['paused'] and not active and not pending(pair, state)
               and (state['phase'] == 'ready' or (state['phase'] == 'retryable_error' and state.get('automatic_retry')))
               and not schedule.get('blocked_signature')) else None
    remote_watch = paths.load().get('remotes', {}).get(pair.remote.partition(':')[0], {}).get('remote_watch', False)
    return dict(state, remote_watch=remote_watch,
                remote_watcher=schedule.get('remote_watcher', 'idle') if running and remote_watch else 'off' if not remote_watch else 'stopped',
                name=pair.name, local=pair.local, remote=pair.remote, active=active, state_dir=str(directory),
                paused=control['paused'], interval_seconds=pair.interval,
                kind=pair.kind, managed_exclusions=list(managed_patterns(pair)),
                exclusions=list(pair.exclusions), filters_pending=pending(pair, state),
                runner_active=running, next_run=next_run,
                scheduled_for=schedule.get('next_run'),
                consecutive_failures=schedule.get('failures', 0),
                last_error=state.get('last_error') or state.get('error') or schedule.get('error'),
                scheduler_error=schedule.get('error'))


def verify_roots(paths, pair, run):
    make_pair(pair.name, pair.local, pair.remote, require_directory=True)
    remote_directory(paths, pair, run)


def failure_policy(error, *, preflight=False):
    if isinstance(error, KeyboardInterrupt):
        return 'interrupted', True
    if not isinstance(error, subprocess.CalledProcessError):
        return 'configuration', False
    code = error.returncode
    text = (error.stderr or '').lower()
    # These must win over network keywords elsewhere in the same diagnostic.
    # In particular, "Checking access health" is routine INFO output, not a
    # failed access test. Matching it used to mask the real transfer error.
    if 'prior lock file found:' in text:
        # Rclone enforces the lease; we only schedule another attempt. Never
        # unlink a lock, including one owned by a standalone rclone process.
        return 'locked', True
    safety = ('too many deletes', 'safety abort', 'access test failed',
              'check file check failed', 'failed to find any files named',
              'all files have changed', 'all files were changed',
              'cannot create lock file', 'cannot remove lockfile',
              'error renewing lock file', 'error encoding json to lock file',
              'integrity', 'out of sync', 'cannot read prior listing',
              'empty prior path1 listing', 'empty prior path2 listing')
    if any(word in text for word in safety):
        return 'safety', False
    if 'path/disallowed_name' in text:
        return 'unsupported_name', False
    if code == 2:
        return 'configuration', False
    # Bisync can wrap a provider listing failure in fatal exit 7 even when
    # resilient mode explicitly permits another run with saved history.
    # Trust that diagnostic after the safety checks above; record_failure
    # still requires recovery-enabled, paired history before scheduling it.
    if (not preflight and
            'bisync aborted. error is retryable without --resync due to --resilient mode.' in text):
        return 'transient', True
    transient = ('timeout', 'timed out', 'connection', 'network', 'temporary',
                 'temporarily', 'rate limit', 'too many requests', '429',
                 '500 internal server', 'dropbox - 500', 'error (500)',
                 '502 bad gateway', '503 service', '504 gateway')
    if (preflight and code == 5) or any(word in text for word in transient):
        return 'transient', True
    if not preflight and 'directory not found' in text:
        return 'source_changed', True
    if code == 7:
        return 'critical', False
    return 'unknown', False


def failure_detail(error):
    """Keep one useful, redacted error line instead of a provider response dump."""
    text = getattr(error, 'stderr', '') or ''
    # Prefer the offending path over a final generic "bisync aborted" line.
    # Never copy the full stderr tail into status.json: it can include tokens,
    # HTML responses and thousands of file names. Activity logs retain context.
    lines = re.findall(r'(?m)^.*?\bERROR\s*:\s*(.+)$', text)
    for line in sorted(lines, key=lambda line: 'failed to copy' not in line.lower()):
        safe = sanitize(line)
        if safe != '[redacted credential-related diagnostic]' and not safe.startswith('<'):
            return safe[:1000]
    return None


def record_failure(directory, state, error, operation, *, preflight=False):
    code = error.returncode if isinstance(error, subprocess.CalledProcessError) else None
    kind, automatic = failure_policy(error, preflight=preflight)
    # A transient cause alone does not make history trustworthy. In particular
    # a server error during apply can invalidate the normal snapshots. Retry
    # only when this run used recovery and a paired snapshot is still present.
    resumable = (state.get('recovery_enabled') and history_available(directory / 'bisync'))
    retryable = operation == 'sync' and (preflight or code in (1, 2) or (automatic and resumable))
    automatic = bool(automatic and retryable and (preflight or resumable))
    detail = failure_detail(error)
    summaries = {
        'transient': 'Provider or network request failed.',
        'locked': 'Rclone is waiting for an existing bisync lock to expire or be released.',
        'source_changed': 'A source directory disappeared during sync.',
        'unsupported_name': 'The provider rejected a file name.',
        'interrupted': 'Sync was interrupted before completion.',
        'safety': 'Sync stopped at a safety check.',
        'critical': 'Rclone could not complete bisync safely.',
        'configuration': 'The operation could not run with the current configuration.',
        'unknown': 'Rclone failed for an unclassified reason.',
    }
    message = sanitize(str(error)) if isinstance(error, ConfigError) else summaries[kind]
    if code is not None:
        message += f' Rclone exit {code}.'
    if detail:
        message += f' {detail}'
    if automatic:
        action = 'The runner will retry with saved history and backoff.'
    elif kind == 'unsupported_name':
        action = 'Inspect the rejected path and exclusions before retrying or rebuilding history.'
    elif kind == 'safety' and 'too many deletes' in (getattr(error, 'stderr', '') or '').lower():
        action = 'Review intended deletions with sync --dry-run --max-delete PERCENT.'
    elif retryable:
        action = 'Inspect diagnostics, fix the cause, then retry sync.'
    else:
        action = 'Inspect diagnostics and preview explicit recovery before rebuilding history.'
    message += ' ' + action
    state.update(phase='retryable_error' if retryable else 'needs_recovery',
                 operation=operation, finished=now(), exit_code=code, error=message,
                 failure_kind=kind, automatic_retry=automatic, diagnostic=detail,
                 last_error=message, last_error_at=now())
    get_cli_logger().error('%s', message)
    write_state(directory, state)


def transfer(paths, name, operation, prefer, dry_run, run, *, retry=False, max_delete=50):
    logger = get_cli_logger()
    # Hold the config lock while using a pair so remove/add cannot race a transfer.
    config = paths.load()
    with (paths.config / 'pairs.lock').open('a') as config_lock:
        fcntl.flock(config_lock, fcntl.LOCK_SH)
        pair = find_pair(paths, name)
        directory = state_dir(paths, pair)
        with pair_lock(directory) as lock_fd, activity_scope(directory, name, operation, dry_run):
            state = interrupted_state(directory, read_state(directory))
            if operation == 'sync' and read_control(directory)['paused'] and not dry_run:
                raise ConfigError(f'Pair {name} is paused. Run reicloud resume {name} first.')
            if pending(pair, state) and operation in ('sync', 'recover'):
                raise ConfigError(f'Exclusions changed, including any new provider rules. Inspect with reicloud exclusions {name}, then preview with reicloud exclusions {name} --apply --prefer local --dry-run. Rebuilding history combines unique files and may restore deletions; choose the preference deliberately.')
            if operation == 'filters' and state['phase'] == 'uninitialized':
                raise ConfigError('Pair is uninitialized. Rules will be applied by init.')
            if operation == 'filters' and not pending(pair, state):
                raise ConfigError('No exclusion changes to apply.')
            if operation == 'init' and state['phase'] != 'uninitialized':
                raise ConfigError('Pair already has sync state. Use sync, or explicitly recover after inspecting the previous failure.')
            retry_old_failure = (retry and state['phase'] == 'needs_recovery'
                                 and state.get('operation') == 'sync' and state.get('last_success'))
            if operation == 'sync' and state['phase'] not in ('ready', 'retryable_error') and not retry_old_failure:
                raise ConfigError('Pair is not ready. Initialize it first, or inspect status before using recover. For a previous failed sync, --retry attempts existing history without resync.')
            if operation == 'recover' and state['phase'] == 'uninitialized':
                raise ConfigError('Pair has no sync state. Use init first.')
            if operation == 'recover' and state['phase'] == 'ready':
                raise ConfigError('Pair is ready; use sync. Recovery is reserved for interrupted or failed operations.')
            init_plan = None
            try:
                if operation == 'init':
                    init_plan = plan_init(paths, pair, run, prefer)
                    logger.info('Initialization plan: %s', json.dumps(init_plan.describe(pair)))
                else:
                    verify_roots(paths, pair, run)
            except (ConfigError, OSError, ValueError, subprocess.CalledProcessError) as error:
                if operation == 'sync' and not dry_run:
                    record_failure(directory, state, error, operation, preflight=True)
                raise
            workdir = directory / 'bisync'
            if operation == 'sync':
                if not history_available(workdir):
                    if not dry_run:
                        state.update(phase='needs_recovery', error='Bisync history is missing.')
                        write_state(directory, state)
                    raise ConfigError('Bisync history is missing. Inspect state and recover explicitly; no automatic resync was attempted.')
            arguments = ['--verbose', '--create-empty-src-dirs',
                         '--conflict-resolve', 'none', '--conflict-loser', 'num', '--max-delete', str(max_delete)]
            remote_name = pair.remote.partition(':')[0]
            limit = config.get('remotes', {}).get(remote_name, {}).get('tpslimit', 0)
            if limit:
                arguments += ['--tpslimit', str(limit)]
            if operation == 'sync':
                # Let rclone validate/recover its own snapshots. A bounded lock
                # lease also allows a killed worker to recover after restart;
                # our inherited flock still prevents live workers overlapping.
                arguments += ['--resilient', '--recover', '--max-lock', '2m']
            if operation != 'sync':
                arguments += ['--resync-mode', 'path2' if prefer == 'remote' else 'path1']
                logger.warning('%s %s: %s; unique files are combined.', operation, name, f'differing files prefer {prefer}' if prefer else 'no conflicting files detected')
            if operation == 'sync' or not dry_run:
                arguments += ['--check-access', '--check-filename', MARKER]
            if dry_run:
                logger.info('Preview only. No file contents will be transferred.')
                with tempfile.TemporaryDirectory(prefix='reicloud-preview-') as temporary:
                    preview = Path(temporary) / 'bisync'
                    if operation == 'sync':
                        shutil.copytree(workdir, preview)
                        # Rclone's dry run changes the listing basename to
                        # .lst-dry before looking for -old backups. Adapt only
                        # this disposable copy so recovery previews can use
                        # the same baseline as a real retry.
                        for backup in preview.glob('*.lst-old'):
                            shutil.copyfile(backup, backup.with_name(
                                backup.name.removesuffix('-old') + '-dry-old'))
                    else:
                        preview.mkdir()
                    preview_local, preview_remote = preview_roots(pair, init_plan, temporary) if init_plan else (pair.local, pair.remote)
                    run(paths, 'bisync', preview_local, preview_remote, *arguments,
                        '--workdir', str(preview), '--dry-run',
                        *filter_arguments(preview, pair, state, operation), lock_fd=lock_fd)
                logger.info('Preview complete. Persistent sync history was not changed.')
                return
            state = dict(state, phase='running', operation=operation,
                         started=now(), pair=asdict(pair), error=None, exit_code=None,
                         recovery_enabled=operation == 'sync')
            write_state(directory, state)
            try:
                if init_plan:
                    create_roots(paths, pair, init_plan, run, lock_fd)
                    # Recheck after provisioning so a concurrently populated destination
                    # cannot silently turn a conflict-free plan into an overwrite.
                    if not prefer:
                        plan_init(paths, pair, run, None)
                if operation != 'sync':
                    marker = Path(pair.local) / MARKER
                    if marker.is_symlink() or (marker.exists() and not marker.is_file()):
                        raise ConfigError(f'Reserved access marker is not a regular file: {marker}')
                    try:
                        with marker.open('x') as stream:
                            stream.write('reicloud-sync access check\n')
                    except FileExistsError:
                        pass
                    run(paths, 'copyto', str(marker), pair.remote.rstrip('/') + ('' if pair.remote.endswith(':') else '/') + MARKER,
                        lock_fd=lock_fd)
                workdir.mkdir(exist_ok=True, mode=0o700)
                # Explicit recovery gets fresh history, retaining failed history for inspection.
                if operation in ('recover', 'filters'):
                    suffix = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')
                    workdir.rename(directory / f'bisync-before-{"recovery" if operation == "recover" else "filters"}-{suffix}')
                    workdir.mkdir(mode=0o700)
                run(paths, 'bisync', pair.local, pair.remote, *arguments,
                    '--workdir', str(workdir),
                    *filter_arguments(workdir, pair, state, operation), lock_fd=lock_fd)
            except BaseException as error:
                record_failure(directory, state, error, operation)
                raise
            state.update(phase='ready', finished=now(), last_success=now(), error=None, exit_code=0,
                         failure_kind=None, automatic_retry=False, diagnostic=None)
            if operation != 'sync' or selection(pair) or 'filters_hash' in state:
                state['filters_hash'] = fingerprint(selection(pair))
            write_state(directory, state)
            logger.info('%s complete for %s. Last successful run: %s', operation, name, state['last_success'])


def read_control(directory):
    try:
        data = json.loads((directory / 'control.json').read_text())
    except FileNotFoundError:
        return {'paused': False, 'updated': None}
    except (ValueError, OSError) as error:
        raise ConfigError(f'Cannot read pause state: {error}') from None
    if not isinstance(data, dict) or type(data.get('paused')) is not bool:
        raise ConfigError('Invalid control.json; paused must be a boolean.')
    return data


def set_paused(paths, name, paused):
    pair = find_pair(paths, name)
    directory = state_dir(paths, pair)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (directory / 'control.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        write_state(directory, {'paused': paused, 'updated': now()}, filename='control.json')
    get_cli_logger().info('%s %s. Active transfers are allowed to finish.',
                          'Paused' if paused else 'Resumed', name)
