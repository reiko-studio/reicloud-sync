# Development

## Install for development

Requires Python 3.14+, rpy and rclone 1.75.2+ on PATH.

```sh
rpy env create --python python3.14
rpy pip install -e .
```

For the optional Qt indicator, install the development extra.

```sh
rpy pip install -e '.[tray]'
```

## Tests

```sh
rpy run python -m unittest discover -s tests -v
```

Transfer tests use real rclone with disposable local account stand-ins, including
two independent computers, shared edits/deletions/conflicts and private mappings.
Desktop delivery and service controls are mocked. Systemd syntax and filesystem
watch events are checked with their real tools. Automated tests do not access
Dropbox. The resilience suite uses real rclone normal and backup listings with injected
server errors, missing history, expired lock leases, remote moves and deletions.
The process suite sends real SIGINT to a worker and child, including a child
that exits zero during graceful shutdown. Provider restrictions use disposable
local stand-ins. A real Dropbox move during a live transfer and multi-day
two-PC operation remain deployment checks.

The tray state tests run with the base dependencies. Qt rendering and
asynchronous polling tests run when PySide6 is installed. Use the offscreen
platform in headless environments.

```sh
QT_QPA_PLATFORM=offscreen rpy run python -m unittest discover -s tests -p 'test_tray*.py' -v
```

## Build release artifacts

From the repository root, build the wheel and source archive with Python's
`build` package. Use a clean output directory.

```sh
python3.14 -m venv .venv.local.build
.venv.local.build/bin/python -m pip install build
.venv.local.build/bin/python -m build --outdir dist/0.1.3
(cd dist/0.1.3 && sha256sum ./*.whl ./*.tar.gz > SHA256SUMS)
```

Install the resulting wheel into a clean environment, run the CLI outside the
checkout, and verify the generated service unit before distributing it.

For repeated local wheel testing, run the reinstall script from a desktop terminal:

```sh
./scripts/reinstall.sh /path/to/reicloud_sync-0.1.3-py3-none-any.whl
```

It replaces the rpy installation, starts the existing user service, and launches
the tray. Quit any running tray from its menu beforehand if you want the new
tray code loaded immediately. Use `--no-tray` for a headless install, or
`--config-dir DIR` to select a different service profile. The rpy installation
is shared across profiles, so stop other profiles before replacing it.
