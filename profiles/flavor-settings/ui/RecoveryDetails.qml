import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kcmutils as KCM
import org.kde.kirigami as Kirigami

KCM.SimpleKCM {
    id: page

    title: qsTr("External backup")
    readonly property var recovery: kcm.recovery
    readonly property var point: recovery.selected
    readonly property bool hasData: (point.dataPaths || []).length > 0

    ColumnLayout {
        ColumnLayout {
            Layout.fillWidth: true
            Layout.margins: Kirigami.Units.largeSpacing * 2
            spacing: Kirigami.Units.largeSpacing

            Kirigami.Heading {
                Layout.fillWidth: true
                level: 2
                text: page.point.device || qsTr("External backup")
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }

            Controls.Label {
                Layout.fillWidth: true
                visible: text.length > 0
                textFormat: Text.PlainText
                text: page.point.date || ""
                wrapMode: Text.Wrap
            }

            Controls.Label {
                Layout.fillWidth: true
                visible: text.length > 0
                textFormat: Text.PlainText
                text: page.point.revision ? qsTr("NexOS release %1").arg(page.point.revision.slice(0, 12)) : ""
                wrapMode: Text.Wrap
            }

            Flow {
                Layout.fillWidth: true
                spacing: Kirigami.Units.smallSpacing

                Controls.Button {
                    text: qsTr("Restore backup…")
                    icon.name: "document-revert"
                    highlighted: true
                    enabled: page.recovery.canRestore && !page.recovery.busy && !kcm.backups.busy
                    onClicked: {
                        confirmRestore.onlyFiles = false
                        confirmRestore.open()
                    }
                }

                Controls.Button {
                    visible: page.hasData
                    text: qsTr("Recover files…")
                    icon.name: "folder-download"
                    flat: true
                    enabled: page.recovery.canRestore && !page.recovery.busy && !kcm.backups.busy
                    onClicked: {
                        confirmRestore.onlyFiles = true
                        confirmRestore.open()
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
                textFormat: Text.PlainText
                text: qsTr("Recovered files · %1").arg(page.recovery.recoveredPath)
                wrapMode: Text.WrapAnywhere
            }

            Kirigami.InlineMessage {
                Layout.fillWidth: true
                visible: !page.recovery.busy && !page.recovery.failed && !page.recovery.canRestore
                type: Kirigami.MessageType.Information
                text: qsTr("This backup can be inspected here. Use the appropriate installer or recovery tool to restore it.")
            }

            Kirigami.Heading {
                visible: (page.point.paths || []).length > 0
                level: 3
                text: qsTr("Settings and app files")
            }

            Repeater {
                model: page.point.paths || []

                delegate: Controls.Label {
                    required property string modelData
                    Layout.fillWidth: true
                    text: modelData
                    textFormat: Text.PlainText
                    wrapMode: Text.WrapAnywhere
                }
            }

            Kirigami.Heading {
                visible: (page.point.packages || []).length > 0
                level: 3
                text: qsTr("Nix apps")
            }

            Repeater {
                model: page.point.packages || []

                delegate: Controls.Label {
                    required property var modelData
                    Layout.fillWidth: true
                    text: modelData.source
                        ? qsTr("%1 · Available to install").arg(modelData.name)
                        : qsTr("%1 · Reinstall manually").arg(modelData.name)
                    textFormat: Text.PlainText
                    wrapMode: Text.WrapAnywhere
                }
            }

            Kirigami.Heading {
                visible: page.hasData
                level: 3
                text: qsTr("Selected files")
            }

            Repeater {
                model: page.point.dataPaths || []

                delegate: Controls.Label {
                    required property string modelData
                    Layout.fillWidth: true
                    text: modelData
                    textFormat: Text.PlainText
                    wrapMode: Text.WrapAnywhere
                }
            }

            Controls.Label {
                Layout.fillWidth: true
                visible: page.hasData
                text: qsTr("Restored files go into a separate folder in your home.")
                wrapMode: Text.Wrap
            }
        }
    }

    Controls.Dialog {
        id: confirmRestore
        property bool onlyFiles: false

        anchors.centerIn: Controls.Overlay.overlay
        width: Math.min(parent.width - Kirigami.Units.gridUnit, Kirigami.Units.gridUnit * 26)
        modal: true
        title: onlyFiles ? qsTr("Recover files from this backup?") : qsTr("Restore this external backup?")
        standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel
        onOpened: standardButton(Controls.Dialog.Ok).text = onlyFiles ? qsTr("Recover files") : qsTr("Restore backup")
        onAccepted: page.recovery.restore(onlyFiles)

        contentItem: Controls.Label {
            wrapMode: Text.Wrap
            text: confirmRestore.onlyFiles
                ? qsTr("The selected files will be copied into a separate recovery folder. Your current settings and apps stay in place.")
                : qsTr("NexOS will apply supported settings and restore missing apps from this backup. This can replace newer settings and shortcuts. Selected files are recovered into a separate folder.")
        }
    }
}
