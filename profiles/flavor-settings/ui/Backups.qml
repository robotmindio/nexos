import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kcmutils as KCM
import org.kde.kirigami as Kirigami

KCM.SimpleKCM {
    id: page

    title: qsTr("Backups")
    readonly property bool working: kcm.busy || kcm.updates.busy || kcm.backups.busy || kcm.recovery.busy
    readonly property bool hasHistory: kcm.backups.entries.length > 0

    function openBackup(id, system) {
        kcm.backups.preview(id, system)
        kcm.push("BackupDetails.qml")
    }

    Component.onCompleted: kcm.backups.refresh()

    Connections {
        target: kcm.backups

        function onImported(id) {
            if (page.visible) {
                page.openBackup(id, false)
            }
        }
    }

    ColumnLayout {
        ColumnLayout {
            Layout.fillWidth: true
            Layout.margins: Kirigami.Units.largeSpacing * 2
            spacing: Kirigami.Units.largeSpacing

            Flow {
                Layout.fillWidth: true
                spacing: Kirigami.Units.smallSpacing

                Controls.Button {
                    text: qsTr("Back up settings")
                    icon.name: "document-save"
                    highlighted: true
                    enabled: !page.working
                    onClicked: kcm.backups.save(false)
                }

                Controls.Button {
                    text: qsTr("Import backup…")
                    icon.name: "document-import"
                    flat: true
                    enabled: !page.working
                    onClicked: portable.choose(true)
                }

                Controls.ToolButton {
                    id: more

                    text: qsTr("More backup actions")
                    display: Controls.AbstractButton.IconOnly
                    icon.name: "overflow-menu"
                    enabled: !page.working
                    Controls.ToolTip.text: text
                    Controls.ToolTip.visible: hovered
                    onClicked: moreActions.open()

                    Controls.Menu {
                        id: moreActions
                        y: more.height

                        Controls.MenuItem {
                            text: qsTr("Back up system configuration")
                            icon.name: "computer"
                            enabled: kcm.backups.pendingPhase.length === 0
                            onTriggered: kcm.backups.save(true)
                        }

                        Controls.MenuItem {
                            text: qsTr("Refresh history")
                            icon.name: "view-refresh"
                            onTriggered: kcm.backups.refresh()
                        }
                    }
                }
            }

            Controls.Button {
                text: qsTr("Backup protection…")
                icon.name: "security-high"
                flat: true
                enabled: !page.working
                onClicked: kcm.push("BackupProtection.qml")
            }

            BackupFeedback {
                Layout.fillWidth: true
            }

            Kirigami.InlineMessage {
                Layout.fillWidth: true
                visible: text.length > 0
                type: kcm.backups.pendingPhase === "blocked" ? Kirigami.MessageType.Warning : Kirigami.MessageType.Information
                text: {
                    switch (kcm.backups.pendingPhase) {
                    case "blocked":
                        return qsTr("Recovery needs attention. Choose a system backup to restore.")
                    case "await-boot":
                        return qsTr("Restart to apply the selected system configuration.")
                    case "":
                        return ""
                    default:
                        return qsTr("A system change is in progress.")
                    }
                }
            }

            Kirigami.InlineMessage {
                Layout.fillWidth: true
                visible: kcm.backups.heldRelease.length > 0
                type: Kirigami.MessageType.Warning
                text: qsTr("Updates are paused for release %1.").arg(kcm.backups.heldRelease.slice(0, 12))
                actions: [
                    Kirigami.Action {
                        text: qsTr("Resume updates…")
                        enabled: !page.working && kcm.backups.pendingPhase.length === 0
                        onTriggered: confirmResume.open()
                    }
                ]
            }

            Kirigami.Heading {
                Layout.fillWidth: true
                Layout.topMargin: Kirigami.Units.smallSpacing
                visible: page.hasHistory
                level: 2
                text: qsTr("Backup history")
                wrapMode: Text.Wrap
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 0

                Repeater {
                    model: kcm.backups.entries

                    delegate: ColumnLayout {
                        id: row

                        required property int index
                        required property var modelData
                        readonly property bool startsDay: index === 0 || modelData.day !== kcm.backups.entries[index - 1]?.day
                        readonly property string title: modelData.system ? qsTr("System configuration") : qsTr("Personal settings and apps")

                        Layout.fillWidth: true
                        spacing: 0

                        Controls.Label {
                            Layout.fillWidth: true
                            Layout.topMargin: row.index === 0 ? 0 : Kirigami.Units.largeSpacing
                            Layout.bottomMargin: Kirigami.Units.smallSpacing
                            visible: row.startsDay
                            font.weight: Font.Medium
                            text: row.modelData.dayLabel
                            textFormat: Text.PlainText
                        }

                        Kirigami.Separator {
                            Layout.fillWidth: true
                        }

                        Controls.ItemDelegate {
                            Layout.fillWidth: true
                            Layout.minimumHeight: Kirigami.Units.gridUnit * 2.5
                            enabled: !page.working
                            padding: Kirigami.Units.smallSpacing * 2
                            Accessible.name: qsTr("%1, %2").arg(row.title).arg(row.modelData.date)
                            onClicked: page.openBackup(row.modelData.id, row.modelData.system)

                            contentItem: RowLayout {
                                spacing: Kirigami.Units.largeSpacing

                                Kirigami.Icon {
                                    Layout.preferredWidth: Kirigami.Units.iconSizes.smallMedium
                                    Layout.preferredHeight: Layout.preferredWidth
                                    source: row.modelData.system ? "computer" : "user-identity-symbolic"
                                }

                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: Kirigami.Units.smallSpacing / 2

                                    Controls.Label {
                                        Layout.fillWidth: true
                                        font.weight: Font.Medium
                                        text: row.title
                                        textFormat: Text.PlainText
                                        wrapMode: Text.Wrap
                                    }

                                    Controls.Label {
                                        Layout.fillWidth: true
                                        visible: row.modelData.system && !row.modelData.restorable
                                        font: Kirigami.Theme.smallFont
                                        opacity: 0.82
                                        text: qsTr("Configuration copy")
                                        wrapMode: Text.Wrap
                                    }
                                }

                                Controls.Label {
                                    text: row.modelData.clock
                                    textFormat: Text.PlainText
                                    font: Kirigami.Theme.smallFont
                                    opacity: 0.82
                                }

                                Kirigami.Icon {
                                    Layout.preferredWidth: Kirigami.Units.iconSizes.small
                                    Layout.preferredHeight: Layout.preferredWidth
                                    source: LayoutMirroring.enabled ? "go-previous" : "go-next"
                                }
                            }
                        }
                    }
                }

                Kirigami.Separator {
                    Layout.fillWidth: true
                    visible: page.hasHistory
                }
            }

            Kirigami.PlaceholderMessage {
                Layout.fillWidth: true
                Layout.maximumWidth: Kirigami.Units.gridUnit * 22
                Layout.alignment: Qt.AlignHCenter
                Layout.topMargin: Kirigami.Units.gridUnit * 2
                Layout.bottomMargin: Kirigami.Units.gridUnit * 2
                visible: !page.hasHistory && !kcm.backups.busy && !kcm.backups.failed
                icon.name: "document-save"
                icon.width: Kirigami.Units.iconSizes.large
                icon.height: icon.width
                text: qsTr("No backups yet")
                explanation: qsTr("Save your settings now, or import a backup from another NexOS computer.")
            }

            Controls.Label {
                Layout.fillWidth: true
                visible: page.hasHistory
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                font: Kirigami.Theme.smallFont
                opacity: 0.82
                text: qsTr("Backup storage used · System %1 · Personal %2")
                    .arg(kcm.backups.systemUsage).arg(kcm.backups.personalUsage)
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
        title: qsTr("Resume updates?")
        standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel
        onOpened: standardButton(Controls.Dialog.Ok).text = qsTr("Resume updates")
        onAccepted: kcm.backups.resume()

        contentItem: Controls.Label {
            wrapMode: Text.Wrap
            text: qsTr("NexOS can try the held release again.")
        }
    }
}
