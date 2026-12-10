# Tray status indicator

The optional PySide6 indicator shows sync status in your desktop panel.
After installing the tray extra and setting up a profile, enable it once.

```sh
reicloud tray enable
reicloud tray status
```

Enable registers desktop-login autostart and launches the indicator in the
background when a graphical session is available. The command returns to your
shell. From a headless session it registers the entry for the next desktop login.
Use `reicloud tray enable --no-start` to configure future startup only.

It refreshes every two seconds. Hover over the icon for a summary, or open its
context menu to inspect each job's current state, last success and next run.
Click the icon or open its context menu to see actions for each job. You can
view recent logs, pause or resume a job, or preview a manual sync. When saved
history may be usable after a failed sync, use **Preview retry**. For pending
exclusions, choose which side should win and review the dry-run output before
applying. Transfers require a separate **Apply reviewed changes** click.
The usual CLI safety checks still apply.
The indicator and sync runner are separate processes, so closing the
indicator leaves background synchronization running.

```sh
reicloud tray disable
```

Disable removes future desktop autostart. Close a running indicator through
Quit status indicator. To launch a temporary background indicator without
enabling autostart, use `reicloud tray --background`. The existing
`reicloud tray` command runs it in the foreground.

Only one indicator can own a profile at a time. Repeated manual launches and
desktop autostart share the same lock and reuse the already running indicator.

## States

| State | Meaning |
| --- | --- |
| Running, idle | The runner is running and this job is waiting for its next sync. |
| Syncing | An operation currently holds the job's transfer lock. |
| Waiting to retry | The runner can retry a failed operation automatically. |
| Running with warnings | Remote watching is enabled but is starting, idle or degraded. |
| Paused | Future syncs are paused. An active transfer still displays as syncing. |
| Stopped | The runner is stopped and there is no active operation. |
| Needs attention | A job needs initialization, recovery, exclusion application, or another manual fix. |

The overall icon prioritizes jobs needing attention, even if another job is
syncing. Pending exclusions are displayed explicitly. An old recorded error
after a later successful sync does not by itself create an attention state.
A failed or timed-out status read displays an attention state until a later
successful refresh.

## Optional installation

The base CLI and service work with their usual dependencies. The wheel's
optional `tray` extra installs PySide6.

For a fresh uv tool installation, use the wheel with its extra.

```sh
uv tool install './reicloud_sync-0.1.3-py3-none-any.whl[tray]' --python 3.14
```

For a standard Python virtual environment, use pip.

```sh
python -m pip install './reicloud_sync-0.1.3-py3-none-any.whl[tray]'
```

When replacing an existing tool installation, first follow the
[upgrade procedure](usage.md#upgrade-or-roll-back) to stop the running service.

### rpy installation

Use rpy's optional extra flag when installing the wheel.

```sh
rpy tool install ./reicloud_sync-0.1.3-py3-none-any.whl --python python3.14 --extra tray
```

Confirm `rpy tool install --help` lists `--extra`. Update rpy first
if the flag is unavailable. Include `--extra tray` when reinstalling or
upgrading the tool so PySide6 is installed in the replacement environment.

Quit an older running indicator before replacing its package, then relaunch
with `reicloud tray enable`. The managed autostart entry uses the stable
installed CLI link when available and survives ordinary tool reinstalls.
A development launch without a matching installed CLI records its fixed Python
interpreter and warns that moving the environment requires rerunning enable.

## Desktop requirements

A graphical session and a desktop tray host are required to display the icon.
Qt supports Linux tray hosts through StatusNotifierItem or the X11 tray
protocol. Some desktops need an extension to provide a tray host.

Desktop autostart writes a profile-specific file below
`$XDG_CONFIG_HOME/autostart`, defaulting to `~/.config/autostart`.
The entry preserves the configuration, state and cache locations. It starts the
Qt process as a desktop application. Startup waits up to 60 seconds for the
panel's tray host to appear before reporting failure.

Autostart is tied to desktop login. The systemd sync service retains its own
startup and lingering settings. Enabling the tray does not start the sync daemon.

## Inspection and cleanup

```sh
reicloud tray status
reicloud tray status --json
```

Status reports whether this profile's managed desktop entry exists, whether
an indicator holds its lock, the entry path and the background launch log path.
Background launch diagnostics go to that log, with a 1 MiB rotation limit and
one backup. Desktop-login diagnostics are handled by the desktop session.

Uninstall previews include the managed tray entry and uninstall removes it.
Quit the indicator before using `uninstall --wipe`. Cleanup preserves
other profiles' desktop entries and refuses unmanaged files or symlinks. Wipe
also removes this profile's background log and its rotated backup.

[Desktop autostart specification](https://specifications.freedesktop.org/autostart/latest/),
[Qt system tray documentation](https://doc.qt.io/qtforpython-6/PySide6/QtWidgets/QSystemTrayIcon.html)
