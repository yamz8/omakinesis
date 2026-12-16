import QtQuick
import QtQuick.Shapes
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Follows what omarchy-vision writes about itself, and draws the ring that fills while a tilt or an open palm is held.
Item {
  id: root

  property var shell: null
  property var manifest: null
  property string omarchyPath: ""

  property string phase: "off"
  property string side: ""
  property real progress: 0
  property bool done: false
  readonly property bool tilting: side !== "" || done
  property string hand: ""  // palm, ready or holding
  property real palm: 0
  readonly property bool showing: tilting || hand !== ""
  // The disc fades out after the hand is gone, so it keeps showing what it showed last.
  property string shownHand: ""
  onHandChanged: if (hand !== "") shownHand = hand
  onTiltingChanged: if (tilting && hand === "") shownHand = ""

  function apply(json) {
    var next
    try { next = JSON.parse(json) } catch (error) { return }
    phase = String(next.phase || "off")
    var nextSide = next.side === "left" || next.side === "right" ? next.side : ""
    if (nextSide !== "") {
      // Stays full for a moment after the switch, so that it is seen to have counted.
      done = next.progress >= 1
      if (done) linger.restart()
      shownSide = nextSide
      progress = Number(next.progress) || 0
    }
    side = nextSide
    palm = Number(next.palm) || 0
    hand = ["palm", "ready", "holding"].indexOf(next.hand) >= 0 ? next.hand : ""
  }
  property string shownSide: "right"

  Timer { id: linger; interval: 350; onTriggered: root.done = false }

  FileView {
    id: file
    path: (Quickshell.env("XDG_RUNTIME_DIR") || "") + "/omarchy-vision/state.json"
    watchChanges: true
    printErrors: false
    onFileChanged: reload()
    onLoaded: root.apply(text())
    onLoadFailed: { root.phase = "off"; root.side = ""; root.hand = "" }
  }

  IpcHandler {
    target: "yamz8.vision"
    // The file does not exist until the first start after login, and a missing file can't be watched.
    function refresh(): string { file.reload(); return "ok" }
    function state(): string { return JSON.stringify({ phase: root.phase, side: root.side, progress: root.progress, hand: root.hand, shown: root.showing }) }
  }

  OverlayWindow {
    id: panel
    shown: root.showing
    shownKeyboardFocus: WlrKeyboardFocus.None
    WlrLayershell.namespace: "omarchy-vision"
    mask: Region {}

    Rectangle {
      id: disc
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
