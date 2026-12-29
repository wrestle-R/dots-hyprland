pragma Singleton
pragma ComponentBehavior: Bound

import Quickshell
import Quickshell.Io
import QtQuick
import QtPositioning

import qs.modules.common

Singleton {
    id: root
    // 10 minute
    readonly property int fetchInterval: Config.options.bar.weather.fetchInterval * 60 * 1000
    readonly property string city: Config.options.bar.weather.city
    readonly property bool useUSCS: Config.options.bar.weather.useUSCS
    readonly property bool gpsActive: Config.options.bar.weather.enableGPS

    onUseUSCSChanged: if (!gpsActive || location?.valid) Qt.callLater(root.getData)
    onCityChanged: if (!gpsActive) Qt.callLater(root.getData)

    property var location: ({
        valid: false,
        lat: 0,
        long: 0
    })

    property var data: ({
        uv: 0,
        humidity: 0,
        sunrise: 0,
        sunset: 0,
        windDir: 0,
        wCode: 0,
        city: 0,
        wind: 0,
        precip: 0,
        visib: 0,
        press: 0,
        temp: 0,
        tempFeelsLike: 0,
        lastRefresh: 0,
    })

    function refineData(data) {
        let temp = {};
        temp.uv = data?.current?.uvIndex || 0;
        temp.humidity = (data?.current?.humidity || 0) + "%";
        temp.sunrise = data?.astronomy?.sunrise || "0.0";
        temp.sunset = data?.astronomy?.sunset || "0.0";
        temp.windDir = data?.current?.winddir16Point || "N";
        temp.wCode = data?.current?.weatherCode || "113";
        temp.city = data?.location?.areaName?.[0]?.value || "City";
        temp.temp = "";
        temp.tempFeelsLike = "";
        if (root.useUSCS) {
            temp.wind = (data?.current?.windspeedMiles || 0) + " mph";
            temp.precip = (data?.current?.precipInches || 0) + " in";
            temp.visib = (data?.current?.visibilityMiles || 0) + " m";
            temp.press = (data?.current?.pressureInches || 0) + " psi";
            temp.temp += (data?.current?.temp_F || 0);
            temp.tempFeelsLike += (data?.current?.FeelsLikeF || 0);
            temp.temp += "°F";
            temp.tempFeelsLike += "°F";
        } else {
            temp.wind = (data?.current?.windspeedKmph || 0) + " km/h";
            temp.precip = (data?.current?.precipMM || 0) + " mm";
            temp.visib = (data?.current?.visibility || 0) + " km";
            temp.press = (data?.current?.pressure || 0) + " hPa";
            temp.temp += (data?.current?.temp_C || 0);
            temp.tempFeelsLike += (data?.current?.FeelsLikeC || 0);
            temp.temp += "°C";
            temp.tempFeelsLike += "°C";
        }
        temp.lastRefresh = DateTime.time + " • " + DateTime.date;
        root.data = temp;
    }

    // Merge preference changes and ignore replies for a superseded location.
    property int generation: 0
    function getData() {
        generation++
        refreshDelay.restart()
    }
    Timer {
        id: refreshDelay
        interval: 200
        onTriggered: {
            if (fetcher.running) {
                fetcher.queued = true
                return
            }
            const place = root.gpsActive && root.location.valid
                ? root.location.lat + "," + root.location.long
                : encodeURIComponent(root.city.trim()).replace(/%20/g, "+")
            fetcher.request = root.generation
            fetcher.exec(["curl", "-fsS", "--max-time", "15", "https://wttr.in/" + place + "?format=j1"])
        }
    }
    Process {
        id: fetcher
        property int request
        property bool queued: false
        stdout: StdioCollector {
            onStreamFinished: {
                if (!text || fetcher.request !== root.generation || fetcher.queued) return
                try {
                    const data = JSON.parse(text)
                    if (data.current_condition?.length)
                        root.refineData({current: data.current_condition[0], location: data.nearest_area?.[0], astronomy: data.weather?.[0]?.astronomy?.[0]})
                } catch (error) {
                    console.warn("Invalid weather response")
                }
            }
        }
        onExited: {
            if (queued) {
                queued = false
                refreshDelay.restart()
            }
        }
    }

    PositionSource {
        id: positionSource
        onPositionChanged: {
            if (!root.gpsActive || !position.latitudeValid || !position.longitudeValid) return
            root.location = {valid: true, lat: position.coordinate.latitude, long: position.coordinate.longitude}
            positionTimeout.stop()
            root.getData()
        }
    }

    function requestWeather() {
        positionTimeout.stop()
        if (gpsActive && positionSource.valid) {
            positionTimeout.start()
            positionSource.update(15000)
        } else {
            location = {valid: false, lat: 0, long: 0}
            getData()
        }
    }
    onGpsActiveChanged: Qt.callLater(root.requestWeather)
    Timer {
        id: positionTimeout
        interval: 15000
        onTriggered: root.getData()
    }
    Timer {
        running: true
        repeat: true
        interval: Math.max(60000, root.fetchInterval)
        triggeredOnStart: true
        onTriggered: root.requestWeather()
    }
}
