import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

ColumnLayout {
    id: feedback

    property var controller: kcm.backups
    visible: feedback.controller.busy || feedback.controller.message.length > 0
    spacing: Kirigami.Units.smallSpacing

    Controls.Label {
        Layout.fillWidth: true
        visible: feedback.controller.busy
        text: feedback.controller.activity
        wrapMode: Text.Wrap
    }

    Kirigami.InlineMessage {
        Layout.fillWidth: true
        visible: !feedback.controller.busy && feedback.controller.message.length > 0
        text: "<qt>" + feedback.controller.message.replace(/&/g, "&amp;")
            .replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/\n/g, "<br>") + "</qt>"
        type: feedback.controller.failed ? Kirigami.MessageType.Error : Kirigami.MessageType.Positive
    }
}
