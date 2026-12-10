# Reicloud usage guide

See the [README](../README.md) for installation and first sync.

## Shared workspace

For a guided first setup, run `reicloud setup` in a terminal. A small wizard asks
for the workspace folder, computer label and whether to connect Dropbox, then
shows the resolved setup before saving. Ctrl+C cancels before any setup
writes. The wizard never initializes synchronization or installs a service.
Existing workspace identities are displayed and preserved; legacy pairs require
an explicit migration rather than being silently converted.

Use `setup --interactive` to force the wizard, or `--non-interactive` to suppress
it. Providing setup flags keeps the command noninteractive unless
`--interactive` is also specified. Redirected/non-terminal input uses flags and
defaults without prompts. The equivalent explicit workflow is:

```sh
reicloud setup --workspace ~/Dropbox --computer p16v --login
reicloud init workspace-dropbox --dry-run
reicloud init workspace-dropbox
reicloud run --watch
```

Setup saves your computer name as `<label>-<first six characters of machine-id>`,
matching suisave's convention. The default label is the hostname. The name is
saved permanently; renaming the host does not retarget existing mappings.
The default workspace is `~/Dropbox`. Setup and login do not sync files.

The workspace maps to `dropbox:`. Repeat setup and initialization on a second PC
to share its content. For example, `~/Dropbox/experiment-code` on each PC maps to
the same Dropbox `/experiment-code`. Each PC keeps its own credentials and sync
history. Concurrent edits are preserved as conflict copies for manual merging.
Complete the first PC's initial sync before initializing the second.

## External folders

```sh
reicloud add results ~/documents/results --remote dropbox
reicloud show results --json
reicloud init results --dry-run
reicloud init results
```

This derives `dropbox:.reicloud-computers/p16v-d2e6ba/results`, where `d2e6ba`
represents the actual lowercase machine-ID prefix shown during setup. You do not
need to create the Dropbox directory first. Real initialization creates missing
local and remote roots, including parents. The preview reports planned creation
without creating sync directories or writing remote markers.

Every workspace always excludes `/.reicloud-computers/**`, including its own
computer's folders. External mappings therefore stay separate from both PCs'
workspace copies. Shared content belongs inside the canonical workspace.

External mappings cannot target the shared root or another computer's namespace.
Separate pairs cannot overlap locally, including through symlinks. This also
rejects a separate pair for a directory already inside the workspace. Use
`list`, `show NAME` and `status` to inspect roles and endpoints. `remove NAME`
unregisters an external mapping without deleting its files or saved history.
The canonical workspace cannot be removed independently of its profile.

## Browse Dropbox

```sh
reicloud browse
reicloud browse experiment-code
reicloud browse --computers
reicloud browse --computer p16v
reicloud browse --json
```

Browsing is read-only. Listings distinguish shared content, computer namespaces
and registered mappings. Computer labels resolve only when unambiguous; use the
full saved name if necessary. Workspace content with user rules is labelled as
subject to those exclusions, rather than claiming each arbitrary glob was
resolved by the browser. Listing a remote directory does not prove it has synced.

## Initialization and manual sync

```sh
reicloud sync workspace-dropbox --dry-run
reicloud sync workspace-dropbox
reicloud status
reicloud status results --json
```

Initialization combines unique included files. Preference is optional for empty,
disjoint or identical selections. If same-path files differ, initialization stops
and requires `--prefer local` or `--prefer remote`; review a dry run first. Its
comparison uses rclone's size/hash checks. Explicit preference authorizes choosing
that side for differing files during initialization.

Routine sync propagates additions, edits and deletions in both directions. It
requires existing roots and access markers; it never recreates a missing root.
The reserved `.reicloud-sync-access` file must remain in both roots.

The deletion limit is 50% on either side. For intended larger deletions, review
`sync NAME --dry-run --max-delete 100`, then apply with the same limit. This does
not reset history or disable access checks. Retryable failures permit another
sync. Since 0.1.3, normal syncs use rclone resilience, backup-listing recovery
and a two-minute renewable lock lease. Interrupted syncs and temporary provider
failures can retry with backoff when saved snapshots are available. Rclone
validates those snapshots before proceeding. A successful shutdown alone does
not update the last-success timestamp.

Status reports the failure category, rclone exit code, automatic retry decision
and a redacted diagnostic. Safety failures, unsupported filenames and failures
without usable history require attention. Use explicit recovery when needed.

```sh
reicloud recover workspace-dropbox --dry-run --prefer local
reicloud recover workspace-dropbox --prefer local
```

Recovery rebuilds history and can resurrect deleted files or overwrite differing
versions. It never runs automatically. Failed history is retained. Old versions'
incorrect recovery lockouts can be retried with `sync NAME --retry --dry-run`,
then `sync NAME --retry`, using existing history rather than resync.

## Exclusions

```sh
reicloud exclude workspace-dropbox '.venv/**'
reicloud exclude workspace-dropbox '__pycache__/**'
reicloud exclusions workspace-dropbox
reicloud exclusions workspace-dropbox --apply --prefer local --dry-run
reicloud exclusions workspace-dropbox --apply --prefer local
```

Patterns use rclone glob syntax, not `.gitignore` syntax; quote them in the shell.
They apply in both directions. Existing excluded files remain in place on both
sides. `include NAME PATTERN` removes an exclusion. For initialized pairs, changes
are staged and sync waits for explicit application/rebuilding of selection
history. Preview competing versions and possible reappearance of deleted files.
For new pairs, exclusions take effect during initialization.

Managed exclusions are shown separately and cannot be removed. Workspace
jobs exclude `/.reicloud-computers/**`. Dropbox jobs also exclude `~*.tmp`,
`~$*`, `.~*`, `desktop.ini`, `.dropbox` and `.dropbox.attr` at any depth.
These provider rules prevent known unsupported temporary files from aborting
sync. The access marker is always included. User rules are additional to the
managed rules. Existing files matching exclusions remain in place.

Introducing managed rules changes the selection of an initialized job. Follow
the [0.1.3 upgrade steps](#upgrading-to-013) before resuming it.

## Runner and service

```sh
reicloud interval workspace-dropbox 10s
reicloud pause results
reicloud resume results
reicloud run --watch
```

Intervals accept seconds, minutes or hours, from `1s` to seven days. They are
measured after completion; existing pairs default to five minutes. `run` uses
scheduled scans by default. `--watch` adds debounced local-change triggers.
Remote watching is configured separately for each Dropbox connection. Excluded-path events may trigger a scan, but
transfer exclusions still apply. Changes during a transfer coalesce into a
follow-up scan. Pause, pending filters, safety failures and retry backoff remain
in force. Pause allows active transfers to finish and persists across restarts.

Up to two independent pairs run concurrently (`--jobs N`). `run --once` makes one
pass and cannot be combined with watching. Transient failures back off from 30
seconds to one hour; critical, safety and unknown failures wait for attention.
Schedules survive restart. Only one runner may own a configuration. Ctrl+C or
SIGTERM requests graceful shutdown.

```sh
reicloud service install --watch --dry-run
reicloud service install --watch
reicloud service start
reicloud service status
reicloud service stop
reicloud service disable
```

Installation enables the systemd user unit for future sessions without starting
or restarting it. Run service install and restart after changing unit options.
Installed services
use the stable CLI launcher, so replacing its tool environment preserves the
unit's entry point. Development services use their fixed Python interpreter
and need reinstallation when that environment moves. Stop does not disable
future startup. No root privileges
are needed; installation does not change user lingering policy. Logs also appear
in the user journal. `service path` prints the generated unit path.

The enabled service starts when your systemd user manager starts. To run it
at boot and keep it running after logout, enable lingering with
`loginctl enable-linger "$USER"`. `reicloud doctor` reports the CLI interpreter
and the interpreter configured in the unit so you can check that both point to
the installed tool environment.

## Remote watching

Enable change notifications for the registered Dropbox connection. Run the
service commands if you have yet to start a runner.

```sh
reicloud remote-watch on --remote dropbox
reicloud service install --watch
reicloud service start
reicloud status workspace-dropbox
```

The runner uses rclone's Dropbox change notifications to schedule earlier syncs.
It coalesces events, excludes computer-specific mappings from workspace triggers,
and applies a short cooldown after each successful sync. Periodic scans continue
through reconnects. Pause, deletion limits and retry backoff still apply.
Use `remote-watch off --remote dropbox`
to return to periodic remote scans.

## Logs and notifications

```sh
reicloud logs workspace-dropbox --lines 100 --follow
reicloud logs workspace-dropbox --json
reicloud notifications on
reicloud notifications test
```

Activity logs record previews, attempts and transfer diagnostics. They rotate at
1 MiB with three backups, use mode `0600`, and may contain file names. OAuth setup
output is excluded and credential-related diagnostic lines are redacted. JSON
log output is one object per line. Logging failure does not break syncing.

Desktop alerts are opt-in (`notifications off` disables them) and require
`notify-send` and a desktop session. The runner deduplicates attention alerts and
reports a later successful scheduled recovery. Failed delivery does not stop sync.

## Configuration and migration

`config paths`, `config check` and `doctor` inspect the installation. Configuration
uses `$XDG_CONFIG_HOME/reicloud-sync` (default `~/.config/reicloud-sync`); state and
cache use the corresponding XDG locations. Relative XDG bases are ignored.
`--config-dir` or `REICLOUD_CONFIG_DIR` overrides the config directory; use the
same override on subsequent commands. Settings live in `config.toml`, pairs in
`pairs.toml`, and dedicated OAuth credentials in `rclone.conf`. Treat that file as
a secret. Reicloud never modifies the usual rclone config and ignores ambient
`RCLONE_*` overrides. Status logs use sysentropy on stderr; command data uses stdout.

Version 3 registers connections in `config.toml`. Each connection's workspace
maps to its remote root. Root jobs are named `workspace-<remote>`. For example,
`[remotes.dropbox]` creates `workspace-dropbox`:

```toml
[remotes.dropbox]
workspace = "~/Dropbox"
remote_watch = false
```

External pairs in `pairs.toml` use a named target:

```toml
[pairs.results]
local = "~/documents/results"
targets = ["dropbox"]
```

`reicloud add results ~/documents/results --remote dropbox` writes this mapping
and derives its computer namespace. Reicloud discovers the backend from rclone.
This release runs Dropbox jobs with one target each. The v3 layout reserves
room for other backends and multiple targets.

For an initialized v2 workspace, stop any active runner and preview the upgrade:

```sh
reicloud migrate --dry-run
reicloud migrate
reicloud status workspace-dropbox
reicloud sync workspace-dropbox --dry-run
```

The migration backs up the previous settings and pairs. The Dropbox root job is
called `workspace-dropbox` in v3. It preserves connection
names, endpoints, credentials and sync history, so the workspace can continue
from its existing baseline. For a fresh profile, `reicloud setup` shows Dropbox
in the provider picker and writes v3.

Version-1 configurations remain usable. Stop their runner and inspect migration:

```sh
reicloud migrate --workspace ~/Dropbox --computer p16v --dry-run
```

Pairs outside the new policy are listed for explicit retirement. Applying with
`--retire-legacy-pairs` unregisters those pairs without moving/deleting their local
or remote files or histories. Their root-level Dropbox data remains available to
the new workspace. Configuration is backed up before publishing the new profile;
incomplete migration blocks readers and can be restored with `migrate --rollback`.
Review local copies and the new initialization preview before production use.

## Uninstall and wipe

```sh
reicloud uninstall --dry-run
reicloud uninstall
reicloud uninstall --wipe --dry-run
reicloud uninstall --wipe --yes
```

`uninstall` disables/stops and removes this configuration's managed systemd
unit and removes its managed tray autostart entry. `--wipe` also removes local settings, dedicated rclone credentials, known
configuration backups and history/log directories provably owned by this profile.
Review the preview first; destructive wiping requires `--yes`.

Synchronized local folders, Dropbox contents, access markers inside those folders,
other profiles, unknown files and the installed CLI tool environment are preserved.
Empty application directories are pruned. Foreground runners and active manual
syncs block wiping; symlinked stores and unmanaged service files are rejected.
Ambiguous old state directories are preserved rather than guessed to be owned.
Removing credentials disconnects this local setup; it does not remove remote data.

## Upgrade or roll back

Quit the tray indicator if it is running, then stop synchronization before
replacing the installed package.

```sh
reicloud service stop
```

For rpy, replace the tool installation with the desired wheel.

```sh
rpy tool uninstall reicloud-sync
rpy tool install ./reicloud_sync-0.1.3-py3-none-any.whl --python python3.14
```

For uv, replace the tool installation directly.

```sh
uv tool install --force ./reicloud_sync-0.1.3-py3-none-any.whl --python 3.14
```

Use the wheel and optional dependencies for your chosen release. Keep the
previous wheel if you want to roll back.

### Convert an older service once

Earlier units contain an absolute Python path inside the old tool environment.
After installing the updated wheel, regenerate the unit from the installed
command. Include any custom jobs/watch options you use.

```sh
~/.local/bin/reicloud service install --watch
~/.local/bin/reicloud doctor
```

For an rpy or uv installation, Service executable should now show the stable
CLI path, usually `~/.local/bin/reicloud`. Service Python follows that launcher's
current environment. New units use `Type=exec` so startup reports executable
failures, and start/restart checks for a missing configured executable or Python.

### Subsequent upgrades

Once the unit uses the stable launcher, ordinary reinstalls can keep that unit.
Complete any release-specific selection or configuration review, then start
the service using the newly installed command.

```sh
~/.local/bin/reicloud service start
~/.local/bin/reicloud doctor
~/.local/bin/reicloud status
```

`reicloud service restart` is also available for an already running service.
Relaunch the tray from the new installation to use the updated UI. For rpy,
include --extra tray in the rpy install command to keep PySide6 available.
Use reicloud tray enable to relaunch the indicator and retain desktop autostart.

Development services retain an explicit interpreter when no matching installed
launcher is available. Their installer warns that replacing or moving that
environment requires regenerating the unit.

## Upgrading to 0.1.3

Stop the service before replacing the installed wheel. Use the
[upgrade procedure](#upgrade-or-roll-back) to select rpy or uv and convert an
older service to the stable launcher. Complete the selection review below before
starting the service. Repeat on each computer.

Version 0.1.3 adds managed Dropbox exclusions. Previously initialized jobs will
show `Exclusion changes pending: True`. This is an explicit selection upgrade,
including jobs with no user exclusions. Inspect and preview each job.

```sh
reicloud exclusions workspace-dropbox
reicloud exclusions workspace-dropbox --apply --prefer remote --dry-run
```

The example chooses remote versions for differing same-path files. Choose
`--prefer local` if that matches your intended versions. Applying selections
rebuilds history and combines unique files. It may restore previously deleted
files. In particular, finish pending moves and preserve old-path remnants
outside the workspace before applying if they should stay out of the cloud.

After reviewing the preview, apply the same preference and verify a normal
sync preview before starting the service.

```sh
reicloud exclusions workspace-dropbox --apply --prefer remote
reicloud sync workspace-dropbox --dry-run
reicloud service start
reicloud status workspace-dropbox
```

Use `reicloud list` to identify external jobs that also need the selection
upgrade. Configuration and pair formats remain version 3.

The recovery flags protect future sync runs. Older failures may lack backup
snapshots. If no selection upgrade is pending, an old failed sync can be
inspected with `reicloud sync NAME --retry --dry-run`. If the required snapshots
are missing or invalid, explicit reviewed recovery is still needed.

Moving a remote directory can make a listing stale while it is being applied.
The runner retries a missing child directory when recoverable snapshots remain.
Missing roots, access-marker failures and integrity failures still stop
automatic retries. A lock from an interrupted run is left for rclone to release
or expire, with scheduled backoff while it remains valid.

Rclone can report exit 7 for a listing failure while explicitly stating that
resilient mode permits retrying without resync. Reicloud honors that diagnostic
when recoverable history remains, even if the provider reports only an
"unexpected error occurred". Safety checks and unsupported-name failures still
require attention.

Watcher-triggered runs wait for five seconds without a new local or remote
event. After a successful run, queued watcher events also wait for a
30-second cooldown. Scheduled intervals and failure retries run independently.

To pace bisync HTTP requests, add an optional limit to the existing remote
table in `config.toml`, for example `tpslimit = 5` under `[remotes.dropbox]`.
The number is requests per second per bisync process. Omit it or set it to
zero for rclone's default behavior. This setting does not pace the watcher
or coordinate request rates across machines.
