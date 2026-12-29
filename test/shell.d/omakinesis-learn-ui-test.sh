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
mkdir -p "$tmp"/{plugin,shell,bin,omakinesis}
ln -s "$OMARCHY_PATH/shell/Ui" "$OMARCHY_PATH/shell/Commons" "$tmp/shell/"
ln -s /usr/bin/false "$tmp/bin/systemctl"
export PATH="$tmp/bin:$PATH"

# Test both narrow and wide strips. Keep the results panel short so it must
# scroll to show every goal.
sed -e 's/PanelWindow {/FloatingWindow {/' \
    -e 's/anchors { left: true; right: true; bottom: true }/implicitWidth: Number(Quickshell.env("STRIP_WIDTH"))/' \
    -e 's/readonly property int availableHeight: .*/readonly property int availableHeight: 320/' \
    -e '/exclusiveZone:\|WlrLayershell\.\|IdleInhibitor {/d' \
    -e '/^  id: root/a\  readonly property alias message: prompt\n  readonly property alias chips: goals\n  readonly property alias capture: you\n  readonly property alias demo: show\n  readonly property alias totals: summary\n  readonly property alias scores: results\n  readonly property alias panel: end' \
    -e 's/Instantiator {/readonly property alias practiceWindows: windows\n  Instantiator { id: windows/' \
    -e '/^  id: root/a\  readonly property alias tracking: handsFile' \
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
        if (item.totals.done !== 22 || item.totals.total !== 23) throw new Error("Incorrect goal total")
        if (item.panel.implicitHeight > 320 || item.scores.height >= item.scores.contentHeight)
          throw new Error("Results must scroll without hiding Done")
        console.log("PRACTICE_DONE")
        Qt.quit()
        return
      }
      if (item.message.truncated || item.message.contentHeight > item.message.height)
        throw new Error("Clipped instructions in " + item.page.title)
      if (item.chips.visible && item.chips.width > item.chips.parent.width)
        throw new Error("Goals extend beyond instructions")
      if (Quickshell.env("STRIP_WIDTH") === "1280" && item.kind !== "none") {
        if (!item.capture.visible || !item.tracking.watchChanges || item.seen.roll !== 12)
          throw new Error("Missing tracking on a wide screen")
      } else if (item.tracking.watchChanges || item.tracking.path) {
        throw new Error("Reading tracking data with the canvas hidden")
      }
      if (item.kind === "none" && (item.capture.visible || item.demo.caption !== "Seconds left"))
        throw new Error("Quiet typing should show a labeled timer without hand tracking")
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
      if (item.kind === "none") {
        item.page = Object.assign({}, item.page, { windows: 99 })
        if (item.wanted !== 0) throw new Error("Unexpected number of practice windows accepted")
      }
      test.previous = current
      item.page = test.pages[++test.step]
    }
  }
}
QML

for width in 640 1280; do
  STRIP_WIDTH=$width /usr/bin/python3 -B - <<'PY'
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

from omakinesis.learn import LESSONS, Practice, WHY
from omakinesis.live import DEFAULTS

practice = Practice(DEFAULTS, SimpleNamespace(ask=None), None)
practice.home, practice.base = 1, 3
pages = []
for practice.index in range(len(LESSONS) + 1):
  if practice.lesson:
    practice.round += 1
    lesson = practice.lesson
    total = len(lesson["goals"])
    practice.results[lesson["id"]] = dict(title=lesson["title"], of=total, done=total - int(lesson["id"] == "throw"), misses={})
    practice.at = total - 1
    practice.prompt = (WHY["throw", "drop"], "bad") if lesson["id"] == "throw" else ("", "")
  practice.show()
  pages.append(practice.page)
os.environ["PRACTICE_PAGES"] = json.dumps(pages)
(Path.home() / "omakinesis/hands.json").write_text(json.dumps(dict(hands=[[500, 300] * 21], roll=12)))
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
print(f"ok - real practice window titles, shell PID, fresh rounds and results at {os.environ['STRIP_WIDTH']} px")
PY
done
