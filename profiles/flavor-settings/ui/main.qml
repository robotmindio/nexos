import QtQuick
import QtQuick.Controls as Controls
import org.kde.kcmutils as KCM
import org.kde.kirigami as Kirigami

KCM.SimpleKCM {
    Kirigami.FormLayout {
        Controls.ComboBox {
            id: flavor
            Kirigami.FormData.label: qsTr("Flavor")
            Accessible.name: qsTr("Flavor")
            enabled: !kcm.busy && !kcm.updates.busy && !kcm.backups.busy
            textRole: "label"
            valueRole: "id"
            implicitContentWidthPolicy: Controls.ComboBox.WidestText
            currentIndex: indexOfValue(kcm.selection)
            model: [
                { id: "server", label: qsTr("NexOS Server") },
                { id: "desktop", label: qsTr("NexOS Desktop") },
                { id: "server-nes", label: qsTr("NexOS Server Nes Flavor") },
                { id: "desktop-nes", label: qsTr("NexOS Desktop Nes Flavor") }
            ]
            onActivated: kcm.selection = currentValue
        }

        Controls.Label {
            visible: text.length > 0
            width: Math.min(implicitWidth, Kirigami.Units.gridUnit * 26)
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
            text: kcm.status
        }

        Kirigami.Separator {
            Kirigami.FormData.isSection: true
            Kirigami.FormData.label: qsTr("Updates")
        }

        Controls.Label {
            Kirigami.FormData.label: qsTr("Installed release")
            textFormat: Text.PlainText
            text: kcm.updates.release
        }

        Controls.Label {
            Kirigami.FormData.label: qsTr("Last check")
            text: kcm.updates.lastCheck
        }

        Controls.Label {
            Kirigami.FormData.label: qsTr("Last result")
            width: Math.min(implicitWidth, Kirigami.Units.gridUnit * 26)
            wrapMode: Text.Wrap
            text: kcm.updates.result
        }

        Controls.Button {
            text: qsTr("Check now")
            enabled: !kcm.busy && !kcm.updates.busy && !kcm.backups.busy && kcm.updates.enrolled
            onClicked: kcm.updates.checkNow()
        }

        Controls.Label {
            visible: text.length > 0
            width: Math.min(implicitWidth, Kirigami.Units.gridUnit * 26)
            wrapMode: Text.Wrap
            text: kcm.updates.busy ? qsTr("Checking for or applying updates…") : kcm.updates.requestError
        }

        Controls.Label {
            visible: kcm.updates.restartRequired
            width: Math.min(implicitWidth, Kirigami.Units.gridUnit * 26)
            wrapMode: Text.Wrap
            text: qsTr("Restart to use the updated kernel.")
        }

        Kirigami.Separator {
            Kirigami.FormData.isSection: true
            Kirigami.FormData.label: qsTr("Backups")
        }

        Controls.Button {
            text: qsTr("Manage backups…")
            icon.name: "document-save"
            onClicked: kcm.push("Backups.qml")
        }
    }
}
