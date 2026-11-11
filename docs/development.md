# Development

## Install for development

Requires Python 3.14+, rpy and rclone 1.75.2+ on PATH.

```sh
rpy env create --python python3.14
rpy pip install -e .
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
