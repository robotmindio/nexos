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
            enabled: !kcm.busy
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
    }
}
