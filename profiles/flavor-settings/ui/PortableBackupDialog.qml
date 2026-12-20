import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Controls.Dialog {
    id: dialog

    property bool importing: false

    function choose(forImport) {
        importing = forImport
        folderChooser.open()
    }

    anchors.centerIn: Controls.Overlay.overlay
    width: Math.min(parent.width - Kirigami.Units.gridUnit, Kirigami.Units.gridUnit * 26)
    modal: true
    title: importing ? qsTr("Import personal backup") : qsTr("Export personal backup")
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
            kcm.backups.importBackup(folderChooser.selectedFolder, secret)
        } else {
            kcm.backups.exportBackup(folderChooser.selectedFolder, secret)
        }
    }
    onClosed: password.clear()

    contentItem: ColumnLayout {
        Controls.Label {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: dialog.importing
                ? qsTr("NexOS adds the latest backup in this folder to your history so you can preview it before restoring.")
                : qsTr("Keep this password. You need it to import the encrypted backup from this folder.")
        }

        Controls.TextField {
            id: password

            Layout.fillWidth: true
            echoMode: Controls.TextField.Password
            inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText
            placeholderText: qsTr("Repository password")
            Accessible.name: placeholderText
            onTextEdited: dialog.standardButton(Controls.Dialog.Ok).enabled = text.length > 0
            onAccepted: {
                if (text.length > 0) {
                    dialog.accept()
                }
            }
        }
    }

    FolderDialog {
        id: folderChooser
        title: dialog.importing ? qsTr("Choose a backup repository") : qsTr("Choose a folder for the backup")
        acceptLabel: qsTr("Use this folder")
        onAccepted: dialog.open()
    }
}
