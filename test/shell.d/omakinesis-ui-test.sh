#!/bin/bash
# Exercise the actual bar widget, state reader and privacy check offscreen.
# Only the compositor-backed overlay and practice windows need stand-ins.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
if ! command -v quickshell >/dev/null || [[ ! -f ${OMARCHY_PATH:-}/shell/Ui/PluginBarApi.qml ]]; then
  echo "skip - needs Quickshell and the Omarchy shell components"
  exit 0
fi

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp" XDG_RUNTIME_DIR="$tmp" XDG_CONFIG_HOME="$tmp/config" XDG_STATE_HOME="$tmp/state" XDG_CACHE_HOME="$tmp/cache" XDG_DATA_HOME="$tmp/data"
unset DISPLAY WAYLAND_DISPLAY HYPRLAND_INSTANCE_SIGNATURE DBUS_SESSION_BUS_ADDRESS
mkdir -p "$tmp"/{config/omarchy,omakinesis,plugin,shell}
ln -s "$OMARCHY_PATH/shell/Ui" "$OMARCHY_PATH/shell/Commons" "$tmp/shell/"
cp -R BarWidget.qml CameraControls.qml i18n fonts "$tmp/plugin/"
echo '{"tilt":true, "grab":true}' >"$tmp/config/omarchy/omakinesis.json"
sed -e 's/OverlayWindow {/Item { property bool shown; property bool contentRevealed: shown \&\& root.reveal/' \
    -e '/^  id: root/a\  property bool reveal: true\n  readonly property alias ipc: handler' \
    -e 's/IpcHandler {/IpcHandler { id: handler/' \
    -e '/IdleInhibitor {\|shownKeyboardFocus:\|WlrLayershell.namespace:\|mask: Region/d' Service.qml >"$tmp/plugin/Service.qml"
echo 'import QtQuick
Item { property var page; property bool held }' >"$tmp/plugin/Learn.qml"

cat >"$tmp/shell/shell.qml" <<'QML'
import QtQuick
import Quickshell
import Quickshell.Io
import qs.Ui

ShellRoot {
  id: test
  property var service
  property var widget
  QtObject {
    id: api
    function serviceFor(id) { return test.service }
  }
  PluginBarApi {
    id: bar
    pluginId: "yamz8.omakinesis"
    moduleName: pluginId
    shell: api
    barSize: 26
    barForeground: "white"
    urgent: "red"
  }
  FileView {
    id: stateFile
    path: Quickshell.env("XDG_RUNTIME_DIR") + "/omakinesis/state.json"
    preload: false
    atomicWrites: true
    blockWrites: true
  }
  FileView {
    id: lessonFile
    path: Quickshell.env("XDG_RUNTIME_DIR") + "/omakinesis/learn.json"
    preload: false
    blockWrites: true
  }
  FloatingWindow {
    implicitWidth: 160
    implicitHeight: 40
    Item { id: host; anchors.fill: parent }
  }
  function create(name, props) {
    var component = Qt.createComponent("file://" + Quickshell.env("HOME") + "/plugin/" + name + ".qml")
    if (component.status !== Component.Ready) throw new Error(component.errorString())
    return component.createObject(host, props)
  }
  function check(ok, reason) { if (!ok) throw new Error(reason) }
  function button(item, text) {
    if (!item.visible) return null
    if (item.text === text && typeof item.clicked === "function") return item
    for (let child of item.children) {
      let result = button(child, text)
      if (result) return result
    }
    return null
  }

  Component.onCompleted: {
    // A bar may come up before its service is published.
    widget = create("BarWidget", {bar: bar})
    service = create("Service", {})
  }
  Timer {
    running: true
    interval: 600
    onTriggered: {
      var w = test.widget, s = test.service
      test.check(s.hasWidget() && !s.hasMark(), "setup must see the widget without authorizing capture")
      test.check(w.mode === "off", "missing state reported live mode")
      test.check(s.options.grab === true, "settings not read")
      // Wire menu selections to an array so this never starts a real process.
      const menu = test.create("CameraControls", {service:s, width:318})
      const choices = []
      menu.run.connect(action => choices.push(action))
      test.button(menu, "Preview").clicked()
      test.button(menu, "Start live").clicked()
      test.button(menu, "Check").clicked()
      test.button(menu, "Practice").clicked()
      test.button(menu, "Calibrate").clicked()
      test.check(choices.join(",") === "preview,on,check,learn,learn --calibrate", "menu actions mixed up")
      test.check(menu.trackingText === "" && !menu.previewing, "tracking shown while off")
      for (var mode of ["live", "watch", "test", "check", "learn", "preview"]) {
        s.apply(JSON.stringify({phase: "starting", mode: mode}))
        test.check(s.hasMark() && w.mode === mode, mode + " missing camera indicator")
      }
      s.apply(JSON.stringify({phase:"watching", mode:"preview", camera:"<img src=x>", fps:30,
        face:true, handSeen:false, action:"tilt left", actionId:1}))
      test.check(s.action === "tilt left" && s.fps === 30 && s.hasMark(), "preview not updated")
      test.check(menu.previewing && menu.trackingText.includes("Hand unseen"), "missing tracking feedback")
      test.check(!test.button(menu, "Start live") && !test.button(menu, "Preview"), "conflicting Preview actions")
      test.button(menu, "Stop camera").clicked()
      test.check(choices.pop() === "off", "Stop failed")
      const tiltOnly = test.create("CameraControls", {service:{phase:"watching", mode:"preview", options:{tilt:true},
        proposed:{}, watching:true, fps:20, face:true, handSeen:false}, width:318})
      test.check(tiltOnly.trackingText === "20 fps · Face seen", "inactive hand tracker marked unseen")
      test.check(w.plainTip(s.camera).indexOf("<") === -1, "markup reached the tooltip")
      host.opacity = 0
      test.check(!s.hasWidget() && !s.hasMark(), "transparent parent accepted")
      host.opacity = 1
      w.x = host.width
      test.check(!s.hasWidget() && !s.hasMark(), "offscreen widget accepted")
      w.x = 0
      bar.barForeground = "transparent"
      test.check(!s.hasWidget() && !s.hasMark(), "transparent camera mark accepted")
      bar.barForeground = "white"
      bar.barHidden = true
      test.check(!s.hasWidget() && !s.hasMark(), "hidden bar accepted")
      bar.barHidden = false
      w.inTraySection = true
      test.check(!s.hasWidget() && !s.hasMark(), "drawer accepted")
      w.inTraySection = false
      w.underFullscreen = true
      test.check(s.covered && s.hasMark(), "fullscreen fallback missing")
      s.reveal = false
      for (let phase of ["paused", "lost"]) {
        // The worker may ask about the new state before a file-change event arrives.
        stateFile.setText(JSON.stringify({phase:phase, mode:"preview"}))
        test.check(s.ipc.visible() === "yes" && s.phase === phase, "waiting needs only the widget")
        stateFile.setText('{"phase":"starting","mode":"preview"}')
        test.check(s.ipc.visible() === "no" && s.phase === "starting", "reopened before overlay reveal")
        s.reveal = true
        test.check(s.ipc.visible() === "yes", "revealed fullscreen overlay rejected")
        s.reveal = false
      }
      s.reveal = true
      stateFile.setText('{"phase":"starting","mode":"learn"}')
      lessonFile.setText('{"on":true,"round":1}')
      test.check(s.ipc.visible() === "yes" && s.lesson.round === 1, "missed initial practice page")
      stateFile.setText('{"phase":"off"}')
      test.check(s.ipc.visible() === "no" && s.phase === "off", "stale mark after shutdown")
      s.apply('{"phase":"lost","mode":"preview","action":"tilt left"}')
      test.check(!menu.previewing && !menu.trackingText, "old action shown after disconnect")
      s.apply('{"phase":"watching","side":"left","progress":"1","palm":-10}')
      test.check(!s.done && s.progress === 0 && s.palm === 0, "invalid progress affected feedback")
      s.apply('{"phase":"watching","side":"left","progress":1}')
      s.apply('{"phase":"watching"}')
      test.check(s.done && s.progress === 1, "completed ring disappeared too soon")
      s.apply('{"phase":"results","mode":"learn"}')
      test.check(!s.watching && !s.hasMark() && w.phase === "results", "camera marked active in results")
      test.check(!menu.canEdit && !test.button(menu, "Stop camera"), "results offered camera controls")
      test.button(menu, "Close results").clicked()
      test.check(choices.pop() === "off", "results cannot be dismissed")
      s.apply('{"phase":"off","mode":"off"}')
      test.check(w.mode === "off" && !s.hasMark(), "stopped worker reported live mode")
      s.apply("{")
      test.check(w.mode === "off" && !s.hasMark(), "invalid state allowed capture")
      s.apply('{"phase":"watching"}')
      test.check(w.mode === "live", "legacy active state lost its mode")
      s.unregisterMark(w)
      test.check(!s.hasMark(), "detached widget allowed capture")
      // Simulate the worker and cleanup writing back-to-back without a refresh.
      stateFile.setText('{"phase":"off","stopping":true}')
      stateFile.setText('{"phase":"off","mode":"off"}')
      verifyStop.start()
    }
  }
  Timer {
    id: verifyStop
    interval: 200
    onTriggered: {
      test.check(test.widget.phase === "off", "missed camera shutdown without IPC")
      console.log("OMAKINESIS_UI_OK")
      Qt.quit()
    }
  }
}
QML
if ! QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software timeout 8s quickshell -p "$tmp/shell" --no-color </dev/null >"$tmp/log" 2>&1 ||
   ! grep -q "OMAKINESIS_UI_OK" "$tmp/log"; then
  cat "$tmp/log" >&2
  exit 1
fi
echo "ok - offscreen widget, camera visibility, preview and tooltip"
