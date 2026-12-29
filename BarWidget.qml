import QtQuick
import Quickshell
import qs.Commons
import qs.Ui

BarWidget {
  id: root
  moduleName: "yamz8.omakinesis"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  // One instance per monitor, one service. The privacy check must see a real
  // widget, including after the shell replaces the service during a reload.
  readonly property var service: {
    var shell = bar ? bar.shell : null
    // Some hosts publish the service map directly. The scoped plugin API uses serviceFor alone.
    var _ = shell && "_services" in shell ? shell._services : null
    return shell && typeof shell.serviceFor === "function" ? shell.serviceFor(moduleName) : null
  }
  readonly property bool acceptsUnderFullscreen: true
  readonly property bool attached: !!bar && !bar.barHidden && !inTraySection && visible && opacity > 0
    && button.visible && button.opacity > 0 && width > 0 && height > 0
    && (button.active ? button.activeColor : button.foreground).a > 0
    && !!root.QsWindow.window && root.QsWindow.window.visible && mark.status === FontLoader.Ready

  onServiceChanged: if (service) service.registerMark(root)
  Component.onDestruction: if (service) service.unregisterMark(root)

  property string phase: service ? service.phase : "off"
  readonly property string mode: service ? service.mode : "off"
  property bool opened: false
  function close() { opened = false }

  function run(action) {
    close()
    // The first click is also how the software is installed, before there is a PATH entry.
    var program = decodeURIComponent(Qt.resolvedUrl("bin/omakinesis").toString().replace(/^file:\/\//, ""))
    if (action === "check") {
      // This launcher takes one shell command. Quote the resolved path, even inside a directory named with an apostrophe.
      Quickshell.execDetached(["omarchy-launch-floating-terminal-with-presentation", "'" + program.replace(/'/g, "'\\''") + "' check"])
    } else {
      Quickshell.execDetached([program].concat(action.split(" ")))
    }
  }

  // The shared bar tooltip may interpret markup. The raw name is only shown in plain text.
  function plainTip(value) {
    return String(value).replace(/</g, "‹").replace(/>/g, "›").replace(/[\x00-\x1f\x7f]/g, " ")
  }

  FontLoader { id: mark; source: Qt.resolvedUrl("fonts/omakinesis.ttf") }
  Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.phase === "off" || root.phase === "results" ? "\ue001" : root.phase === "starting" || root.phase === "watching" ? "\ue000" : "\ue002"
    fontFamily: mark.name
    active: root.phase === "starting"
    dimmed: root.phase === "off" || root.phase === "results"
    tooltipText: {
      var s = root.service
      var title = root.phase === "off" ? strings.t("off") : strings.t("status").arg(strings.t("mode." + root.mode)).arg(strings.t(root.phase))
      if (root.phase === "results") return title + "\n" + strings.t("closeHint")
      if (s && s.camera && root.phase !== "off") title += "\n" + root.plainTip(s.camera)
      return title + "\n" + strings.t(s && s.options.grab ? "grabOn" : "grabOff")
        + "\n" + strings.t(root.phase === "off" ? "startHint" : "stopHint")
    }
    onPressed: button => {
      if (button === Qt.RightButton) {
        if (!root.opened && root.service) root.service.readOptions()
        root.opened = !root.opened
      } else if (button === Qt.LeftButton) {
        root.run(root.phase === "off" ? "toggle" : "off")
      }
    }
  }

  PopupCard {
    id: popup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.opened
    contentWidth: popup.fittedContentWidth(Style.space(350))
    contentHeight: popup.fittedContentHeight(form.implicitHeight)

    Flickable {
      anchors.fill: parent
      clip: true
      contentWidth: width
      contentHeight: form.implicitHeight
      boundsBehavior: Flickable.StopAtBounds
      Keys.onEscapePressed: root.close()
      onVisibleChanged: if (!visible) contentY = 0

      CameraControls {
        id: form
        width: parent.width
        service: root.service
        onRun: action => root.run(action)
      }
    }
  }
}
