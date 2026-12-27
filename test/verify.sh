#!/bin/bash
# Run every hardware-free release check from a private home. No camera downloads.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
python=${OMAKINESIS_PYTHON:-${XDG_DATA_HOME:-$HOME/.local/share}/omakinesis/venv/bin/python}
if [[ ! -x $python ]]; then python="$PWD/.venv/bin/python"; fi
if [[ ! -x $python ]]; then python=/usr/bin/python3; fi
if ! "$python" -B -c 'import numpy' 2>/dev/null; then
  echo "Set OMAKINESIS_PYTHON to a Python interpreter with NumPy." >&2
  exit 1
fi
: "${OMARCHY_PATH:?Set OMARCHY_PATH to the Omarchy checkout for the UI tests.}"
for program in quickshell jq shellcheck omarchy-plugin-validate; do
  command -v "$program" >/dev/null || { echo "Missing $program" >&2; exit 1; }
done
qmllint=$(command -v qmllint || echo /usr/lib/qt6/bin/qmllint)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export OMAKINESIS_PYTHON="$python" PYTHONDONTWRITEBYTECODE=1
export HOME="$tmp/home" XDG_CONFIG_HOME="$tmp/config" XDG_RUNTIME_DIR="$tmp/runtime" XDG_STATE_HOME="$tmp/state"
export TMPDIR="$tmp" XDG_DATA_HOME="$tmp/data" XDG_CACHE_HOME="$tmp/cache"
mkdir -p "$HOME" "$XDG_RUNTIME_DIR"
unset DISPLAY WAYLAND_DISPLAY HYPRLAND_INSTANCE_SIGNATURE DBUS_SESSION_BUS_ADDRESS

shellcheck bin/omakinesis test/verify.sh test/shell.d/*.sh
# Validate the distributable files. A legacy checkout may still have a local
# Python environment containing symlinks. Preserve any links in source files
# so the Omarchy validator will reject them as it does during installation.
if [[ -e .git ]]; then
  mkdir "$tmp/package"
  git ls-files --cached --others --exclude-standard -z | tar --null -T - -cf - | tar -C "$tmp/package" -xf -
  omarchy-plugin-validate "$tmp/package"
else
  omarchy-plugin-validate .
fi
cp "$OMARCHY_PATH/shell/.qmllint.ini" ./*.qml "$tmp/"
ln -s "$OMARCHY_PATH/shell" "$tmp/qs"
(cd "$tmp" && "$qmllint" -I "$tmp" ./*.qml)
echo "ok - manifest, ShellCheck and Omarchy QML lint"
python3 -m unittest discover -s test
for suite in test/shell.d/*.sh; do
  bash "$suite" </dev/null
done
echo "ok - offline checks complete"
