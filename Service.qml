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

  property string phase: "off"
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
    var nextHand = ["palm", "ready", "holding", "spread"].indexOf(next.hand) >= 0 ? next.hand : ""
    // Only from one landing place to another. A new border is where it belongs at once.
    frame.gliding = (nextHand === "holding" && hand === "holding" || nextHand === "ready" && hand === "ready" || nextHand === "spread" && (hand === "spread" || hand === "ready")) && box !== null
    box = Array.isArray(next.box) && next.box.length === 4 ? next.box : null
    way = nextHand === "holding" && (next.way === "left" || next.way === "right") ? next.way : ""
    hand = nextHand
  }
  property string shownSide: "right"

  Timer { id: linger; interval: 350; onTriggered: root.done = false }

  FileView {
    id: file
    path: (Quickshell.env("XDG_RUNTIME_DIR") || "") + "/omakinesis/state.json"
    watchChanges: true
    printErrors: false
    onFileChanged: reload()
    onLoaded: root.apply(text())
    onLoadFailed: { root.phase = "off"; root.side = ""; root.hand = ""; root.box = null }
  }

  // The guided practice, only there while it runs.
  property var lesson: ({})
  FileView {
    id: lessonFile
    path: (Quickshell.env("XDG_RUNTIME_DIR") || "") + "/omakinesis/learn.json"
    watchChanges: true
    printErrors: false
    onFileChanged: reload()
    onLoaded: { try { root.lesson = JSON.parse(text()) } catch (error) {} }
    onLoadFailed: root.lesson = ({})
  }
  Loader {
    active: root.lesson.on === true
    sourceComponent: Learn { page: root.lesson; held: root.hand === "ready" || root.hand === "holding" || root.hand === "spread" }
  }

  IpcHandler {
    target: "yamz8.omakinesis"
    // The file does not exist until the first start after login, and a missing file can't be watched.
    function refresh(): string { file.reload(); lessonFile.reload(); return "ok" }
    function state(): string { return JSON.stringify({ phase: root.phase, side: root.side, progress: root.progress, hand: root.hand, box: root.box, shown: root.showing }) }
  }

  OverlayWindow {
    id: panel
    shown: root.showing
    shownKeyboardFocus: WlrKeyboardFocus.None
    WlrLayershell.namespace: "omakinesis"
    mask: Region {}
    // A movement is somebody at the computer, like a key.
    IdleInhibitor { window: panel; enabled: root.showing }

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
      visible: !root.boxed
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
