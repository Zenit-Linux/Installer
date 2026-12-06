import QtQuick 2.0
import calamares.slideshow 1.0

Slide {
    property string title: ""
    property string body: ""
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0.0; color: "#0A0F1C" }
            GradientStop { position: 1.0; color: "#0F1D3A" }
        }
        Image {
            id: logo
            source: "zenit-logo.png"
            width: 200; height: 200
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.top: parent.top; anchors.topMargin: 30
            fillMode: Image.PreserveAspectFit
        }
        Text {
            id: t
            anchors.top: logo.bottom; anchors.topMargin: 16
            anchors.horizontalCenter: parent.horizontalCenter
            text: title; color: "#BCD6F2"; font.pixelSize: 28; font.bold: true
        }
        // "pikselowy" separator w kolorach logo
        Row {
            id: sep
            anchors.top: t.bottom; anchors.topMargin: 12
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: 4
            Rectangle { width: 24; height: 4; color: "#153E7F" }
            Rectangle { width: 24; height: 4; color: "#4370B3" }
            Rectangle { width: 24; height: 4; color: "#74A4E3" }
            Rectangle { width: 24; height: 4; color: "#4370B3" }
            Rectangle { width: 24; height: 4; color: "#153E7F" }
        }
        Text {
            anchors.top: sep.bottom; anchors.topMargin: 16
            anchors.horizontalCenter: parent.horizontalCenter
            width: parent.width * 0.7
            horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
            text: body; color: "#C9D8EE"; font.pixelSize: 17
        }
    }
}
