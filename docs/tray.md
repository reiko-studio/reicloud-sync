# Tray status indicator

The optional PySide6 indicator shows sync status in your desktop panel. Start
it inside your graphical session.

```sh
reicloud tray
```

It refreshes every two seconds. Hover over the icon for a summary, or open its
context menu to inspect each job's current state, last success and next run.
The menu contains status information and a Quit status indicator action.
The indicator and sync runner are separate processes, so closing the
indicator leaves background synchronization running.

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

### Existing rpy installation

rpy currently accepts plain local wheel paths. To add the optional UI to an
existing rpy installation, install PySide6 in that tool's environment.

```sh
tool_bin="$(dirname "$(readlink -f "$HOME/.local/bin/reicloud")")"
"$tool_bin/python" -m pip install 'PySide6>=6.10,<7'
~/.local/bin/reicloud tray
```

Check `reicloud doctor` if you use several Python environments. Reinstall
PySide6 after replacing the rpy tool environment during a later upgrade.
The status reader follows a stable installed CLI link when available. Relaunch
the indicator after upgrading to load its updated UI code.

## Desktop requirements

A graphical session and a desktop tray host are required. Qt supports Linux
tray hosts through StatusNotifierItem or the X11 tray protocol. Some desktops
need an extension to provide a tray host. Startup reports an error if no tray
host is available. Run the indicator as your desktop user.

Launch the indicator separately from the systemd sync service. The current
release uses manual launch inside the desktop session.

[Qt system tray documentation](https://doc.qt.io/qtforpython-6/PySide6/QtWidgets/QSystemTrayIcon.html)
