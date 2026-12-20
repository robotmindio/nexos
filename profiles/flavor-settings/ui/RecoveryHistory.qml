import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kcmutils as KCM
import org.kde.kirigami as Kirigami

KCM.SimpleKCM {
    id: page

    title: qsTr("External backups")
    property bool connecting: !kcm.recovery.configured
    readonly property var recovery: kcm.recovery

    Component.onCompleted: {
        if (recovery.configured) {
            recovery.openConfigured()
        }
    }
    Component.onDestruction: {
        if (recovery) {
            recovery.closeHistory()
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
                    visible: !page.connecting
                    text: page.recovery.historyLoaded ? qsTr("Open another repository…") : qsTr("Open a backup repository…")
                    icon.name: "document-open"
                    enabled: !page.recovery.busy
                    onClicked: page.connecting = true
                }

                Controls.Button {
                    visible: page.recovery.configured && (page.connecting || !page.recovery.usesConfiguredRepository || !page.recovery.historyLoaded)
                    text: page.recovery.usesConfiguredRepository && !page.connecting
                        ? qsTr("Retry configured repository") : qsTr("Use configured repository")
                    enabled: !page.recovery.busy
                    flat: true
                    onClicked: {
                        connection.clearSecrets()
                        page.connecting = false
                        page.recovery.openConfigured()
                    }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                visible: page.connecting
                spacing: Kirigami.Units.largeSpacing

                RecoveryConnection {
                    id: connection
                    Layout.fillWidth: true
                    enabled: !page.recovery.busy
                }

                Controls.Button {
                    text: qsTr("Open backups")
                    icon.name: "document-open"
                    highlighted: true
                    enabled: !page.recovery.busy && connection.complete
                    onClicked: {
                        page.recovery.openRepository(connection.readConnection())
                        if (page.recovery.busy) {
                            connection.clearSecrets()
                            page.connecting = false
                        }
                    }
                }
            }

            BackupFeedback {
                Layout.fillWidth: true
                controller: page.recovery
            }

            Kirigami.PlaceholderMessage {
                Layout.fillWidth: true
                visible: page.recovery.historyLoaded && page.recovery.entries.length === 0
                icon.name: "document-open"
                text: qsTr("No backups in this repository")
            }

            ColumnLayout {
                Layout.fillWidth: true
                visible: page.recovery.entries.length > 0
                spacing: Kirigami.Units.smallSpacing

                Repeater {
                    model: page.recovery.entries

                    delegate: Controls.ItemDelegate {
                        id: row
                        required property var modelData
                        Layout.fillWidth: true
                        enabled: !page.recovery.busy
                        Accessible.name: qsTr("%1, %2").arg(modelData.device || qsTr("External backup"))
                            .arg(modelData.date || qsTr("Date unknown"))
                        onClicked: {
                            page.recovery.preview(modelData.id)
                            kcm.push("RecoveryDetails.qml")
                        }

                        contentItem: RowLayout {
                            spacing: Kirigami.Units.largeSpacing

                            Kirigami.Icon {
                                Layout.preferredWidth: Kirigami.Units.iconSizes.small
                                Layout.preferredHeight: Layout.preferredWidth
                                source: "drive-harddisk"
                            }

                            ColumnLayout {
                                Layout.fillWidth: true

                                Controls.Label {
                                    Layout.fillWidth: true
                                    wrapMode: Text.WrapAnywhere
                                    textFormat: Text.PlainText
                                    text: row.modelData.device || qsTr("External backup")
                                    color: Kirigami.Theme.textColor
                                }

                                Controls.Label {
                                    Layout.fillWidth: true
                                    wrapMode: Text.Wrap
                                    textFormat: Text.PlainText
                                    text: row.modelData.date || qsTr("Date unknown")
                                    color: Kirigami.Theme.textColor
                                    opacity: 0.84
                                }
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
        }
    }
}
