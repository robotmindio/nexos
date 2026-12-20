import QtCore
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

ColumnLayout {
    id: form

    property string initialDestination: ""
    readonly property bool objectStorage: sourceKind.currentIndex === 1
    readonly property string repositoryPassword: password.text
    readonly property bool complete: repository.text.trim().length > 0 && repositoryPassword.length > 0

    spacing: Kirigami.Units.smallSpacing

    function readConnection() {
        return {
            repository: repository.text,
            password: password.text,
            accessKey: objectStorage ? accessKey.text : "",
            secretKey: objectStorage ? secretKey.text : "",
            sessionToken: objectStorage ? sessionToken.text : ""
        }
    }

    function clearSecrets() {
        password.clear()
        accessKey.clear()
        secretKey.clear()
        sessionToken.clear()
    }

    Component.onCompleted: {
        sourceKind.currentIndex = initialDestination.startsWith("s3:") ? 1 : 0
        repository.text = initialDestination
    }

    Controls.Label {
        id: sourceLabel
        text: qsTr("Backup location")
        font.weight: Font.Medium
    }

    Controls.ComboBox {
        id: sourceKind
        Layout.fillWidth: true
        Accessible.name: sourceLabel.text
        model: [qsTr("Folder or mounted drive"), qsTr("S3 object storage")]
        onActivated: {
            repository.clear()
            form.clearSecrets()
        }
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: Kirigami.Units.smallSpacing

        Controls.TextField {
            id: repository
            Layout.fillWidth: true
            Accessible.name: form.objectStorage ? qsTr("S3 repository") : qsTr("Backup folder")
            placeholderText: form.objectStorage ? qsTr("s3:https://storage.example.com/bucket") : qsTr("Choose or enter a folder")
            inputMethodHints: Qt.ImhUrlCharactersOnly | Qt.ImhNoPredictiveText
        }

        Controls.Button {
            visible: !form.objectStorage
            text: qsTr("Browse…")
            onClicked: directoryChooser.open()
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
        Accessible.name: passwordLabel.text
        echoMode: Controls.TextField.Password
        inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText
    }

    Controls.CheckBox {
        id: explicitKeys
        visible: form.objectStorage
        text: qsTr("Enter S3 access keys")
        onToggled: {
            if (!checked) {
                accessKey.clear()
                secretKey.clear()
                sessionToken.clear()
            }
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        visible: form.objectStorage && explicitKeys.checked

        Controls.TextField {
            id: accessKey
            Layout.fillWidth: true
            placeholderText: qsTr("Access key")
            Accessible.name: placeholderText
            echoMode: Controls.TextField.Password
            inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText
        }

        Controls.TextField {
            id: secretKey
            Layout.fillWidth: true
            placeholderText: qsTr("Secret key")
            Accessible.name: placeholderText
            echoMode: Controls.TextField.Password
            inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText
        }

        Controls.TextField {
            id: sessionToken
            Layout.fillWidth: true
            placeholderText: qsTr("Session token (optional)")
            Accessible.name: placeholderText
            echoMode: Controls.TextField.Password
            inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText
        }
    }

    FolderDialog {
        id: directoryChooser
        title: qsTr("Choose a backup folder")
        currentFolder: StandardPaths.writableLocation(StandardPaths.HomeLocation)
        onAccepted: repository.text = decodeURIComponent(selectedFolder.toString().replace(/^file:\/\//, ""))
    }
}
