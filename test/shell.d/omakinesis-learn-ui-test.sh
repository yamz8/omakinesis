#!/bin/bash
# Pass real practice pages through Learn.qml and its FloatingWindow delegates.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
if ! command -v quickshell >/dev/null || [[ ! -d ${OMARCHY_PATH:-}/shell/Ui ]]; then
  echo "skip - needs Quickshell and the Omarchy shell components"
  exit 0
fi

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp" XDG_RUNTIME_DIR="$tmp" XDG_CONFIG_HOME="$tmp/config" XDG_STATE_HOME="$tmp/state" XDG_CACHE_HOME="$tmp/cache" XDG_DATA_HOME="$tmp/data"
export QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software
unset DISPLAY WAYLAND_DISPLAY HYPRLAND_INSTANCE_SIGNATURE DBUS_SESSION_BUS_ADDRESS
mkdir -p "$tmp"/{plugin,shell,bin}
ln -s "$OMARCHY_PATH/shell/Ui" "$OMARCHY_PATH/shell/Commons" "$tmp/shell/"
ln -s /usr/bin/false "$tmp/bin/systemctl"
export PATH="$tmp/bin:$PATH"

# Only the strip and results use Wayland layer surfaces. Expose the instantiator
# to inspect the real practice windows without changing their lifecycle or titles.
sed -e 's/PanelWindow {/FloatingWindow {/' \
    -e 's/anchors { left: true; right: true; bottom: true }/implicitWidth: 1440/' \
    -e '/exclusiveZone:\|WlrLayershell\.\|IdleInhibitor {/d' \
    -e 's/Instantiator {/readonly property alias practiceWindows: windows\n  Instantiator { id: windows/' \
    Learn.qml >"$tmp/plugin/Learn.qml"

cat >"$tmp/shell/shell.qml" <<'QML'
import QtQuick
import Quickshell

ShellRoot {
  id: test
  property var pages: JSON.parse(Quickshell.env("PRACTICE_PAGES"))
  property int step: 0
  property var previous: []
  Loader {
    id: lesson
    source: "file://" + Quickshell.env("HOME") + "/plugin/Learn.qml"
    onLoaded: item.page = test.pages[0]
  }

  Timer {
    running: lesson.status === Loader.Ready
    interval: 100
    repeat: true
    onTriggered: {
      var item = lesson.item, windows = item.practiceWindows
      if (item.ended) {
        if (windows.count !== 0) throw new Error("Practice windows still open on results page")
        console.log("PRACTICE_DONE")
        Qt.quit()
        return
      }
      if (windows.count !== 3) throw new Error("Expected three practice windows")
      var current = [0, 1, 2].map(i => windows.objectAt(i))
      if (!current.every(w => w.visible && test.previous.indexOf(w) < 0))
        throw new Error("Hidden or reused practice window")
      var titles = current.map(w => w.title)
      console.log("PRACTICE_TITLES " + JSON.stringify(titles))
      item.page = Object.assign({}, item.page, { text: "Updated instructions" })
      if (!current.every((w, i) => w === windows.objectAt(i)))
        throw new Error("Prompt update replaced the practice windows")
      // If a new prefix arrives before the old delegates are destroyed,
      // they must never be relabelled as the next round's windows.
      item.page = Object.assign({}, item.page, { prefix: "Another session " })
      if (!current.every((w, i) => w.title === titles[i]))
        throw new Error("Old windows inherited a new identity")
      test.previous = current
      item.page = test.pages[++test.step]
    }
  }
}
QML

/usr/bin/python3 -B - <<'PY'
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

from omakinesis.learn import LESSONS, Practice
from omakinesis.live import DEFAULTS

practice = Practice(DEFAULTS, SimpleNamespace(ask=None), None)
practice.home, practice.base = 1, 3
pages = []
for practice.index in range(len(LESSONS) + 1):
  if practice.lesson:
    practice.round += 1
  practice.show()
  pages.append(practice.page)
os.environ["PRACTICE_PAGES"] = json.dumps(pages)
with subprocess.Popen(["quickshell", "-p", Path.home() / "shell", "--no-color"],
                      stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as shell:
  try:
    output, _ = shell.communicate(timeout=8)
  except subprocess.TimeoutExpired:
    shell.kill()
    output, _ = shell.communicate()
    raise AssertionError(output)
  assert shell.returncode == 0 and "PRACTICE_DONE" in output, output
  rounds = [json.loads(line.partition("PRACTICE_TITLES ")[2]) for line in output.splitlines() if "PRACTICE_TITLES " in line]
  assert len(rounds) == len(LESSONS), output
  for practice.index, titles in enumerate(rounds):
    practice.round, practice.registered = practice.index + 1, {}
    assert titles == [f"{practice.prefix}{shell.pid} {i}" for i in range(1, 4)], titles
    clients = [dict(address=hex(i), workspace=dict(id=3), pid=shell.pid, title=t) for i, t in enumerate(titles, 1)]
    practice.query = {"activeworkspace": {"id": 3}, "activewindow": clients[0], "clients": clients}.__getitem__
    assert practice.ready(), (titles, practice.prefix, shell.pid)
print("ok - real practice window titles, shell PID, fresh rounds and results")
PY
