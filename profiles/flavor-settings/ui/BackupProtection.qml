import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kcmutils as KCM
import org.kde.kirigami as Kirigami

KCM.SimpleKCM {
    id: page

    title: qsTr("Backup protection")
    readonly property var recovery: kcm.recovery

    Component.onCompleted: recovery.refresh()

    ColumnLayout {
        ColumnLayout {
            Layout.fillWidth: true
            Layout.margins: Kirigami.Units.largeSpacing * 2
            spacing: Kirigami.Units.largeSpacing

            Kirigami.Heading {
                Layout.fillWidth: true
                level: 2
                wrapMode: Text.Wrap
                text: !page.recovery.statusReady ? qsTr("External backups")
                    : page.recovery.configured ? qsTr("Protection is on") : qsTr("Protection is off")
            }

            Controls.Label {
                Layout.fillWidth: true
                visible: page.recovery.statusReady && !page.recovery.configured
                wrapMode: Text.Wrap
                text: qsTr("Save encrypted backups of supported settings, apps and selected files to a location you choose.")
            }

            Controls.Label {
                Layout.fillWidth: true
                visible: page.recovery.configured && text.length > 0
                text: page.recovery.destination
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }

            Controls.Label {
                Layout.fillWidth: true
                visible: page.recovery.configured
                text: qsTr("Backups are scheduled daily for this account.")
                wrapMode: Text.Wrap
            }

            Kirigami.InlineMessage {
                Layout.fillWidth: true
                visible: page.recovery.configured && page.recovery.lastBackupFailed
                type: Kirigami.MessageType.Warning
                text: qsTr("The last backup attempt failed. Check that the destination is reachable, then try again.")
            }

            Controls.Label {
                Layout.fillWidth: true
                visible: page.recovery.configured
                text: page.recovery.lastSuccess.length > 0
                    ? qsTr("Last successful backup · %1").arg(page.recovery.lastSuccess)
                    : qsTr("The first successful backup is pending.")
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
            }

            Flow {
                Layout.fillWidth: true
                spacing: Kirigami.Units.smallSpacing

                Controls.Button {
                    text: page.recovery.configured ? qsTr("Back up now") : qsTr("Set up protection…")
                    icon.name: "document-save"
                    highlighted: true
                    enabled: page.recovery.statusReady && !page.recovery.busy && !kcm.backups.busy
                    onClicked: {
                        if (page.recovery.configured) {
                            page.recovery.backup()
                        } else {
                            kcm.push("RecoverySetup.qml")
                        }
                    }
                }

                Controls.Button {
                    text: qsTr("Browse backups…")
                    icon.name: "document-open"
                    flat: true
                    enabled: !page.recovery.busy
                    onClicked: kcm.push("RecoveryHistory.qml")
                }

                Controls.ToolButton {
                    id: more
                    text: qsTr("More protection actions")
                    display: Controls.AbstractButton.IconOnly
                    icon.name: "overflow-menu"
                    enabled: !page.recovery.busy
                    Controls.ToolTip.text: text
                    Controls.ToolTip.visible: hovered
                    onClicked: options.open()

                    Controls.Menu {
                        id: options
                        y: more.height

                        Controls.MenuItem {
                            visible: page.recovery.configured
                            text: qsTr("Change protection setup…")
                            onTriggered: kcm.push("RecoverySetup.qml")
                        }

                        Controls.MenuItem {
                            text: qsTr("Refresh status")
                            onTriggered: page.recovery.refresh()
                        }

                        Controls.MenuItem {
                            visible: page.recovery.configured
                            text: qsTr("Turn off protection…")
                            onTriggered: confirmDisable.open()
                        }
                    }
                }
            }

            BackupFeedback {
                Layout.fillWidth: true
                controller: page.recovery
            }

            Controls.Label {
                Layout.fillWidth: true
                visible: page.recovery.recoveredPath.length > 0
                text: qsTr("Recovered files · %1").arg(page.recovery.recoveredPath)
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }

            Kirigami.Separator {
                Layout.fillWidth: true
            }

            Kirigami.Heading {
                Layout.fillWidth: true
                level: 3
                text: page.recovery.configured ? qsTr("Backup coverage") : qsTr("What a backup includes")
            }

            Controls.Label {
                Layout.fillWidth: true
                text: qsTr("Supported desktop settings, registered AppImages and your Nix app list.")
                wrapMode: Text.Wrap
            }

            Controls.Label {
                Layout.fillWidth: true
                text: page.recovery.protectedPaths.length > 0
                    ? qsTr("Files selected for backup · %1").arg(page.recovery.protectedPaths.join(", "))
                    : qsTr("Add files and folders when you set up protection.")
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }

            Controls.Label {
                Layout.fillWidth: true
                text: qsTr("Service data needs its own backup.")
                wrapMode: Text.Wrap
            }

            ColumnLayout {
                visible: page.recovery.mirrorConfigured
                Layout.fillWidth: true

                Kirigami.Heading {
                    level: 3
                    text: qsTr("GitHub mirror")
                }

                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: page.recovery.mirrorFailed
                        ? qsTr("The latest GitHub mirror attempt failed. External backups are tracked separately.")
                        : page.recovery.mirrorLastSuccess.length > 0
                            ? qsTr("Last synced · %1").arg(page.recovery.mirrorLastSuccess)
                            : qsTr("Waiting for the first sync.")
                }
            }
        }
    }

    Controls.Dialog {
        id: confirmDisable
        anchors.centerIn: Controls.Overlay.overlay
        width: Math.min(parent.width - Kirigami.Units.gridUnit, Kirigami.Units.gridUnit * 26)
        modal: true
        title: qsTr("Turn off backup protection?")
        standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel
        onOpened: standardButton(Controls.Dialog.Ok).text = qsTr("Turn off protection")
        onAccepted: page.recovery.disable()

        contentItem: Controls.Label {
            wrapMode: Text.Wrap
            text: qsTr("Automatic external backups will stop. Existing backups stay at their destination.")
        }
    }
}
