# Changelog

## 0.1.3

- Recover from eligible Dropbox and network failures using saved rclone bisync
  history. Automatic retries back off and respect outstanding lock leases.
  Status shows the failure reason and whether a retry is scheduled. Safety
  failures and unusable history still require manual review.
- Coalesce local and Dropbox watcher events, and skip remote notifications for
  paths that confidently match exclusions. Dropbox request pacing is opt-in
  per remote. Periodic full scans remain available as a fallback.
- Add managed exclusions for Dropbox temporary and metadata files. Existing
  jobs require a preview and explicit application when their selection changes.
- Add an optional Qt tray with a plain-text tooltip, per-job status and logs,
  pause and resume, and reviewed previews for sync, retry and exclusion changes.
  Desktop login autostart is optional.
- Use stable launchers for managed services, add an rpy reinstall script, and
  include a UTC build timestamp in wheel installs for easier troubleshooting.

See the [upgrade steps](docs/usage.md#upgrading-to-013) for existing jobs and
the [tray guide](docs/tray.md) for optional desktop setup.
