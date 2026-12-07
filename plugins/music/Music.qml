import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import qs

ColumnLayout {
    id: root
    property var api
    property var tracks: []
    property var currentTrack: ({})
    property string currentPath: ""
    property string artworkUrl: ""
    property string query: ""
    property int position: 0
    property int duration: 0
    property bool playing: false
    property bool shuffle: false
    property string loopMode: ""
    property real volume: 0.8
    property int queueCount: 0
    spacing: 10

    function call(action, data) {
        api.http("http://127.0.0.1:17861/command", {method:"POST",headers:{"Content-Type":"application/json"},body:Object.assign({action:action},data||{}),timeout:5000}, function(status, text) {
            if (status !== 200) { api.warn("Glide Music backend недоступен. Проверь зависимости."); return }
            refresh()
        })
    }
    function refresh() {
        api.http("http://127.0.0.1:17861/state", {timeout:3000}, function(status,text) {
            if(status!==200)return
            try {
                var s=JSON.parse(text)
                tracks=s.library||[]; currentPath=s.current||""; currentTrack=s.track||{}; artworkUrl=s.artwork_url||""
                position=s.position||0; duration=s.duration||0; playing=!!s.playing
                shuffle=!!s.shuffle; loopMode=s.loop||""; volume=s.volume===undefined?0.8:s.volume; queueCount=(s.queue||[]).length
            } catch(e) { api.warn("Glide Music: "+e) }
        })
    }
    function fmt(ms) { var s=Math.floor(Math.max(0,ms)/1000); return Math.floor(s/60)+":"+("0"+s%60).slice(-2) }
    readonly property var filtered: {
        var q=query.toLowerCase()
        return q?tracks.filter(t=>(t.title+" "+t.artist+" "+t.path).toLowerCase().indexOf(q)>=0):tracks
    }
    Component.onCompleted: {
        refresh()
        if(api.settings.library && tracks.length===0) call("scan",{path:api.settings.library})
        if(!api.settings.discord) call("discord",{value:false})
    }
    Timer { interval:1500; repeat:true; running:true; onTriggered:root.refresh() }

    RowLayout {
        Layout.fillWidth:true
        Text { text:"Glide Music"; color:Theme.text; font.pixelSize:Theme.fs(20); font.bold:true }
        Item { Layout.fillWidth:true }
        ToolButton { text:"↻"; onClicked:root.refresh() }
        ToolButton { text:"＋"; onClicked:api.pickFile({title:"Добавить аудиофайлы",filters:[{name:"Аудио",patterns:["*.mp3","*.flac","*.m4a","*.ogg","*.opus","*.wav","*.aac"]}]},function(paths){if(paths)root.call("add",{paths:paths})}) }
        ToolButton { text:"Сканировать папку"; enabled:!!api.settings.library; onClicked:root.call("scan",{path:api.settings.library}) }
    }
    TextField { Layout.fillWidth:true; placeholderText:"Поиск по библиотеке"; text:root.query; onTextChanged:root.query=text }
    Rectangle {
        Layout.fillWidth:true; implicitHeight:112; radius:Theme.r(12); color:Theme.surface
        RowLayout {
            anchors.fill:parent; anchors.margins:12; spacing:12
            Rectangle {
                Layout.preferredWidth:84; Layout.preferredHeight:84; radius:Theme.r(8); color:Theme.surfaceHigher; clip:true
                Image { anchors.fill:parent; source:root.artworkUrl || ("http://127.0.0.1:17861/cover?track="+encodeURIComponent(root.currentPath)); fillMode:Image.PreserveAspectCrop; asynchronous:true }
                Text { anchors.centerIn:parent; text:"♫"; color:Theme.textMuted; font.pixelSize:30; visible:!root.currentPath }
            }
            ColumnLayout {
                Layout.fillWidth:true; spacing:3
                Text { Layout.fillWidth:true; text:root.currentTrack.title||"Ничего не играет"; color:Theme.text; font.bold:true; elide:Text.ElideRight }
                Text { Layout.fillWidth:true; text:root.currentTrack.artist||"Выберите трек из библиотеки"; color:Theme.textSecondary; elide:Text.ElideRight }
                Slider { Layout.fillWidth:true; from:0; to:Math.max(1,root.duration); value:root.position; onMoved:root.call("seek",{position:value}) }
                Text { text:root.fmt(root.position)+" / "+root.fmt(root.duration); color:Theme.textMuted; font.pixelSize:Theme.fs(10) }
            }
        }
    }
    RowLayout {
        Layout.fillWidth:true
        Item { Layout.fillWidth:true }
        ToolButton { text:root.shuffle?"🔀":"⇄"; highlighted:root.shuffle; onClicked:root.call("shuffle",{value:!root.shuffle}) }
        ToolButton { text:"⏮"; onClicked:root.call("previous") }
        Button { text:root.playing?"Ⅱ":"▶"; onClicked:root.call("toggle") }
        ToolButton { text:"⏭"; onClicked:root.call("next") }
        ToolButton { text:root.loopMode==="one"?"↻¹":root.loopMode==="all"?"↻":"↪"; highlighted:root.loopMode!==""; onClicked:root.call("loop",{value:root.loopMode===""?"all":root.loopMode==="all"?"one":""}) }
        Item { Layout.fillWidth:true }
    }
    RowLayout {
        Layout.fillWidth:true
        Text { text:"Громкость"; color:Theme.textSecondary; font.pixelSize:Theme.fs(11) }
        Slider { Layout.fillWidth:true; from:0; to:1; value:root.volume; onMoved:root.call("volume",{value:value}) }
        Text { text:Math.round(root.volume*100)+"%"; color:Theme.textMuted; font.pixelSize:Theme.fs(10) }
    }
    Text { text:"БИБЛИОТЕКА · "+root.filtered.length+"     В ОЧЕРЕДИ · "+(root.queueCount||0); color:Theme.textMuted; font.pixelSize:Theme.fs(11); font.bold:true }
    ListView {
        Layout.fillWidth:true; Layout.fillHeight:true; clip:true; model:root.filtered; spacing:3
        delegate: Rectangle {
            required property var modelData
            width:ListView.view.width; height:50; radius:Theme.r(8)
            color:modelData.path===root.currentPath?Theme.surfaceHigher:ma.containsMouse?Theme.surface:"transparent"
            RowLayout {
                anchors.fill:parent; anchors.leftMargin:10; anchors.rightMargin:8
                Text { text:modelData.path===root.currentPath&&root.playing?"♫":"♪"; color:Theme.accent; font.pixelSize:18 }
                ColumnLayout {
                    Layout.fillWidth:true; spacing:1
                    Text { Layout.fillWidth:true; text:modelData.title||"Без названия"; color:Theme.text; elide:Text.ElideRight; font.pixelSize:Theme.fs(13) }
                    Text { Layout.fillWidth:true; text:modelData.artist||"Неизвестный исполнитель"; color:Theme.textMuted; elide:Text.ElideRight; font.pixelSize:Theme.fs(11) }
                }
                ToolButton { text:"＋"; onClicked:root.call("queue",{path:modelData.path}) }
            }
            MouseArea { id:ma; anchors.fill:parent; hoverEnabled:true; onDoubleClicked:root.call("track",{index:root.tracks.findIndex(t=>t.path===modelData.path)}) }
        }
    }
}
