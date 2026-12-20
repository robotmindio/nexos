import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kcmutils as KCM
import org.kde.kirigami as Kirigami

KCM.SimpleKCM {
    id: page

    readonly property bool system: kcm.backups.selected.system === true
    readonly property bool working: kcm.busy || kcm.updates.busy || kcm.backups.busy
    title: system ? qsTr("System backup") : qsTr("Personal backup")

    ColumnLayout {
        spacing: Kirigami.Units.largeSpacing

        Kirigami.Heading {
            Layout.fillWidth: true
            visible: text.length > 0
            text: kcm.backups.selected.summary || ""
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            level: 2
        }

        Controls.Label {
            text: kcm.backups.selected.date || ""
            textFormat: Text.PlainText
        }

        Controls.Label {
            visible: kcm.backups.savedFlavor.length > 0
            text: qsTr("Saved from flavor %1").arg(kcm.backups.savedFlavor)
            textFormat: Text.PlainText
        }

        Flow {
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing

            Controls.Button {
                text: qsTr("Restore backup…")
                icon.name: "document-revert"
                enabled: !page.working && kcm.backups.canRestore
                    && (!page.system || kcm.backups.pendingPhase === "" || kcm.backups.pendingPhase === "blocked")
                onClicked: confirmRestore.open()
            }

            Controls.Button {
                visible: !page.system
                text: qsTr("Export backup…")
                icon.name: "document-export"
                enabled: !page.working && kcm.backups.selected.id !== undefined
                onClicked: portable.choose(false)
            }
        }

        BackupFeedback {
            Layout.fillWidth: true
        }

        Controls.Label {
            visible: !kcm.backups.busy && !kcm.backups.failed && !kcm.backups.canRestore
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: qsTr("This backup is unavailable for restore.")
        }

        Kirigami.Heading {
            visible: kcm.backups.hasComparison
            level: 2
            text: qsTr("Changes since the previous backup")
        }

        Controls.Label {
            visible: kcm.backups.hasComparison && kcm.backups.changedPaths.length === 0
            text: qsTr("No changes in the covered paths.")
        }

        Repeater {
            model: kcm.backups.changedPaths

            delegate: Controls.Label {
                required property string modelData

                Layout.fillWidth: true
                wrapMode: Text.WrapAnywhere
                textFormat: Text.PlainText
                text: modelData
            }
        }

        Kirigami.Heading {
            visible: kcm.backups.paths.length > 0
            level: 2
            text: qsTr("Paths in this backup")
        }

        Repeater {
            model: kcm.backups.paths

            delegate: Controls.Label {
                required property string modelData

                Layout.fillWidth: true
                wrapMode: Text.WrapAnywhere
                textFormat: Text.PlainText
                text: modelData
            }
        }

        Kirigami.Heading {
            visible: kcm.backups.packages.length > 0
            level: 2
            text: qsTr("Nix apps in this backup")
        }

        Repeater {
            model: kcm.backups.packages

            delegate: Controls.Label {
                required property var modelData

                Layout.fillWidth: true
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                text: modelData.source.length > 0
                    ? qsTr("%1 • Available from %2").arg(modelData.name).arg(modelData.source)
                    : qsTr("%1 • Recorded only").arg(modelData.name)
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
        title: qsTr("Restore this backup?")
        standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel
        onOpened: {
            standardButton(Controls.Dialog.Ok).text = qsTr("Restore backup")
            installApps.checked = false
        }
        onAccepted: kcm.backups.restore(installApps.checked)

        contentItem: ColumnLayout {
            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: page.system
                    ? qsTr("This prepares the selected system configuration for the next boot. Your personal files stay in place.")
                    : qsTr("This returns supported settings and app shortcuts to the backup date. Newer items in that scope may be removed. You may need to sign out and back in.")
            }

            Controls.CheckBox {
                id: installApps

                visible: !page.system && kcm.backups.canInstallApps
                text: qsTr("Install missing Nix apps from this backup")
            }
        }
    }
}
