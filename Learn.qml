import QtQuick
import QtQuick.Window
import QtQuick.Controls as Controls
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The guided practice, as omakinesis/learn.py writes it down: windows to practice on, and a strip below them with the
// movement to make, what to do next, and the hands as the camera sees them.
Item {
  id: root

  property var page: ({})
  property bool held: false  // a hand has hold of a window, or could take it
  readonly property bool ended: Array.isArray(page.end)
  readonly property string kind: page.kind || ""
  readonly property string goal: page.goal || ""
  readonly property color ink: Commons.Color.foreground
  readonly property color accent: Commons.Color.accent
  readonly property color quiet: Util.alpha(Commons.Color.foreground, 0.74)

  function tell(signal) { Quickshell.execDetached(["systemctl", "--user", "kill", "--kill-whom=main", "--signal=" + signal, "omakinesis.service"]) }
  function next() { tell("USR1") }
  function stop() { tell("USR2") }
  function key(event) {
    if (event.key === Qt.Key_Escape) stop()
    else if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && (kind !== "none" || ended)) next()
    else return
    event.accepted = true
  }

  // ---- The windows. A new round puts fresh ones in their place.
  readonly property int round: page.round || 0
  // Each round owns exactly three windows. Never let a malformed page create more.
  readonly property int wanted: !ended && page.windows === 3 ? 3 : 0
  property int open: 0
  function lay() { open = 0; Qt.callLater(function() { root.open = root.wanted }) }
  onRoundChanged: lay()
  onWantedChanged: lay()

  Instantiator {
    model: root.open
    FloatingWindow {
      id: practice
      required property int index
      // A window keeps its original identity when the next round is announced.
      Component.onCompleted: title = (root.page.prefix || "") + Quickshell.processId + " " + (index + 1)
      color: Commons.Color.background
      implicitWidth: 480
      implicitHeight: 320

      FocusScope {
        id: scope
        anchors.fill: parent
        focus: true
        readonly property bool current: Window.active
        Keys.onPressed: event => root.key(event)

        Text {
          textFormat: Text.PlainText
          visible: root.kind !== "none"
          anchors.centerIn: parent
          text: practice.index + 1
          color: scope.current ? root.accent : Util.alpha(root.ink, 0.25)
          font.family: Style.font.family
          font.pixelSize: Math.min(scope.width, scope.height) * 0.4
          font.bold: true
          Behavior on color { ColorAnimation { duration: Style.duration(150); easing.type: Easing.InOutQuad } }
        }
        TextEdit {
          id: paper
          visible: root.kind === "none"
          focus: visible
          onVisibleChanged: if (visible) forceActiveFocus()
          anchors.fill: parent
          anchors.margins: Style.space(18)
          wrapMode: TextEdit.Wrap
          textFormat: TextEdit.PlainText
          color: root.ink
          selectionColor: Style.selectionFill
          selectedTextColor: root.ink
          font.family: Style.font.family
          font.pixelSize: Style.font.heading
          Text {
            textFormat: Text.PlainText
            visible: paper.text === ""
            text: "Type here"
            color: root.quiet
            font: paper.font
          }
        }
      }
    }
  }

  // ---- What the camera sees, 30 times a second.
  property var seen: ({ hands: [] })
  FileView {
    id: handsFile
    // Compact screens and the typing lesson have no tracking canvas.
    path: strip.visible && you.visible ? (Quickshell.env("XDG_RUNTIME_DIR") || "") + "/omakinesis/hands.json" : ""
    watchChanges: path !== ""
    printErrors: false
    onFileChanged: reload()
    onLoaded: {
      try {
        var data = JSON.parse(text())
        root.seen = Array.isArray(data.hands) && data.hands.length <= 2
          && data.hands.every(hand => Array.isArray(hand) && hand.length === 42 && hand.every(Number.isFinite))
          ? data : { hands: [] }
      } catch (error) { root.seen = { hands: [] } }
    }
    onLoadFailed: root.seen = { hands: [] }
  }

  // ---- Drawing. A hand is 21 points, from the wrist to the tip of each finger.
  readonly property var openHand: [0.01, 1.0, -0.3, 0.83, -0.58, 0.57, -0.79, 0.38, -1.0, 0.28, -0.26, 0.06, -0.41, -0.29, -0.47, -0.5, -0.51, -0.67, 0.0, 0.0, 0.03, -0.4, 0.07, -0.63, 0.11, -0.81, 0.23, 0.06, 0.36, -0.29, 0.45, -0.48, 0.53, -0.64, 0.43, 0.23, 0.67, 0.07, 0.83, -0.03, 0.98, -0.11]
  readonly property var closedHand: [0.15, 0.99, -0.21, 0.78, -0.44, 0.41, -0.34, 0.1, -0.09, -0.06, -0.26, 0.02, -0.38, -0.28, -0.35, 0.05, -0.28, 0.18, 0.0, 0.0, -0.11, -0.28, -0.12, 0.09, -0.05, 0.18, 0.27, 0.04, 0.17, -0.21, 0.11, 0.19, 0.17, 0.32, 0.56, 0.12, 0.42, -0.08, 0.32, 0.19, 0.35, 0.32]
  readonly property var bones: [[0, 1, 2, 3, 4], [0, 5, 6, 7, 8], [5, 9, 10, 11, 12], [9, 13, 14, 15, 16], [13, 17, 18, 19, 20], [0, 17]]

  function drawHand(ctx, points, color, thick) {
    ctx.lineCap = "round"
    ctx.lineJoin = "round"
    ctx.beginPath()
    for (var p of [0, 5, 9, 13, 17]) p === 0 ? ctx.moveTo(points[0], points[1]) : ctx.lineTo(points[2 * p], points[2 * p + 1])
    ctx.closePath()
    ctx.fillStyle = Util.alpha(color, 0.16)
    ctx.fill()
    // Wide and faint first, so that the lines glow.
    for (var pass of [[thick * 4, 0.14], [thick, 1]]) {
      ctx.lineWidth = pass[0]
      ctx.strokeStyle = Util.alpha(color, pass[1])
      ctx.beginPath()
      for (var bone of bones) for (var i = 0; i < bone.length; i++) {
        var at = 2 * bone[i]
        i === 0 ? ctx.moveTo(points[at], points[at + 1]) : ctx.lineTo(points[at], points[at + 1])
      }
      ctx.stroke()
    }
  }

  function drawHead(ctx, width, height, degrees, full, color) {
    var x = width / 2, r = height * 0.24
    ctx.lineCap = "round"
    ctx.lineWidth = Style.space(2)
    ctx.strokeStyle = color
    ctx.beginPath()
    ctx.moveTo(x - r * 1.9, height)
    ctx.bezierCurveTo(x - r * 1.6, height * 0.82, x + r * 1.6, height * 0.82, x + r * 1.9, height)
    ctx.stroke()
    ctx.save()
    // From the neck, as a head tilts.
    ctx.translate(x, height * 0.76)
    ctx.rotate(degrees * Math.PI / 180)
    ctx.translate(0, -height * 0.32)
    ctx.beginPath()
    ctx.ellipse(-r * 0.8, -r, r * 1.6, r * 2)
    ctx.fillStyle = Util.alpha(color, 0.12)
    ctx.fill()
    ctx.stroke()
    ctx.beginPath()
    for (var side of [-1, 1]) { ctx.moveTo(side * r * 0.5, -r * 0.12); ctx.lineTo(side * r * 0.2, -r * 0.12) }
    ctx.stroke()
    ctx.restore()
    if (full > 0) {
      ctx.lineWidth = Style.space(4)
      ctx.strokeStyle = root.accent
      ctx.beginPath()
      ctx.arc(x, height * 0.46, height * 0.36, -Math.PI / 2, -Math.PI / 2 + (degrees < 0 ? -1 : 1) * full * 2 * Math.PI, degrees < 0)
      ctx.stroke()
    }
  }

  // Where the hands and the window are in the example, t from 0 to 1.
  function example(goal, t) {
    function go(from, to) { var k = Math.max(0, Math.min(1, (t - from) / (to - from))); return k * k * (3 - 2 * k) }
    function mix(a, b, k) { return a + (b - a) * k }
    var fold = go(0.24, 0.32), box = { x: 0.3, y: 0.5, w: 0.36, h: 0.5 }, hands
    if (goal === "seen") return { hands: [{ x: 0.5, y: 0.5, fold: 0 }], ready: true }
    if (goal === "drop" || goal.indexOf("throw") === 0) {
      var side = goal === "throw left" ? -1 : 1, away = goal !== "drop"
      fold -= go(0.8, 0.88)
      var x = 0.5 - side * 0.2 + side * (away ? 0.55 : 0.4) * (away ? go(0.4, 0.62) : go(0.4, 0.74))
      box.x = away ? x + side * 0.6 * go(0.84, 0.96) : x
      return { hands: [{ x: x, y: 0.55, fold: fold }], box: box, ready: t > 0.2, held: fold > 0.5 || away && t > 0.5, way: away && t > 0.55 && t < 0.96 ? side : 0 }
    }
    if (goal.indexOf("pick") === 0) {
      // From another window to the one that is asked for.
      var to = [0.2, 0.5, 0.8][Number(goal.slice(-1)) - 1], from = to > 0.5 ? 0.2 : 0.8, at = from + (to - from) * go(0.3, 0.62)
      var near = [0.2, 0.5, 0.8].reduce((a, b) => Math.abs(b - at) < Math.abs(a - at) ? b : a)
      return { hands: [{ x: at, y: 0.62, fold: go(0.76, 0.84) }], windows: [0.2, 0.5, 0.8], box: { x: near, y: 0.5, w: 0.26, h: 0.6 }, ready: true, held: t > 0.8 }
    }
    if (goal.indexOf("tilt") === 0) return { degrees: (goal === "tilt left" ? -1 : 1) * 24 * (go(0.15, 0.35) - go(0.86, 0.98)), full: t < 0.86 ? go(0.35, 0.78) : 0 }
    var apart = goal === "bigger" || goal === "full screen", whole = goal.indexOf("full screen") >= 0
    var k = apart ? go(0.42, 0.74) : 1 - go(0.42, 0.74), gap = mix(0.17, whole ? 0.37 : 0.29, k)
    fold -= go(0.82, 0.9)
    box = { x: 0.5, y: 0.5, w: mix(0.36, whole ? 0.98 : 0.6, k), h: mix(0.5, whole ? 0.98 : 0.66, k) }
    return { hands: [{ x: 0.5 - gap, y: 0.55, fold: fold, other: true }, { x: 0.5 + gap, y: 0.55, fold: fold }], box: box, ready: t > 0.2, held: fold > 0.5 }
  }

  component Picture: Rectangle {
    id: picture
    property string caption: ""
    property alias canvas: canvas
    signal paint(var ctx)
    width: Style.space(strip.tight ? 144 : 208)
    height: width * 0.75
    anchors.verticalCenter: parent.verticalCenter
    color: Util.alpha(root.ink, 0.04)
    border.color: Util.alpha(root.ink, 0.14)
    border.width: 1
    clip: true
    Canvas {
      id: canvas
      anchors.fill: parent
      onPaint: { var ctx = getContext("2d"); ctx.reset(); picture.paint(ctx) }
      onVisibleChanged: if (visible) requestPaint()
    }
    Text {
      textFormat: Text.PlainText
      x: Style.space(8)
      y: Style.space(6)
      text: picture.caption
      color: root.quiet
      font.family: Style.font.family
      font.pixelSize: Style.font.bodySmall
    }
  }

  // ---- The strip.
  PanelWindow {
    id: strip
    visible: !root.ended && root.page.title !== undefined
    anchors { left: true; right: true; bottom: true }
    readonly property bool compact: width < Style.space(1000)
    readonly property bool tight: width < Style.space(760)
    implicitHeight: Style.space(tight ? 212 : 188)
    exclusiveZone: implicitHeight
    color: Commons.Color.background
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.namespace: "omakinesis-learn"
    // Nobody touches the keyboard for minutes here, and the screensaver would come up in the middle of it.
    IdleInhibitor { window: strip; enabled: strip.visible }

    Rectangle { width: parent.width; height: 1; color: Util.alpha(root.ink, 0.2) }

    Row {
      id: row
      anchors.fill: parent
      anchors.margins: Style.space(strip.compact ? 12 : 16)
      spacing: Style.space(strip.compact ? 12 : 20)

      Picture {
        id: show
        visible: strip.width >= Style.space(600) || root.kind === "none"
        caption: root.kind === "none" ? "Seconds left" : "Do this"
        property real t: 0
        readonly property bool moves: visible && root.goal !== "" && root.goal !== "seen" && root.goal !== "quiet"
        onTChanged: canvas.requestPaint()
        NumberAnimation on t { running: show.moves && !Style.reduceMotion; loops: Animation.Infinite; from: 0; to: 1; duration: Style.duration(root.kind === "one" ? 3200 : 3800) }
        Connections { target: root; function onGoalChanged() { show.canvas.requestPaint() } }
        onPaint: ctx => {
          if (root.goal === "" || root.goal === "quiet") return
          // Without motion, the moment that says most.
          var e = root.example(root.goal, Style.reduceMotion ? 0.7 : t), size = height * 0.2
          if (e.degrees !== undefined) return root.drawHead(ctx, width, height, e.degrees, e.full, root.ink)
          for (var other of e.windows || []) {
            ctx.strokeStyle = Util.alpha(root.ink, 0.25)
            ctx.lineWidth = 1
            ctx.strokeRect((other - 0.13) * width, 0.2 * height, 0.26 * width, 0.6 * height)
          }
          if (e.way) {
            var bar = width * 0.08
            ctx.fillStyle = Util.alpha(root.accent, 0.9)
            ctx.fillRect(e.way > 0 ? width - bar : 0, 0, bar, height)
          }
          if (e.box) {
            var b = e.box, w = b.w * width, h = b.h * height
            ctx.fillStyle = Util.alpha(root.accent, e.held ? 0.2 : 0.05)
            ctx.strokeStyle = e.ready ? root.accent : Util.alpha(root.ink, 0.35)
            ctx.lineWidth = Style.space(2)
            ctx.fillRect(b.x * width - w / 2, b.y * height - h / 2, w, h)
            ctx.strokeRect(b.x * width - w / 2, b.y * height - h / 2, w, h)
          }
          for (var hand of e.hands) {
            var points = []
            for (var i = 0; i < 42; i++) {
              var v = root.openHand[i] + (root.closedHand[i] - root.openHand[i]) * hand.fold
              points.push(i % 2 ? hand.y * height + v * size : hand.x * width + (hand.other ? -v : v) * size)
            }
            root.drawHand(ctx, points, root.ink, Style.space(2))
          }
        }
        Text {
          textFormat: Text.PlainText
          visible: root.goal === "quiet"
          anchors.centerIn: parent
          text: root.page.left || 0
          color: root.accent
          font.family: Style.font.family
          font.pixelSize: Style.space(56)
          font.bold: true
        }
      }

      Item {
        id: instructions
        width: Math.max(1, row.width - buttons.width - row.spacing
          - (show.visible ? show.width + row.spacing : 0) - (you.visible ? you.width + row.spacing : 0))
        height: row.height

        Text {
          id: heading
          width: Math.min(implicitWidth, parent.width)
          elide: Text.ElideRight
          textFormat: Text.PlainText
          text: root.page.title || ""
          color: root.accent
          font.family: Style.font.family
          font.pixelSize: Style.font.title
          font.bold: true
        }
        Text {
          textFormat: Text.PlainText
          x: heading.width + Style.space(12)
          width: Math.max(0, parent.width - x)
          visible: implicitWidth <= width
          elide: Text.ElideRight
          text: root.page.does || ""
          color: root.quiet
          font.family: Style.font.family
          font.pixelSize: Style.font.title
        }
        Text {
          id: prompt
          textFormat: Text.PlainText
          anchors.top: heading.bottom
          anchors.topMargin: Style.space(6)
          width: parent.width
          height: Style.space(strip.tight ? 72 : 48)
          verticalAlignment: Text.AlignVCenter
          wrapMode: Text.WordWrap
          elide: Text.ElideRight
          fontSizeMode: Text.Fit
          minimumPixelSize: Style.font.heading
          text: (root.page.tone === "good" ? "󰄬 " : "") + (root.page.text || "")
          color: root.page.tone === "good" ? root.accent : root.page.tone === "bad" ? Commons.Color.warning : root.ink
          font.family: Style.font.family
          font.pixelSize: Style.space(26)
          font.bold: true
        }
        Text {
          textFormat: Text.PlainText
          anchors.top: prompt.bottom
          anchors.topMargin: Style.space(4)
          width: parent.width
          height: Math.max(0, goals.y - y - Style.space(4))
          wrapMode: Text.WordWrap
          elide: Text.ElideRight
          // What makes it harder than it has to be comes before the explanation.
          text: root.page.warn ? "󰀪 " + root.page.warn : (root.page.how || "")
          color: root.page.warn ? Commons.Color.warning : root.quiet
          font.family: Style.font.family
          font.pixelSize: Style.font.body
        }
        Row {
          id: goals
          anchors.bottom: parent.bottom
          spacing: Style.space(8)
          visible: implicitWidth <= parent.width
          Repeater {
            model: (root.page.goals || []).length
            Rectangle {
              id: step
              required property int index
              readonly property bool over: index < root.page.at
              readonly property bool current: index === root.page.at
              width: name.implicitWidth + Style.space(20)
              height: Style.space(26)
              color: over ? Util.alpha(root.accent, 0.2) : "transparent"
              border.width: 1
              border.color: over || current ? root.accent : Util.alpha(root.ink, 0.2)
              Text {
                id: name
                textFormat: Text.PlainText
                anchors.centerIn: parent
                text: (step.over ? "󰄬 " : "") + ((root.page.goals || [])[step.index] || "")
                color: step.over || step.current ? root.ink : root.quiet
                font.family: Style.font.family
                font.pixelSize: Style.font.body
              }
            }
          }
        }
        Text {
          visible: !goals.visible
          anchors.bottom: parent.bottom
          width: parent.width
          elide: Text.ElideRight
          textFormat: Text.PlainText
          text: {
            var names = root.page.goals || [], at = root.page.at || 0
            return at < names.length ? (at + 1) + " of " + names.length + "   " + names[at] : "Complete"
          }
          color: root.accent
          font.family: Style.font.family
          font.pixelSize: Style.font.body
        }
      }

      Picture {
        id: you
        visible: !strip.compact && root.kind !== "none"
        caption: "You"
        readonly property bool empty: root.kind === "head" ? typeof root.seen.roll !== "number" : !(root.seen.hands || []).length
        Connections { target: root; function onSeenChanged() { you.canvas.requestPaint() } }
        onPaint: ctx => {
          if (root.kind === "head") {
            if (!empty) root.drawHead(ctx, width, height, root.seen.roll, root.seen.progress || 0, root.ink)
            return
          }
          var scale = width / 1000
          for (var hand of root.seen.hands || []) root.drawHand(ctx, hand.map(v => v * scale), root.held ? root.accent : root.ink, Style.space(2))
        }
        Text {
          textFormat: Text.PlainText
          visible: you.empty
          anchors.centerIn: parent
          text: root.kind === "head" ? "Looking for your face" : "No hand in view"
          color: root.quiet
          font.family: Style.font.family
          font.pixelSize: Style.font.body
        }
      }

      Column {
        id: buttons
        width: Style.space(76)
        spacing: Style.space(8)
        Button { width: parent.width; text: "Skip"; bordered: true; onClicked: root.next() }
        Button { width: parent.width; text: "Stop"; bordered: true; onClicked: root.stop() }
        Text {
          textFormat: Text.PlainText
          width: parent.width
          horizontalAlignment: Text.AlignHCenter
          text: (root.page.index + 1) + " of " + root.page.count
          color: root.quiet
          font.family: Style.font.family
          font.pixelSize: Style.font.body
        }
      }
    }
  }

  // ---- How it went.
  PanelWindow {
    id: end
    visible: root.ended
    readonly property int inset: Style.space(20)
    readonly property int availableHeight: screen ? screen.height - 2 * inset : Style.space(640)
    implicitWidth: screen ? Math.min(Style.space(620), screen.width - 2 * inset) : Style.space(620)
    implicitHeight: card.implicitHeight + 2 * inset
    color: Commons.Color.background
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.namespace: "omakinesis-learn"
    WlrLayershell.keyboardFocus: visible ? WlrKeyboardFocus.Exclusive : WlrKeyboardFocus.None

    Rectangle { anchors.fill: parent; color: "transparent"; border.color: root.accent; border.width: Style.space(2) }
    Column {
      id: card
      focus: root.ended
      Keys.onPressed: event => {
        if (event.key === Qt.Key_Up || event.key === Qt.Key_Down) {
          var delta = (event.key === Qt.Key_Down ? 1 : -1) * Style.space(40)
          results.contentY = Math.max(0, Math.min(results.contentY + delta, results.contentHeight - results.height))
          event.accepted = true
        } else root.key(event)
      }
      x: end.inset
      y: end.inset
      width: parent.width - 2 * x
      spacing: Style.space(12)
      Text {
        textFormat: Text.PlainText
        id: title
        text: "How it went"
        color: root.ink
        font.family: Style.font.family
        font.pixelSize: Style.font.display
        font.bold: true
      }
      Text {
        id: summary
        textFormat: Text.PlainText
        readonly property int done: (root.page.end || []).reduce((n, lesson) => n + lesson.done, 0)
        readonly property int total: (root.page.end || []).reduce((n, lesson) => n + lesson.of, 0)
        text: done + " of " + total + " goals completed"
        color: root.accent
        font.family: Style.font.family
        font.pixelSize: Style.font.heading
      }
      // On a small display keep the summary, camera status and Done within reach.
      Flickable {
        id: results
        width: card.width
        height: Math.min(contentHeight, Math.max(1, end.availableHeight - 2 * end.inset
          - title.height - summary.height - footer.height - 3 * card.spacing))
        contentWidth: width
        contentHeight: body.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        WheelScroll { flickable: results }
        Controls.ScrollBar.vertical: Controls.ScrollBar {
          policy: results.contentHeight > results.height ? Controls.ScrollBar.AlwaysOn : Controls.ScrollBar.AlwaysOff
        }
        Column {
          id: body
          width: results.width - Style.space(16)
          spacing: card.spacing
          Repeater {
            model: root.page.end || []
            Item {
              id: line
              required property var modelData
              readonly property bool all: modelData.done >= modelData.of
              width: body.width
              height: words.height
              Text {
                textFormat: Text.PlainText
                text: line.all ? "󰄬" : line.modelData.done + "/" + line.modelData.of
                color: line.all ? root.accent : Commons.Color.warning
                font.family: Style.font.family
                font.pixelSize: Style.font.heading
              }
              Column {
                id: words
                x: Style.space(48)
                width: parent.width - x
                Text {
                  textFormat: Text.PlainText
                  text: line.modelData.title
                  color: root.ink
                  font.family: Style.font.family
                  font.pixelSize: Style.font.heading
                }
                Text {
                  textFormat: Text.PlainText
                  visible: text !== ""
                  width: parent.width
                  wrapMode: Text.WordWrap
                  text: line.modelData.missed ? line.modelData.missed + (line.modelData.missed === 1 ? " try" : " tries") + " missed. " + line.modelData.why : ""
                  color: root.quiet
                  font.family: Style.font.family
                  font.pixelSize: Style.font.body
                }
              }
            }
          }
          Text {
            textFormat: Text.PlainText
            visible: text !== ""
            width: body.width
            wrapMode: Text.WordWrap
            text: root.page.recommendation || ""
            color: root.accent
            font.family: Style.font.family
            font.pixelSize: Style.font.body
          }
        }
      }
      Item {
        id: footer
        width: card.width
        height: Math.max(status.height, doneButton.height)
        Text {
          id: status
          textFormat: Text.PlainText
          anchors.verticalCenter: parent.verticalCenter
          width: parent.width - doneButton.width - card.spacing
          wrapMode: Text.WordWrap
          text: "Camera off. Results close automatically after " + (root.page.timeout || 60) + " seconds."
          color: root.quiet
          font.family: Style.font.family
          font.pixelSize: Style.font.body
        }
        Button {
          id: doneButton
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          text: "Done"
          bordered: true
          onClicked: root.next()
        }
      }
    }
  }
}
