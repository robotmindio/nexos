import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kcmutils as KCM
import org.kde.kirigami as Kirigami

KCM.SimpleKCM {
    id: page

    title: qsTr("Backups")
    readonly property bool working: kcm.busy || kcm.updates.busy || kcm.backups.busy

    Component.onCompleted: kcm.backups.refresh()

    ColumnLayout {
        spacing: Kirigami.Units.largeSpacing

        Flow {
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing

            Controls.Button {
                id: backupNow
                text: qsTr("Back up now")
                icon.name: "document-save"
                enabled: !page.working
                onClicked: backupTypes.open()

                Controls.Menu {
                    id: backupTypes
                    y: backupNow.height

                    Controls.MenuItem {
                        text: qsTr("System configuration")
                        enabled: kcm.backups.pendingPhase.length === 0
                        onTriggered: kcm.backups.save(true)
                    }

                    Controls.MenuItem {
                        text: qsTr("Personal settings")
                        onTriggered: kcm.backups.save(false)
                    }
                }
            }

            Controls.Button {
                text: qsTr("Import backup…")
                icon.name: "document-import"
                enabled: !page.working
                onClicked: portable.choose(true)
            }

            Controls.Button {
                text: qsTr("Refresh")
                icon.name: "view-refresh"
                enabled: !kcm.backups.busy
                onClicked: kcm.backups.refresh()
            }
        }

        Controls.Label {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
            text: qsTr("Space used • System backups: %1 • Personal backups: %2")
                .arg(kcm.backups.systemUsage).arg(kcm.backups.personalUsage)
        }

        BackupFeedback {
            Layout.fillWidth: true
        }

        Controls.Label {
            Layout.fillWidth: true
            visible: text.length > 0
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
            text: {
                switch (kcm.backups.pendingPhase) {
                case "blocked":
                    return qsTr("System recovery needs your attention. Preview and restore a verified system backup.")
                case "await-boot":
                    return qsTr("Restart to finish applying the selected system configuration.")
                case "":
                    return ""
                default:
                    return qsTr("A system update or restore is in progress.")
                }
            }
        }

        Controls.Label {
            Layout.fillWidth: true
            visible: kcm.backups.heldRelease.length > 0
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
            text: qsTr("Stable release %1 is on hold.").arg(kcm.backups.heldRelease.slice(0, 12))
        }

        Controls.Button {
            visible: kcm.backups.heldRelease.length > 0
            enabled: !page.working && kcm.backups.pendingPhase.length === 0
            text: qsTr("Resume stable updates…")
            icon.name: "view-refresh"
            onClicked: confirmResume.open()
        }

        Kirigami.Heading {
            level: 2
            text: qsTr("Backup history")
        }

        Controls.Label {
            Layout.fillWidth: true
            visible: !kcm.backups.busy && !kcm.backups.failed && kcm.backups.entries.length === 0
            text: qsTr("No backups to show.")
        }

        Repeater {
            model: kcm.backups.entries

            delegate: Controls.ItemDelegate {
                id: backupRow

                required property var modelData
                readonly property string scope: modelData.system ? qsTr("System") : qsTr("Personal")
                readonly property string summary: modelData.summary || scope

                Layout.fillWidth: true
                enabled: !kcm.backups.busy
                Accessible.name: qsTr("%1, %2, %3").arg(summary).arg(scope).arg(modelData.date)
                onClicked: {
                    kcm.backups.preview(modelData.id, modelData.system)
                    kcm.push("BackupDetails.qml")
                }

                contentItem: RowLayout {
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: Kirigami.Units.smallSpacing

                        Controls.Label {
                            Layout.fillWidth: true
                            text: backupRow.summary
                            color: Kirigami.Theme.textColor
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                        }

                        Controls.Label {
                            Layout.fillWidth: true
                            text: qsTr("%1 • %2").arg(backupRow.scope).arg(backupRow.modelData.date)
                            color: Kirigami.Theme.textColor
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                        }
                    }

                    Kirigami.Icon {
                        Layout.preferredWidth: Kirigami.Units.iconSizes.small
                        Layout.preferredHeight: Layout.preferredWidth
                        source: "go-next"
                    }
                }
            }
        }
    }

    PortableBackupDialog {
        id: portable
    }

    Controls.Dialog {
        id: confirmResume
        anchors.centerIn: Controls.Overlay.overlay
        width: Math.min(parent.width - Kirigami.Units.gridUnit, Kirigami.Units.gridUnit * 26)
        modal: true
        title: qsTr("Resume stable updates?")
        standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel
        onOpened: standardButton(Controls.Dialog.Ok).text = qsTr("Resume updates")
        onAccepted: kcm.backups.resume()

        contentItem: Controls.Label {
            wrapMode: Text.Wrap
            text: qsTr("NexOS will be allowed to try the stable release again.")
        }
    }
}
