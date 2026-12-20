import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Controls.Dialog {
    id: dialog

    property bool importing: false
    property url backupFolder
    readonly property string folderPath: decodeURIComponent(backupFolder.toString().replace(/^file:\/\//, ""))

    function choose(forImport) {
        importing = forImport
        folderChooser.open()
    }

    anchors.centerIn: Controls.Overlay.overlay
    width: Math.min(parent.width - Kirigami.Units.gridUnit, Kirigami.Units.gridUnit * 26)
    modal: true
    title: importing ? qsTr("Import backup") : qsTr("Export backup")
    standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel
    onOpened: {
        const button = standardButton(Controls.Dialog.Ok)
        button.text = importing ? qsTr("Import backup") : qsTr("Export backup")
        button.enabled = false
        password.forceActiveFocus()
    }
    onAccepted: {
        const secret = password.text
        password.clear()
        if (importing) {
            kcm.backups.importBackup(backupFolder, secret)
        } else {
            kcm.backups.exportBackup(backupFolder, secret)
        }
    }
    onClosed: password.clear()

    contentItem: ColumnLayout {
        spacing: Kirigami.Units.smallSpacing

        Controls.Label {
            Layout.fillWidth: true
            text: dialog.folderPath
            textFormat: Text.PlainText
            elide: Text.ElideMiddle
            font: Kirigami.Theme.smallFont
            Controls.ToolTip.text: text
            Controls.ToolTip.visible: truncated && folderHover.hovered
            HoverHandler {
                id: folderHover
            }
        }

        Controls.Label {
            id: passwordLabel

            Layout.topMargin: Kirigami.Units.smallSpacing
            text: qsTr("Backup password")
            font.weight: Font.Medium
        }

        Controls.TextField {
            id: password

            Layout.fillWidth: true
            echoMode: Controls.TextField.Password
            inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText
            Accessible.name: passwordLabel.text
            onTextChanged: {
                const button = dialog.standardButton(Controls.Dialog.Ok)
                if (button) {
                    button.enabled = text.length > 0
                }
            }
            onAccepted: {
                if (text.length > 0) {
                    dialog.accept()
                }
            }
        }

        Controls.Label {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: dialog.importing
                ? qsTr("You can review the backup before applying it.")
                : qsTr("Keep this password so you can open the encrypted backup later.")
        }
    }

    FolderDialog {
        id: folderChooser

        title: dialog.importing ? qsTr("Open a backup folder") : qsTr("Choose where to save the backup")
        acceptLabel: qsTr("Use this folder")
        onAccepted: {
            dialog.backupFolder = selectedFolder
            dialog.open()
        }
    }
}
