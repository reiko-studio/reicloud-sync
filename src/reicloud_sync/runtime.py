"""Find a stable entry point without silently selecting another installation."""

import os
from pathlib import Path
import shlex
import shutil
import sys


def launcher_python(launcher):
    """Read a direct Python shebang while retaining its virtualenv identity."""
    try:
        with launcher.open('rb') as stream:
            first = stream.readline(4096).decode('utf-8').strip()
        arguments = shlex.split(first.removeprefix('#!')) if first.startswith('#!') else []
    except (OSError, UnicodeError, ValueError):
        return None
    if len(arguments) != 1 or not Path(arguments[0]).is_absolute():
        return None
    return Path(arguments[0]).absolute()


def current_command():
    """Prefer the installed CLI link, keeping a fixed interpreter for development."""
    executable = Path(sys.executable).absolute()
    candidates = [Path.home() / '.local' / 'bin' / 'reicloud', Path(sys.argv[0]).absolute()]
    found = shutil.which('reicloud')
    if found:
        candidates.append(Path(found).absolute())
    for candidate in candidates:
        # Resolving this symlink would freeze the old tool environment into
        # the unit again. Its spelling is the stable package-manager contract.
        # Also avoid treating a venv's own bin/reicloud as a stable launcher.
        if candidate.name != 'reicloud' or candidate.parent == executable.parent:
            continue
        if not candidate.is_file() or not os.access(candidate, os.X_OK):
            continue
        # Different virtualenv Python links can resolve to the same system
        # binary. Compare the shebang path, not samefile() or resolve(), so an
        # activated environment cannot redirect installation to another tool.
        if launcher_python(candidate) == executable:
            return [str(candidate)]
    return [str(executable), '-m', 'reicloud_sync']
