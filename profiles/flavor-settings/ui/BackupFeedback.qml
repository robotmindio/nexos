import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

ColumnLayout {
    visible: kcm.backups.busy || kcm.backups.message.length > 0
    spacing: Kirigami.Units.smallSpacing

    Controls.Label {
        Layout.fillWidth: true
        visible: kcm.backups.busy
        text: kcm.backups.activity
        wrapMode: Text.Wrap
    }

    Kirigami.InlineMessage {
        Layout.fillWidth: true
        visible: !kcm.backups.busy && text.length > 0
        text: kcm.backups.message
        type: kcm.backups.failed ? Kirigami.MessageType.Error : Kirigami.MessageType.Positive
    }
}
