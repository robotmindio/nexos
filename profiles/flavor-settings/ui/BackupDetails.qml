import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kcmutils as KCM
import org.kde.kirigami as Kirigami

KCM.SimpleKCM {
    id: page

    readonly property bool system: kcm.backups.selected.system === true
    readonly property bool working: kcm.busy || kcm.updates.busy || kcm.backups.busy
    readonly property bool hasContents: kcm.backups.paths.length > 0 || kcm.backups.packages.length > 0
    readonly property var flavorNames: ({
        "server": qsTr("NexOS Server"),
        "desktop": qsTr("NexOS Desktop"),
        "server-nes": qsTr("NexOS Server Nes Flavor"),
        "desktop-nes": qsTr("NexOS Desktop Nes Flavor")
    })
    title: system ? qsTr("System backup") : qsTr("Personal backup")

    ColumnLayout {
        ColumnLayout {
            Layout.fillWidth: true
            Layout.margins: Kirigami.Units.largeSpacing * 2
            spacing: Kirigami.Units.largeSpacing

            ColumnLayout {
                Layout.fillWidth: true
                spacing: Kirigami.Units.smallSpacing

                Kirigami.Heading {
                    Layout.fillWidth: true
                    level: 2
                    text: kcm.backups.selected.date || ""
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                }

                Controls.Label {
                    Layout.fillWidth: true
                    visible: kcm.backups.savedFlavor.length > 0
                    text: qsTr("Saved on %1").arg(page.flavorNames[kcm.backups.savedFlavor] || kcm.backups.savedFlavor)
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                }
            }

            Flow {
                Layout.fillWidth: true
                spacing: Kirigami.Units.smallSpacing

                Controls.Button {
                    text: qsTr("Restore backup…")
                    icon.name: "document-revert"
                    highlighted: true
                    enabled: !page.working && kcm.backups.canRestore
                        && (!page.system || kcm.backups.pendingPhase === "" || kcm.backups.pendingPhase === "blocked")
                    onClicked: confirmRestore.open()
                }

                Controls.Button {
                    visible: !page.system
                    text: qsTr("Export backup…")
                    icon.name: "document-export"
                    flat: true
                    enabled: !page.working && kcm.backups.selected.id !== undefined
                    onClicked: portable.choose(false)
                }
            }

            BackupFeedback {
                Layout.fillWidth: true
            }

            Kirigami.InlineMessage {
                Layout.fillWidth: true
                visible: !kcm.backups.busy && !kcm.backups.failed && !kcm.backups.canRestore
                type: Kirigami.MessageType.Information
                text: qsTr("This configuration copy has no bootable system version to restore.")
            }

            ColumnLayout {
                Layout.fillWidth: true
                visible: kcm.backups.hasComparison
                spacing: Kirigami.Units.smallSpacing

                Kirigami.Heading {
                    Layout.fillWidth: true
                    level: 3
                    text: qsTr("Changes since the previous backup")
                    wrapMode: Text.Wrap
                }

                Controls.Label {
                    Layout.fillWidth: true
                    visible: kcm.backups.changedPaths.length === 0
                    text: qsTr("No changes in the saved files.")
                    wrapMode: Text.Wrap
                }

                Repeater {
                    model: kcm.backups.changedPaths
                    delegate: Controls.Label {
                        required property string modelData

                        Layout.fillWidth: true
                        text: modelData
                        textFormat: Text.PlainText
                        wrapMode: Text.WrapAnywhere
                    }
                }
            }

            Controls.Button {
                id: contentsToggle

                visible: kcm.backups.hasComparison && page.hasContents
                flat: true
                checkable: true
                text: checked ? qsTr("Hide full contents") : qsTr("View full contents")
                icon.name: checked ? "go-up" : "go-down"
            }

            ColumnLayout {
                Layout.fillWidth: true
                visible: page.hasContents && (!kcm.backups.hasComparison || contentsToggle.checked)
                spacing: Kirigami.Units.smallSpacing

                Kirigami.Heading {
                    Layout.fillWidth: true
                    visible: kcm.backups.paths.length > 0
                    level: 3
                    text: qsTr("Included files and settings")
                    wrapMode: Text.Wrap
                }

                Repeater {
                    model: kcm.backups.paths
                    delegate: Controls.Label {
                        required property string modelData

                        Layout.fillWidth: true
                        text: modelData
                        textFormat: Text.PlainText
                        wrapMode: Text.WrapAnywhere
                    }
                }

                Kirigami.Heading {
                    Layout.fillWidth: true
                    Layout.topMargin: Kirigami.Units.smallSpacing
                    visible: kcm.backups.packages.length > 0
                    level: 3
                    text: qsTr("Nix apps")
                    wrapMode: Text.Wrap
                }

                Repeater {
                    model: kcm.backups.packages
                    delegate: Controls.Label {
                        required property var modelData

                        Layout.fillWidth: true
                        text: modelData.source.length > 0
                            ? qsTr("%1 · Available to install").arg(modelData.name)
                            : qsTr("%1 · Reinstall manually").arg(modelData.name)
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap

                        Controls.ToolTip.text: modelData.source
                        Controls.ToolTip.visible: sourceHover.hovered && modelData.source.length > 0
                        HoverHandler {
                            id: sourceHover
                        }
                    }
                }
            }
        }
    }

    PortableBackupDialog {
        id: portable
    }

    Controls.Dialog {
        id: confirmRestore

        anchors.centerIn: Controls.Overlay.overlay
        width: Math.min(parent.width - Kirigami.Units.gridUnit, Kirigami.Units.gridUnit * 26)
        modal: true
        title: page.system ? qsTr("Restore system configuration?") : qsTr("Restore personal settings?")
        standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel
        onOpened: {
            standardButton(Controls.Dialog.Ok).text = qsTr("Restore backup")
            installApps.checked = false
        }
        onAccepted: kcm.backups.restore(installApps.checked)

        contentItem: ColumnLayout {
            spacing: Kirigami.Units.largeSpacing

            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: page.system
                    ? qsTr("NexOS will use the saved configuration after you restart. Your personal files stay in place.")
                    : qsTr("NexOS will restore the saved settings and app shortcuts. This can replace newer settings or shortcuts.")
            }

            Controls.CheckBox {
                id: installApps

                visible: !page.system && kcm.backups.canInstallApps
                text: qsTr("Install missing Nix apps")
            }
        }
    }
}
