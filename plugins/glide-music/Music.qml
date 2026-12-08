import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import qs

// Самостоятельный интерфейс Glide Music. Не использует Quickshell MPRIS players.
ColumnLayout {
    id: root
    property var api
    property var state: ({})
    property string folder: api && api.settings ? (api.settings.library || "") : ""
    property string errorText: ""
    property bool busy: false
    property int selectedRecommendationIndex: -1
    spacing: 12

    readonly property color accent: api && api.accent ? api.accent : Theme.accent
    readonly property var library: state.library || []
    readonly property var track: state.track || ({})
    readonly property bool playing: !!state.playing
    readonly property int duration: Number(state.duration || 0)
    readonly property int position: Number(state.position || 0)

    function request(method, path, body, callback) {
        if (!api || !api.http) {
            errorText = "Нет доступа к локальному API (разрешение network)"
            return
        }
        var opts = { method: method, timeout: 2500 }
        if (body !== undefined) {
            opts.headers = { "Content-Type": "application/json" }
            opts.body = JSON.stringify(body)
        }
        api.http("http://127.0.0.1:17861" + path, opts, function(status, text) {
            if (status !== 200) {
                errorText = status === 0 ? "Не удалось связаться с движком Glide Music" : "Ошибка плеера: HTTP " + status
                return
            }
            errorText = ""
            if (callback) {
                try { callback(JSON.parse(text)) }
                catch (e) { errorText = "Некорректный ответ музыкального движка" }
            }
        })
    }
    function refresh() {
        request("GET", "/state", undefined, function(data) {
            state = data
            busy = false
        })
    }
    function command(action, extra) {
        var payload = extra || ({})
        payload.action = action
        request("POST", "/command", payload, function() { refresh() })
    }
    function fmt(ms) {
        var s = Math.floor(Math.max(0, Number(ms || 0)) / 1000)
        return Math.floor(s / 60) + ":" + ("0" + (s % 60)).slice(-2)
    }
    function scan() {
        if (!folder.trim()) {
            errorText = "Укажи папку с музыкой"
            return
        }
        api.setSetting("library", folder.trim())
        busy = true
        command("scan", { path: folder.trim() })
    }

    Component.onCompleted: { refresh(); command("discord", { value: !!(api && api.settings && api.settings.discord) }) }
    Timer {
        interval: 700
        repeat: true
        running: !!root.api && !!root.api.shown
        onTriggered: root.refresh()
    }

    Rectangle {
        Layout.fillWidth: true
        radius: Theme.r(12)
        color: Theme.surface
        implicitHeight: header.implicitHeight + 24
        ColumnLayout {
            id: header
            anchors.fill: parent
            anchors.margins: 12
            spacing: 8
            RowLayout {
                Layout.fillWidth: true
                Text { text: "GLIDE MUSIC"; color: Theme.text; font.pixelSize: Theme.fs(16); font.bold: true }
                Item { Layout.fillWidth: true }
                Text { text: root.library.length + " треков"; color: Theme.textMuted; font.pixelSize: Theme.fs(11) }
            }
            RowLayout {
                Layout.fillWidth: true
                TextInput {
                    id: folderInput
                    Layout.fillWidth: true
                    text: root.folder
                    onTextChanged: root.folder = text
                    color: Theme.text
                    font.pixelSize: Theme.fs(12)
                    selectByMouse: true
                    clip: true
                    Text {
                        anchors.fill: parent
                        text: "Путь к папке с музыкой"
                        color: Theme.textMuted
                        font: parent.font
                        visible: !parent.text && !parent.activeFocus
                    }
                }
                Rectangle {
                    implicitWidth: 76; implicitHeight: 32; radius: Theme.r(8)
                    color: scanMouse.pressed ? Theme.accentPressed : Theme.accent
                    Text { anchors.centerIn: parent; text: root.busy ? "..." : "Сканировать"; color: Theme.accentText; font.pixelSize: Theme.fs(11) }
                    MouseArea { id: scanMouse; anchors.fill: parent; enabled: !root.busy; onClicked: root.scan() }
                }
            }
            Text {
                Layout.fillWidth: true
                text: root.errorText || "Локальная библиотека Glide Music · отдельный движок воспроизведения"
                color: root.errorText ? Theme.error : Theme.textMuted
                font.pixelSize: Theme.fs(10)
                wrapMode: Text.Wrap
            }
        }
    }

    Rectangle {
        Layout.fillWidth: true
        radius: Theme.r(12)
        color: Theme.surface
        implicitHeight: 116
        RowLayout {
            anchors.fill: parent
            anchors.margins: 12
            spacing: 12
            Rectangle {
                Layout.preferredWidth: 88; Layout.preferredHeight: 88
                radius: Theme.r(8); color: Theme.surfaceHigh; clip: true
                Image {
                    anchors.fill: parent
                    // Query changes with the selected track, forcing Qt to reload the local cover.
                    source: root.state.artwork_url ? root.state.artwork_url :
                        (root.state.current ? "http://127.0.0.1:17861/cover?track=" + encodeURIComponent(root.state.current) : "")
                    fillMode: Image.PreserveAspectCrop
                    asynchronous: true
                    cache: false
                }
                Text {
                    anchors.centerIn: parent
                    visible: !root.state.artwork_url && !root.track.title
                    text: "♫"; color: Theme.textMuted; font.pixelSize: 32
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 4
                Text {
                    Layout.fillWidth: true
                    text: root.track.title || "Ничего не воспроизводится"
                    color: Theme.text; font.pixelSize: Theme.fs(14); font.bold: true
                    elide: Text.ElideRight
                }
                Text {
                    Layout.fillWidth: true
                    text: root.track.artist || "Выбери трек из библиотеки"
                    color: Theme.textSecondary; font.pixelSize: Theme.fs(12)
                    elide: Text.ElideRight
                }
                Item { Layout.fillHeight: true }
                RowLayout {
                    Layout.fillWidth: true
                    Text { text: root.fmt(root.position); color: Theme.textMuted; font.pixelSize: Theme.fs(10) }
                    Item { Layout.fillWidth: true }
                    Text { text: root.fmt(root.duration); color: Theme.textMuted; font.pixelSize: Theme.fs(10) }
                }
                Rectangle {
                    Layout.fillWidth: true; height: 5; radius: 3; color: Theme.surfaceHigh
                    Rectangle {
                        width: root.duration > 0 ? parent.width * Math.min(1, root.position / root.duration) : 0
                        height: parent.height; radius: 3; color: root.accent
                    }
                    MouseArea {
                        anchors.fill: parent
                        onClicked: if (root.duration > 0) root.command("seek", { position: Math.round(mouse.x / width * root.duration) })
                    }
                }
            }
        }
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Repeater {
            model: [
                { label: "⏮", action: "previous" },
                { label: root.playing ? "Ⅱ" : "▶", action: "toggle" },
                { label: "⏭", action: "next" },
                { label: root.state.shuffle ? "🔀" : "⇄", action: "shuffle" },
                { label: root.state.loop === "one" ? "↻¹" : root.state.loop === "all" ? "↻" : "↪", action: "loop" }
            ]
            delegate: Rectangle {
                Layout.fillWidth: true
                implicitHeight: 38
                radius: Theme.r(8)
                color: buttonMouse.pressed ? Theme.surfacePressed : Theme.surfaceHigh
                Text { anchors.centerIn: parent; text: modelData.label; color: Theme.text; font.pixelSize: Theme.fs(16) }
                MouseArea {
                    id: buttonMouse
                    anchors.fill: parent
                    onClicked: {
                        if (modelData.action === "shuffle") root.command("shuffle", { value: !root.state.shuffle })
                        else if (modelData.action === "loop") root.command("loop", { value: root.state.loop === "" ? "all" : root.state.loop === "all" ? "one" : "" })
                        else root.command(modelData.action)
                    }
                }
            }
        }
    }

    RowLayout {
        Layout.fillWidth: true
        Text { text: "Громкость"; color: Theme.textSecondary; font.pixelSize: Theme.fs(11) }
        Slider {
            id: volumeSlider
            Layout.fillWidth: true
            implicitHeight: 24
            from: 0
            to: 1
            value: Number(root.state.volume === undefined ? 0.8 : root.state.volume)
            onPressedChanged: if (!pressed) root.command("volume", { value: value })
            background: Rectangle {
                x: volumeSlider.leftPadding
                y: volumeSlider.topPadding + volumeSlider.availableHeight / 2 - height / 2
                width: volumeSlider.availableWidth
                height: 4
                radius: 2
                color: Theme.surfaceHigh
                Rectangle {
                    width: volumeSlider.visualPosition * parent.width
                    height: parent.height
                    radius: 2
                    color: root.accent
                }
            }
            handle: Rectangle {
                x: volumeSlider.leftPadding + volumeSlider.visualPosition * (volumeSlider.availableWidth - width)
                y: volumeSlider.topPadding + volumeSlider.availableHeight / 2 - height / 2
                width: 12
                height: 12
                radius: 6
                color: volumeSlider.pressed ? Theme.accentPressed : root.accent
                border.width: 2
                border.color: Theme.surface
            }
        }
        Text { text: Math.round(volumeSlider.value * 100) + "%"; color: Theme.textMuted; font.pixelSize: Theme.fs(10) }
    }

    RowLayout {
        Layout.fillWidth: true
        Text { text: "Моя библиотека"; color: Theme.text; font.pixelSize: Theme.fs(13); font.bold: true }
        Item { Layout.fillWidth: true }
        Rectangle {
            implicitWidth: 112; implicitHeight: 28; radius: Theme.r(7)
            color: recommendationsMouse.pressed ? Theme.surfacePressed : Theme.surfaceHigh
            Text { anchors.centerIn: parent; text: "Рекомендации"; color: Theme.text; font.pixelSize: Theme.fs(10) }
            MouseArea { id: recommendationsMouse; anchors.fill: parent; onClicked: recommendationsPopup.open() }
        }
        Text {
            text: root.state.queue && root.state.queue.length ? "В очереди: " + root.state.queue.length : ""
            color: Theme.textMuted; font.pixelSize: Theme.fs(10)
        }
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.minimumHeight: 150
        radius: Theme.r(10)
        color: Theme.surface
        clip: true
        ListView {
            anchors.fill: parent
            anchors.margins: 4
            model: root.library
            spacing: 2
            delegate: Rectangle {
                width: ListView.view.width
                height: 48
                radius: Theme.r(7)
                color: modelData.path === root.state.current ? Theme.surfaceHigh : rowMouse.containsMouse ? Theme.surfaceHigh : "transparent"
                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 10; anchors.rightMargin: 8
                    spacing: 8
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Text { Layout.fillWidth: true; text: modelData.title || "Без названия"; color: Theme.text; font.pixelSize: Theme.fs(12); elide: Text.ElideRight }
                        Text { Layout.fillWidth: true; text: modelData.artist || "Неизвестный исполнитель"; color: Theme.textMuted; font.pixelSize: Theme.fs(10); elide: Text.ElideRight }
                    }
                    Text {
                        text: modelData.path === root.state.current && root.playing ? "♫" : "⋯"
                        color: root.accent; font.pixelSize: Theme.fs(16)
                    }
                    Rectangle {
                        implicitWidth: 28; implicitHeight: 28; radius: 6; color: queueMouse.pressed ? Theme.surfacePressed : "transparent"
                        Text { anchors.centerIn: parent; text: "+"; color: Theme.textSecondary; font.pixelSize: 18 }
                        MouseArea { id: queueMouse; anchors.fill: parent; onClicked: root.command("queue", { path: modelData.path }) }
                    }
                }
                MouseArea {
                    id: rowMouse
                    anchors.fill: parent
                    z: -1
                    hoverEnabled: true
                    onDoubleClicked: root.command("track", { index: index })
                }
            }
            Text {
                anchors.centerIn: parent
                visible: root.library.length === 0
                text: "Библиотека пуста\nУкажи папку выше и нажми «Сканировать»"
                color: Theme.textMuted; font.pixelSize: Theme.fs(12); horizontalAlignment: Text.AlignHCenter
            }
        }
    }


    Popup {
        id: recommendationsPopup
        parent: Overlay.overlay
        anchors.centerIn: Overlay.overlay
        width: Math.min(root.width - 16, 560)
        height: Math.min(root.height - 24, 470)
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        onOpened: {
            root.selectedRecommendationIndex = -1
            root.command("recommend", { force: false })
        }
        background: Rectangle {
            radius: Theme.r(14)
            color: Theme.surface
            border.width: 1
            border.color: Theme.surfaceHigh
        }
        contentItem: ColumnLayout {
            spacing: 9
            RowLayout {
                Layout.fillWidth: true
                Text { text: "Персональные рекомендации"; color: Theme.text; font.pixelSize: Theme.fs(15); font.bold: true }
                Item { Layout.fillWidth: true }
                Text {
                    text: root.state.recommendation_status || "Подбор музыки"
                    color: Theme.textMuted; font.pixelSize: Theme.fs(10)
                    elide: Text.ElideRight
                    Layout.maximumWidth: 180
                }
            }
            ListView {
                id: recommendationList
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 3
                model: root.state.recommendations || []
                delegate: Rectangle {
                    required property int index
                    required property var modelData
                    width: recommendationList.width
                    height: 58
                    radius: Theme.r(8)
                    color: root.selectedRecommendationIndex === index ? Theme.surfaceHigh : "transparent"
                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 6
                        spacing: 9
                        Rectangle {
                            Layout.preferredWidth: 44; Layout.preferredHeight: 44
                            radius: Theme.r(6); color: Theme.surfaceHigh; clip: true
                            Image { anchors.fill: parent; source: modelData.cover || ""; fillMode: Image.PreserveAspectCrop; asynchronous: true }
                            Text { anchors.centerIn: parent; text: "♫"; color: Theme.textMuted; visible: !modelData.cover }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            Text {
                                Layout.fillWidth: true
                                text: (modelData.explore ? "✨ " : "") + (modelData.title || "Без названия")
                                color: Theme.text; font.pixelSize: Theme.fs(11); font.bold: true
                                elide: Text.ElideRight
                            }
                            Text {
                                Layout.fillWidth: true
                                text: (modelData.artist || "Неизвестный исполнитель") + " · " + (modelData.reason || "")
                                color: Theme.textMuted; font.pixelSize: Theme.fs(9)
                                elide: Text.ElideRight
                            }
                        }
                    }
                    MouseArea {
                        anchors.fill: parent
                        onClicked: root.selectedRecommendationIndex = index
                        onDoubleClicked: {
                            root.selectedRecommendationIndex = index
                            root.command("recommend_action", { recommendation_action: "preview", index: index })
                        }
                    }
                }
                Text {
                    anchors.centerIn: parent
                    visible: recommendationList.count === 0
                    width: parent.width - 24
                    text: root.state.recommendation_status || "Пока нет рекомендаций"
                    color: Theme.textMuted; font.pixelSize: Theme.fs(11)
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Rectangle {
                    Layout.fillWidth: true; implicitHeight: 34; radius: Theme.r(8)
                    color: refreshRecommendationsMouse.pressed ? Theme.surfacePressed : Theme.surfaceHigh
                    Text { anchors.centerIn: parent; text: "Обновить"; color: Theme.text; font.pixelSize: Theme.fs(10) }
                    MouseArea { id: refreshRecommendationsMouse; anchors.fill: parent; onClicked: root.command("recommend", { force: true }) }
                }
                Rectangle {
                    Layout.fillWidth: true; implicitHeight: 34; radius: Theme.r(8)
                    color: previewRecommendationMouse.pressed ? Theme.surfacePressed : Theme.surfaceHigh
                    Text { anchors.centerIn: parent; text: root.state.preview_playing ? "Пауза превью" : "▶ Превью"; color: Theme.text; font.pixelSize: Theme.fs(10) }
                    MouseArea { id: previewRecommendationMouse; anchors.fill: parent; enabled: root.selectedRecommendationIndex >= 0; onClicked: root.command("recommend_action", { recommendation_action: "preview", index: root.selectedRecommendationIndex }) }
                }
                Rectangle {
                    Layout.fillWidth: true; implicitHeight: 34; radius: Theme.r(8)
                    color: likeRecommendationMouse.pressed ? Theme.surfacePressed : Theme.surfaceHigh
                    Text { anchors.centerIn: parent; text: "♥ Нравится"; color: Theme.text; font.pixelSize: Theme.fs(10) }
                    MouseArea { id: likeRecommendationMouse; anchors.fill: parent; enabled: root.selectedRecommendationIndex >= 0; onClicked: root.command("recommend_action", { recommendation_action: "like", index: root.selectedRecommendationIndex }) }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Rectangle {
                    Layout.fillWidth: true; implicitHeight: 32; radius: Theme.r(8)
                    color: dismissRecommendationMouse.pressed ? Theme.surfacePressed : Theme.surfaceHigh
                    Text { anchors.centerIn: parent; text: "Не интересно"; color: Theme.textSecondary; font.pixelSize: Theme.fs(10) }
                    MouseArea { id: dismissRecommendationMouse; anchors.fill: parent; enabled: root.selectedRecommendationIndex >= 0; onClicked: root.command("recommend_action", { recommendation_action: "dismiss", index: root.selectedRecommendationIndex }) }
                }
                Rectangle {
                    Layout.fillWidth: true; implicitHeight: 32; radius: Theme.r(8)
                    color: dislikeArtistMouse.pressed ? Theme.surfacePressed : Theme.surfaceHigh
                    Text { anchors.centerIn: parent; text: "Не рекомендовать исполнителя"; color: Theme.textSecondary; font.pixelSize: Theme.fs(10) }
                    MouseArea { id: dislikeArtistMouse; anchors.fill: parent; enabled: root.selectedRecommendationIndex >= 0; onClicked: root.command("recommend_action", { recommendation_action: "dislike_artist", index: root.selectedRecommendationIndex }) }
                }
            }
        }
    }

    Text {
        Layout.fillWidth: true
        text: "Discord Rich Presence: " + (root.api && root.api.settings.discord ? "включён" : "настройка в параметрах плагина")
        color: Theme.textMuted; font.pixelSize: Theme.fs(10)
    }
}
