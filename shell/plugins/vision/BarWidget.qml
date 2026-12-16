import QtQuick
import qs.Commons
import qs.Ui

BarWidget {
  id: root
  moduleName: "yamz8.vision"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  // The bar exists once per monitor, the service once. Reading _services makes this follow the service's arrival.
  readonly property var service: {
    var shell = bar ? bar.shell : null
    var _ = shell ? shell._services : null
    return shell && typeof shell.serviceFor === "function" ? shell.serviceFor("yamz8.vision") : null
  }
  property string phase: service ? service.phase : "off"

  readonly property var icons: ({ off: "󱍟", starting: "󱌾", watching: "󱍞", away: "󱍋", dark: "󱌸", paused: "󱍏" })

  Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  WidgetButton {
    anchors.fill: parent
    id: button
    bar: root.bar
    text: root.icons[root.phase] || root.icons.off
    dimmed: root.phase === "off"
    tooltipText: strings.t(root.phase in root.icons ? root.phase : "off")
    onPressed: button => {
      if (root.bar) root.bar.run(button === Qt.RightButton ? "omarchy-vision grab toggle" : "omarchy-vision toggle")
    }
  }
}
