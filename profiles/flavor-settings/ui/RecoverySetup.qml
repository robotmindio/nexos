import QtCore
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import org.kde.kcmutils as KCM
import org.kde.kirigami as Kirigami

KCM.SimpleKCM {
    id: page

    title: kcm.recovery.configured ? qsTr("Change backup protection") : qsTr("Set up backup protection")

    Connections {
        target: kcm.recovery
        function onConfigurationSaved() {
            if (page.visible) {
                kcm.pop()
            }
        }
    }

    ColumnLayout {
        ColumnLayout {
            Layout.fillWidth: true
            Layout.margins: Kirigami.Units.largeSpacing * 2
            spacing: Kirigami.Units.largeSpacing

            RecoveryConnection {
                id: connection
                Layout.fillWidth: true
                enabled: !kcm.recovery.busy
                initialDestination: kcm.recovery.destination
            }

            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: qsTr("Keep this password to open your encrypted backups on another computer.")
            }

            Kirigami.Separator { Layout.fillWidth: true }

            Kirigami.Heading {
                level: 3
                text: qsTr("Files and folders")
            }

            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: qsTr("Optional. Enter one path per line, relative to your home folder.")
            }

            Controls.TextArea {
                id: paths
                Layout.fillWidth: true
                Layout.preferredHeight: Kirigami.Units.gridUnit * 4
                enabled: !kcm.recovery.busy
                text: kcm.recovery.protectedPaths.join("\n")
                placeholderText: qsTr("Documents\nPictures/Family")
                Accessible.name: qsTr("Selected home paths")
                wrapMode: TextEdit.WrapAnywhere
            }

            Controls.Button {
                text: qsTr("Add folder…")
                icon.name: "folder-open"
                enabled: !kcm.recovery.busy
                onClicked: dataChooser.open()
            }

            Controls.Label {
                id: folderError
                Layout.fillWidth: true
                visible: text.length > 0
                color: Kirigami.Theme.negativeTextColor
                wrapMode: Text.Wrap
            }

            FolderDialog {
                id: dataChooser
                title: qsTr("Choose a folder in your home")
                currentFolder: StandardPaths.writableLocation(StandardPaths.HomeLocation)
                onAccepted: {
                    const selectedPath = kcm.recovery.homeRelativePath(selectedFolder)
                    folderError.text = selectedPath ? "" : qsTr("Choose a folder inside your home folder.")
                    if (selectedPath && !paths.text.split("\n").includes(selectedPath)) {
                        paths.text = paths.text.length > 0 ? paths.text.trim() + "\n" + selectedPath : selectedPath
                    }
                }
            }

            Kirigami.Separator { Layout.fillWidth: true }

            Controls.CheckBox {
                id: mirror
                text: qsTr("Set up a GitHub mirror")
                checked: kcm.recovery.mirrorConfigured
                enabled: !kcm.recovery.busy
                onToggled: {
                    if (!checked) {
                        token.clear()
                    }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                visible: mirror.checked
                enabled: !kcm.recovery.busy

                Controls.Label {
                    Layout.fillWidth: true
                    text: qsTr("Mirror recovery metadata. Files stay in the encrypted repository.")
                    wrapMode: Text.Wrap
                }

                Controls.TextField {
                    id: github
                    Layout.fillWidth: true
                    placeholderText: qsTr("owner/repository")
                    Accessible.name: qsTr("GitHub repository")
                }

                Controls.TextField {
                    id: token
                    Layout.fillWidth: true
                    placeholderText: qsTr("GitHub access token")
                    Accessible.name: placeholderText
                    echoMode: Controls.TextField.Password
                    inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText
                }
            }

            BackupFeedback {
                Layout.fillWidth: true
                controller: kcm.recovery
            }

            Controls.Button {
                text: kcm.recovery.configured ? qsTr("Save protection setup") : qsTr("Turn on protection")
                highlighted: true
                enabled: !kcm.recovery.busy && connection.complete
                    && (!mirror.checked || (github.text.trim().length > 0 && token.text.length > 0))
                onClicked: {
                    const settings = connection.readConnection()
                    settings.paths = paths.text
                    if (mirror.checked) {
                        settings.githubRepository = github.text
                        settings.githubToken = token.text
                    }
                    kcm.recovery.configure(settings)
                    if (kcm.recovery.busy) {
                        connection.clearSecrets()
                        token.clear()
                    }
                }
            }
        }
    }
}
