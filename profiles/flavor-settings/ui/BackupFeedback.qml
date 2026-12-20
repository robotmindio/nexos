import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

ColumnLayout {
    visible: kcm.backups.busy || kcm.backups.message.length > 0
    spacing: Kirigami.Units.smallSpacing

    RowLayout {
        visible: kcm.backups.busy

        Controls.BusyIndicator {
            running: kcm.backups.busy
        }

        Controls.Label {
            text: qsTr("Working…")
        }
    }

    Controls.Label {
        Layout.fillWidth: true
        visible: text.length > 0
        text: kcm.backups.message
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: kcm.backups.failed ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor
    }
}
