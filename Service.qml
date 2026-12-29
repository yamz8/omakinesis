import QtQuick
import QtQuick.Shapes
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Follows what omakinesis writes about itself. An open palm draws a border around the window it would take, a closed
// hand shows where that window would land, and a ring fills while a tilt is held.
Item {
  id: root

  property var shell: null
  property var manifest: null
  property string omarchyPath: ""

  Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  property var marks: []
  function registerMark(item) {
    if (marks.indexOf(item) === -1) marks = marks.concat([item])
  }
  function unregisterMark(item) {
    marks = marks.filter(m => m && m !== item)
  }

  // A fullscreen window covers the bar. Keep a camera mark above it so both
  // hands can still return from fullscreen. A hidden or missing bar fails closed.
  readonly property bool covered: marks.some(m => m && m.service === root && m.attached && m.underFullscreen)
  readonly property bool watching: phase !== "off" && phase !== "paused" && phase !== "lost" && phase !== "results"
  // A clipped or transparent parent can hide a widget whose own visible flag
  // is still true. Check the current layout whenever the worker asks.
  function onBar(mark) {
    if (!mark || mark.service !== root || !mark.attached) return false
    for (let item = mark.parent; item; item = item.parent) {
      if (item.opacity <= 0) return false
      if (item.clip || !item.parent) {
        const center = mark.mapToItem(item, mark.width / 2, mark.height / 2)
        if (center.x < 0 || center.x >= item.width || center.y < 0 || center.y >= item.height) return false
      }
    }
    return true
  }
  function hasWidget() {
    return marks.some(m => onBar(m))
  }
  function hasMark() {
    return phase !== "off" && phase !== "results" && marks.some(m => onBar(m) && m.phase === phase
      && (!m.underFullscreen || !watching || panel.contentRevealed))
  }

  function readObject(raw) {
    try {
      var data = JSON.parse(raw)
      if (data && typeof data === "object" && !Array.isArray(data)) return data
    } catch (error) {}
    return {}
  }
  function fraction(value) {
    return Number.isFinite(value) ? Math.min(1, Math.max(0, value)) : 0
  }
  readonly property string home: Quickshell.env("HOME")
  WatchedFile {
    id: settingsFile
    path: (Quickshell.env("XDG_CONFIG_HOME") || root.home + "/.config") + "/omarchy/omakinesis.json"
  }
  WatchedFile {
    id: suggestion
    path: (Quickshell.env("XDG_STATE_HOME") || root.home + "/.local/state") + "/omakinesis/calibration.json"
  }
  function readOptions() {
    settingsFile.reread()
    suggestion.reread()
  }
  readonly property var options: readObject(settingsFile.text)
  readonly property var proposed: readObject(suggestion.text)

  property string phase: "off"
  property string mode: "off"
  property string camera: ""
  property int fps: 0
  property var face: null
  property var handSeen: null
  property string action: ""
  property var actionId: null
  property string side: ""
  property real progress: 0
  property bool done: false
  readonly property bool tilting: side !== "" || done
  property string hand: ""  // palm, ready, holding, or spread for both hands
  property real palm: 0
  property string way: ""  // left or right, when letting go now sends the window to the workspace there
  property var box: null  // the window or the landing place: left, top, width, height
  readonly property bool boxed: hand !== "" && box !== null
  readonly property bool showing: tilting || hand !== ""
  // The disc fades out after the hand is gone, so it keeps showing what it showed last.
  property string shownHand: ""
  onHandChanged: if (hand !== "") shownHand = hand
  onTiltingChanged: if (tilting && hand === "") shownHand = ""

  function apply(json) {
    var next = readObject(json)
    phase = ["starting", "watching", "paused", "away", "dark", "lost", "results"].includes(next.phase) ? next.phase : "off"
    mode = phase === "off" ? "off" : ["learn", "check", "watch", "test", "preview"].includes(next.mode) ? next.mode : "live"
    camera = typeof next.camera === "string" ? next.camera.slice(0, 100) : ""
    fps = Number.isFinite(next.fps) && next.fps > 0 && next.fps < 1000 ? Math.round(next.fps) : 0
    face = typeof next.face === "boolean" ? next.face : null
    handSeen = typeof next.handSeen === "boolean" ? next.handSeen : null
    var event = typeof next.action === "string" ? next.action.slice(0, 64) : ""
    if (mode === "preview" && watching && event && (actionId !== next.actionId || event !== action))
      feedback.restart()
    else if (mode !== "preview" || !watching || !event)
      feedback.stop()
    action = event
    actionId = next.actionId
    var nextSide = watching && (next.side === "left" || next.side === "right") ? next.side : ""
    if (nextSide !== "") {
      // Stays full for a moment after the switch, so that it is seen to have counted.
      progress = fraction(next.progress)
      done = progress >= 1
      if (done) linger.restart()
      shownSide = nextSide
    } else if (!done || !watching) progress = 0
    if (!watching) {
      done = false
      linger.stop()
    }
    side = nextSide
    palm = watching ? fraction(next.palm) : 0
    var nextHand = watching && ["palm", "ready", "holding", "spread"].indexOf(next.hand) >= 0 ? next.hand : ""
    // Only from one landing place to another. A new border is where it belongs at once.
    frame.gliding = (nextHand === "holding" && hand === "holding" || nextHand === "ready" && hand === "ready" || nextHand === "spread" && (hand === "spread" || hand === "ready")) && box !== null
    box = nextHand && Array.isArray(next.box) && next.box.length === 4
      && next.box.every(v => Number.isFinite(v) && Math.abs(v) <= 100000) ? next.box : null
    way = nextHand === "holding" && (next.way === "left" || next.way === "right") ? next.way : ""
    hand = nextHand
  }
  property string shownSide: "right"

  Timer { id: feedback; interval: 1500 }
  Timer { id: linger; interval: 350; onTriggered: root.done = false }

  // Re-arm the watch before reading each atomically replaced file so that a
  // rapid follow-up write (notably the final "off") can't be missed.
  WatchedFile {
    id: file
    path: (Quickshell.env("XDG_RUNTIME_DIR") || "") + "/omakinesis/state.json"
    onTextChanged: root.apply(text)
  }

  // The guided practice, only there while it runs.
  readonly property var lesson: readObject(lessonFile.text)
  WatchedFile {
    id: lessonFile
    path: (Quickshell.env("XDG_RUNTIME_DIR") || "") + "/omakinesis/learn.json"
  }
  Loader {
    active: root.mode === "learn" && root.lesson.on === true
    sourceComponent: Learn { page: root.lesson; held: root.hand === "ready" || root.hand === "holding" || root.hand === "spread" }
  }

  IpcHandler {
    target: "yamz8.omakinesis"
    // The file does not exist until the first start after login, and a missing file can't be watched.
    function refresh(): string { file.reread(); lessonFile.reread(); root.readOptions(); return "ok" }
    // Setup can verify a loaded widget without authorizing camera access.
    function attached(): string { return root.hasWidget() ? "yes" : "no" }
    function visible(): string {
      // The worker asks immediately after leaving paused/lost. Require the
      // current phase and, in fullscreen, a revealed overlay before capture.
      file.reread()
      // A first practice page can appear after the launcher's last refresh.
      if (root.mode === "learn" && root.lesson.on !== true) lessonFile.reread()
      return root.hasMark() ? "yes" : "no"
    }
    function state(): string { return JSON.stringify({ phase: root.phase, mode: root.mode, marked: root.hasMark(), side: root.side, progress: root.progress, hand: root.hand, box: root.box, shown: root.showing }) }
  }

  OverlayWindow {
    id: panel
    shown: root.showing || root.watching && (root.covered || feedback.running)
    shownKeyboardFocus: WlrKeyboardFocus.None
    WlrLayershell.namespace: "omakinesis"
    mask: Region {}
    // A movement is somebody at the computer, like a key.
    IdleInhibitor { window: panel; enabled: root.showing }

    Rectangle {
      z: 1
      anchors.top: parent.top
      anchors.horizontalCenter: parent.horizontalCenter
      anchors.topMargin: Style.space(48)
      visible: root.watching && (root.covered || feedback.running)
      color: Commons.Color.popups.background
      border.color: Commons.Color.accent
      radius: Style.cornerRadius
      width: Math.min(parent.width, caption.implicitWidth + Style.space(28))
      height: caption.implicitHeight + Style.space(12)
      Text {
        id: caption
        anchors.centerIn: parent
        width: Math.max(0, parent.width - Style.space(28))
        horizontalAlignment: Text.AlignHCenter
        textFormat: Text.PlainText
        elide: Text.ElideRight
        text: feedback.running ? strings.t("previewAction").arg(strings.t("action." + root.action, root.action))
          : strings.t("cameraOn").arg(strings.t("mode." + root.mode))
        color: Commons.Color.popups.text
        font.family: Style.font.family
        font.pixelSize: Style.font.subtitle
        font.bold: true
      }
    }

    Item {
      id: frame
      property bool gliding: false
      readonly property bool landing: root.hand === "holding"
      readonly property real line: Style.space(3)
      // How much of the border is there: it grows from the corners and closes when the palm has been held.
      property real closed: root.hand === "palm" ? root.palm : root.hand === "" ? 0 : 1
      Behavior on closed { enabled: root.hand === "palm"; NumberAnimation { duration: Style.duration(60) } }
      visible: root.boxed
      x: root.box ? root.box[0] - line : 0
      y: root.box ? root.box[1] - line : 0
      width: root.box ? root.box[2] + 2 * line : 0
      height: root.box ? root.box[3] + 2 * line : 0
      Behavior on x { enabled: frame.gliding; NumberAnimation { duration: Style.duration(180); easing.type: Easing.Bezier; easing.bezierCurve: Style.easeOut } }
      Behavior on y { enabled: frame.gliding; NumberAnimation { duration: Style.duration(180); easing.type: Easing.Bezier; easing.bezierCurve: Style.easeOut } }
      Behavior on width { enabled: frame.gliding; NumberAnimation { duration: Style.duration(180); easing.type: Easing.Bezier; easing.bezierCurve: Style.easeOut } }
      Behavior on height { enabled: frame.gliding; NumberAnimation { duration: Style.duration(180); easing.type: Easing.Bezier; easing.bezierCurve: Style.easeOut } }

      Rectangle {
        anchors.fill: parent
        color: Util.alpha(Commons.Color.accent, root.way !== "" ? 0.9 : frame.landing ? 0.18 : 0)
        Behavior on color { ColorAnimation { duration: Style.duration(120); easing.type: Easing.InOutQuad } }
      }
      Text {
        textFormat: Text.PlainText
        visible: root.way !== ""
        anchors.centerIn: parent
        text: root.way === "left" ? "󰁍" : "󰁔"
        color: Commons.Color.background
        font.family: Style.font.family
        font.pixelSize: Style.font.displayLarge
      }
      Repeater {
        model: 4
        Item {
          id: corner
          required property int index
          readonly property bool atRight: index % 2 === 1
          readonly property bool atBottom: index > 1
          anchors.fill: parent
          Rectangle {
            color: Commons.Color.accent
            width: parent.width / 2 * frame.closed
            height: frame.line
            x: corner.atRight ? parent.width - width : 0
            y: corner.atBottom ? parent.height - height : 0
          }
          Rectangle {
            color: Commons.Color.accent
            width: frame.line
            height: parent.height / 2 * frame.closed
            x: corner.atRight ? parent.width - width : 0
            y: corner.atBottom ? parent.height - height : 0
          }
        }
      }
    }

    Rectangle {
      id: disc
      // For a tilt, and for a hand when there is no window to draw around.
      visible: root.showing && !root.boxed
      readonly property real line: Style.space(6)
      width: Style.space(96)
      height: width
      radius: width / 2
      anchors.horizontalCenter: parent.horizontalCenter
      anchors.bottom: parent.bottom
      anchors.bottomMargin: Style.space(67)
      color: Util.alpha(Commons.Color.background, 0.97)
      opacity: panel.contentRevealed ? 1 : 0

      Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
          strokeColor: Util.alpha(Commons.Color.popups.text, 0.2)
          strokeWidth: disc.line
          fillColor: "transparent"
          PathAngleArc { centerX: disc.width / 2; centerY: disc.height / 2; radiusX: disc.width / 2 - disc.line; radiusY: radiusX; startAngle: 0; sweepAngle: 360 }
        }
        ShapePath {
          strokeColor: Commons.Color.accent
          strokeWidth: disc.line
          fillColor: "transparent"
          capStyle: ShapePath.RoundCap
          // Fills the way the head leans.
          PathAngleArc { centerX: disc.width / 2; centerY: disc.height / 2; radiusX: disc.width / 2 - disc.line; radiusY: radiusX; startAngle: -90; sweepAngle: root.shownHand === "palm" ? 360 * root.palm : root.shownHand !== "" ? 360 : (root.shownSide === "left" ? -360 : 360) * root.progress }
        }
      }

      Text {
        textFormat: Text.PlainText
        anchors.centerIn: parent
        text: root.shownHand === "holding" ? "󰆾" : root.shownHand !== "" ? "\uf256" : root.shownSide === "left" ? "󰁍" : "󰁔"
        color: root.done || root.shownHand === "ready" || root.shownHand === "holding" ? Commons.Color.accent : Commons.Color.popups.text
        font.family: Style.font.family
        font.pixelSize: Style.font.displayLarge
      }
    }
  }
}
