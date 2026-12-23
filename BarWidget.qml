import QtQuick
import qs.Commons
import qs.Ui

BarWidget {
  id: root
  moduleName: "yamz8.omakinesis"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  // The bar exists once per monitor, the service once. Reading _services makes this follow the service's arrival.
  readonly property var service: {
    var shell = bar ? bar.shell : null
    var _ = shell ? shell._services : null
    return shell && typeof shell.serviceFor === "function" ? shell.serviceFor("yamz8.omakinesis") : null
  }
  property string phase: service ? service.phase : "off"

  // The mark is a window lifted off two waves, drawn by tools/mark.py: filled while it follows you, outlined when off,
  // and without its waves when it is on with nobody to follow.
  FontLoader { id: mark; source: Qt.resolvedUrl("fonts/omakinesis.ttf") }
  readonly property var icons: ({ off: "\ue001", starting: "\ue001", watching: "\ue000", away: "\ue002", dark: "\ue002", paused: "\ue002", lost: "\ue002" })

  Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  WidgetButton {
    anchors.fill: parent
    id: button
    bar: root.bar
    text: root.icons[root.phase] || root.icons.off
    fontFamily: mark.name
    dimmed: root.phase === "off"
    tooltipText: strings.t(root.phase in root.icons ? root.phase : "off")
    onPressed: button => {
      // By its place in this folder, since the command itself is only there after the setup, which the first click starts.
      var command = "'" + decodeURIComponent(Qt.resolvedUrl("bin/omakinesis").toString().replace("file://", "")).replace(/'/g, "'\\''") + "'"
      if (root.bar) root.bar.run(command + (button === Qt.RightButton ? " grab toggle" : " toggle"))
    }
  }
}
