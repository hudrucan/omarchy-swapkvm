pragma ComponentBehavior: Bound
import QtQuick
import Quickshell.Bluetooth
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui as Ui

Ui.BarWidget {
  id: root
  moduleName: "desk.swapkvm"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  readonly property string cliPath: decodeURIComponent(String(Qt.resolvedUrl("bin/swapkvm")).slice(7))
  property bool popupOpen: false
  property bool switching: switchProcess.running
  property string switchError: ""
  property bool switchFailed: false
  property string statusError: ""
  property bool statusFailed: false
  property string monitorHost: "unknown"
  property string mouseName: ""
  property string keyboardName: ""
  readonly property var devices: Bluetooth.devices ? Bluetooth.devices.values : []

  function close() {
    root.popupOpen = false
  }

  function deviceStatus(name: string): string {
    if (!name)
      return strings.t("status.unknown")
    const connected = root.devices.some(device => device.deviceName === name && device.connected)
    return strings.t(connected ? "device.connected" : "device.disconnected")
  }

  function refresh() {
    if (!statusProcess.running) {
      root.monitorHost = "unknown"
      statusProcess.running = true
    }
  }

  onPopupOpenChanged: {
    if (root.popupOpen && root.bar && !root.switching)
      root.refresh()
  }

  Commons.Translations {
    id: strings
    directory: Qt.resolvedUrl("i18n")
  }

  Process {
    id: statusProcess
    command: ["/usr/bin/python3", "-I", root.cliPath, "status", "--json", "--monitor-only"]
    stdout: StdioCollector { id: statusOutput; waitForEnd: true }
    stderr: StdioCollector { id: statusStderr; waitForEnd: true }
    onExited: function(exitCode) {
      root.statusFailed = exitCode !== 0
      try {
        const result = JSON.parse(statusOutput.text)
        root.mouseName = result.devices?.mouse?.name || ""
        root.keyboardName = result.devices?.keyboard?.name || ""
        root.monitorHost = result.monitor?.host || "unknown"
        root.statusError = String(result.errors?.settings || result.errors?.monitor || "").slice(0, 600)
      } catch (_) {
        root.statusFailed = true
        root.statusError = statusStderr.text.trim().slice(0, 600)
      }
    }
  }

  Process {
    id: switchProcess
    command: ["/usr/bin/python3", "-I", root.cliPath, "mac"]
    stderr: StdioCollector { id: switchStderr; waitForEnd: true }
    onExited: function(exitCode) {
      root.switchFailed = exitCode !== 0
      root.switchError = root.switchFailed ? switchStderr.text.trim().slice(0, 600) : ""
      if (root.popupOpen)
        root.refresh()
    }
  }

  Ui.WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.switching ? "󰔛" : root.switchFailed ? "󰀪" : "󰓡"
    active: root.switchFailed
    tooltipText: strings.t(root.switching ? "switch.running" : "tooltip")
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.LeftButton)
        root.popupOpen = !root.popupOpen
    }
  }

  Ui.PopupCard {
    id: popup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.popupOpen
    contentWidth: popup.fittedContentWidth(Style.space(310))
    contentHeight: popup.fittedContentHeight(column.implicitHeight)

    Column {
      id: column
      width: parent.width
      spacing: Style.space(8)

      component StatusText: Text {
        width: column.width
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        // Shell theme tokens are declared as QtObjects.
        // qmllint disable missing-property
        color: Commons.Color.popups.text
        font.family: Style.font.family
        font.pixelSize: Style.font.body
        // qmllint enable missing-property
      }

      StatusText {
        text: strings.t("row.monitor").arg(statusProcess.running ? strings.t("status.reading")
          : strings.t("monitor." + root.monitorHost))
      }
      StatusText { text: strings.t("row.mouse").arg(root.deviceStatus(root.mouseName)) }
      StatusText { text: strings.t("row.keyboard").arg(root.deviceStatus(root.keyboardName)) }

      StatusText {
        visible: root.statusFailed && !root.switching && !statusProcess.running
        text: strings.t("status.error").arg(root.statusError || strings.t("error.unknown"))
        maximumLineCount: 4
        elide: Text.ElideRight
      }
      StatusText {
        visible: root.switchFailed && !root.switching
        text: strings.t("switch.error").arg(root.switchError || strings.t("error.unknown"))
        maximumLineCount: 5
        elide: Text.ElideRight
      }

      Item {
        width: column.width
        height: Style.space(2)
      }

      Ui.Button {
        width: column.width
        bordered: true
        text: strings.t(root.switching ? "switch.running" : "switch.mac")
        enabled: !root.switching && !statusProcess.running && root.mouseName !== ""
        onClicked: {
          root.switchFailed = false
          root.switchError = ""
          switchProcess.running = true
        }
      }
    }
  }
}
