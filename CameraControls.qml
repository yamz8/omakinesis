import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

Column {
  id: root
  required property var service
  signal run(string action)

  readonly property var options: service ? service.options : ({})
  readonly property var proposed: service ? service.proposed : ({})
  readonly property bool running: !!service && service.phase !== "off"
  readonly property bool canEdit: !!service && (!running || service.mode === "live" || service.mode === "preview")
  readonly property bool canPreview: !running || service.mode === "live"
  readonly property bool hasProposal: !running && Number.isFinite(proposed.angle) && Number.isFinite(proposed.hold)
  readonly property bool previewing: running && service.mode === "preview" && service.phase === "watching"
  readonly property string trackingText: {
    if (!running || !service.watching || !service.fps) return ""
    var parts = [strings.t("fps").arg(Commons.I18n.formatNumber(service.fps))]
    if (service.face !== null) parts.push(strings.t("face").arg(seen(service.face)))
    if (service.handSeen !== null && (!canEdit || options.grab))
      parts.push(strings.t("hand").arg(seen(service.handSeen)))
    return parts.join(" · ")
  }
  readonly property color ink: Commons.Color.popups.text
  readonly property color quiet: Util.alpha(ink, 0.72)
  readonly property int gap: Style.space(8)
  spacing: gap
  Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  component Label: Text {
    textFormat: Text.PlainText
    color: root.ink
    font.family: Style.font.family
    font.pixelSize: Style.font.body
    elide: Text.ElideRight
  }

  component Action: Button {
    bordered: true
    Accessible.role: Accessible.Button
    Accessible.name: text
    Accessible.onPressAction: clicked()
    foreground: root.ink
    horizontalPadding: Style.space(6)
    verticalPadding: Style.space(6)
    focusable: true
  }

  Row {
    width: parent.width
    spacing: root.gap
    Label {
      width: parent.width - badge.width - parent.spacing
      text: "Omakinesis"
      font.bold: true
      font.pixelSize: Style.font.heading
    }
    Label {
      id: badge
      anchors.verticalCenter: parent.verticalCenter
      color: root.running ? Commons.Color.accent : root.quiet
      text: root.running ? strings.t("mode." + root.service.mode) : strings.t("off")
      font.bold: true
    }
  }

  Column {
    width: parent.width
    spacing: Style.space(3)
    visible: root.running
    Label {
      width: parent.width
      text: root.service && root.service.camera ? root.service.camera : ""
      visible: text !== "" && root.service.phase !== "results" && root.service.phase !== "lost"
    }
    Label {
      width: parent.width
      text: root.running ? strings.t(root.service.phase) : ""
      color: root.quiet
    }
    Label {
      width: parent.width
      visible: text !== ""
      text: root.trackingText
      wrapMode: Text.WordWrap
      color: root.quiet
    }
    Label {
      width: parent.width
      visible: root.previewing
      text: root.previewing && root.service.action ? strings.t("lastPreview").arg(strings.t("action." + root.service.action, root.service.action)) : strings.t("previewHint")
      color: Commons.Color.accent
      wrapMode: Text.WordWrap
    }
  }

  Row {
    width: parent.width
    spacing: root.gap
    Action {
      width: (parent.width - parent.spacing) / 2
      visible: !root.running
      text: strings.t("preview")
      selected: true
      onClicked: root.run("preview")
    }
    Action {
      width: root.canPreview ? (parent.width - parent.spacing) / 2 : parent.width
      text: strings.t(!root.running ? "start" : root.service.phase === "results" ? "close" : "stop")
      selected: root.running
      onClicked: root.run(root.running ? "off" : "on")
    }
    Action {
      width: (parent.width - parent.spacing) / 2
      visible: root.running && root.canPreview
      text: strings.t("preview")
      onClicked: root.run("preview")
    }
  }

  Label {
    width: parent.width
    visible: !root.running
    text: strings.t("previewHint")
    color: root.quiet
    wrapMode: Text.WordWrap
  }

  Rectangle { visible: root.canEdit; width: parent.width; height: 1; color: Util.alpha(root.ink, 0.2) }

  Row {
    visible: root.canEdit
    width: parent.width
    spacing: root.gap
    Label {
      id: section
      text: strings.t("gestures")
      font.bold: true
    }
    Label {
      width: parent.width - section.width - parent.spacing
      color: root.quiet
      horizontalAlignment: Text.AlignRight
      text: root.options.tilt === false ? strings.t("tiltOff")
        : strings.t("thresholds").arg(Commons.I18n.formatNumber(root.options.angle || 16))
          .arg(Commons.I18n.formatNumber(root.options.hold || 0.8))
    }
  }

  function seen(value) { return strings.t(value ? "yes" : "no") }

  Column {
    width: parent.width
    visible: root.canEdit
    Repeater {
      model: ["tilt", "grab", "throw", "stretch", "fullscreen"]
      delegate: Item {
        id: row
        required property string modelData
        width: root.width
        height: Math.max(Style.space(34), knob.implicitHeight)
        activeFocusOnTab: true
        Accessible.role: Accessible.CheckBox
        Accessible.name: optionLabel.text
        Accessible.checkable: true
        Accessible.checked: knob.checked
        Accessible.onPressAction: flip()
        Accessible.onToggleAction: flip()
        function flip() { root.run(modelData + (knob.checked ? " off" : " on")) }
        Keys.onSpacePressed: flip()
        Keys.onReturnPressed: flip()
        Keys.onEnterPressed: flip()

        Rectangle {
          anchors.fill: parent
          color: hit.containsMouse || row.activeFocus ? Style.hoverFillFor(root.ink, Commons.Color.accent) : "transparent"
          radius: Style.cornerRadius
        }
        Label {
          id: optionLabel
          anchors.left: parent.left
          anchors.leftMargin: row.modelData === "fullscreen" ? Style.space(24)
            : row.modelData === "throw" || row.modelData === "stretch" ? Style.space(12) : 0
          anchors.right: knob.left
          anchors.rightMargin: root.gap
          anchors.verticalCenter: parent.verticalCenter
          text: strings.t("option." + row.modelData)
        }
        ToggleSwitch {
          id: knob
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          trackHeight: Style.space(18)
          interactive: false
          foreground: root.ink
          checked: row.modelData === "tilt" ? root.options.tilt !== false : root.options[row.modelData] === true
        }
        MouseArea {
          id: hit
          anchors.fill: parent
          hoverEnabled: true
          cursorShape: Qt.PointingHandCursor
          onClicked: row.flip()
        }
      }
    }
  }

  Rectangle { visible: root.canEdit; width: parent.width; height: 1; color: Util.alpha(root.ink, 0.2) }

  Row {
    visible: root.canEdit
    width: parent.width
    spacing: root.gap
    readonly property real cell: root.running ? (width - spacing) / 2 : (width - spacing * 2) / 3
    Action {
      width: parent.cell
      visible: !root.running
      text: strings.t("check")
      onClicked: root.run("check")
    }
    Action {
      width: parent.cell
      text: strings.t("learn")
      onClicked: root.run("learn")
    }
    Action {
      width: parent.cell
      text: strings.t("calibrate")
      onClicked: root.run("learn --calibrate")
    }
  }

  Column {
    visible: root.hasProposal
    width: parent.width
    spacing: root.gap
    Label {
      width: parent.width
      color: root.quiet
      visible: Number.isFinite(root.proposed.hand_scale)
      text: !visible ? "" : strings.t("scale").arg(Commons.I18n.formatNumber(root.proposed.hand_scale, 2))
    }
    Action {
      width: parent.width
      text: !visible ? "" : strings.t("apply").arg(Commons.I18n.formatNumber(root.proposed.angle))
        .arg(Commons.I18n.formatNumber(root.proposed.hold, 2))
      onClicked: root.run("apply-calibration")
    }
  }
}
