#!/usr/bin/env bash
# Reinstall the rpy tool and restart the service for one Reicloud profile.
set -euo pipefail

usage() {
    echo "Usage: $0 WHEEL [--config-dir DIR] [--no-tray]"
}

if [[ ${1:-} == --help ]]; then
    usage
    exit 0
fi
if (( $# == 0 )); then
    usage >&2
    exit 2
fi
wheel=$(realpath -e -- "$1")
shift
if [[ ! -f $wheel || ${wheel##*/} != reicloud_sync-*.whl ]]; then
    echo "Expected a reicloud_sync wheel: $wheel" >&2
    exit 2
fi

profile=()
tray=true
while (( $# )); do
    case $1 in
        --config-dir)
            if (( $# < 2 )); then usage >&2; exit 2; fi
            profile=(--config-dir "$2")
            shift 2
            ;;
        --no-tray) tray=false; shift ;;
        *) usage >&2; exit 2 ;;
    esac
done

command -v rpy >/dev/null
command -v python3.14 >/dev/null
launcher=$(command -v reicloud)
unit=$(reicloud "${profile[@]}" service path)
# Check this before removing the old environment. A legacy unit points to
# that environment directly and must first be converted by service install.
if [[ ! -f $unit ]] || ! rg -Fq -- "ExecStart=\"$launcher\" " "$unit"; then
    echo "Install a launcher-based service from the current CLI first: reicloud service install" >&2
    exit 1
fi

extras=()
if $tray; then extras=(--extra tray); fi

trap 'echo "Reinstall failed. Check the output above before starting the service manually." >&2' ERR
reicloud "${profile[@]}" service stop
rpy tool uninstall reicloud-sync
rpy tool install "$wheel" --python python3.14 "${extras[@]}"
reicloud --version
reicloud "${profile[@]}" service start
systemctl --user is-active "${unit##*/}"

if $tray; then
    # Refresh the login entry only if this profile already enabled it.
    if reicloud "${profile[@]}" tray status --json | python3.14 -c \
        'import json, sys; sys.exit(not json.load(sys.stdin)["enabled"])'; then
        reicloud "${profile[@]}" tray enable --no-start
    fi
    if [[ -n ${DISPLAY:-} || -n ${WAYLAND_DISPLAY:-} ]]; then
        reicloud "${profile[@]}" tray --background
    else
        echo "Run reicloud tray --background from your desktop session to launch the tray now."
    fi
fi
