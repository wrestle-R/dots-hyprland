import QtQuick
import Quickshell
import qs.services
ShellRoot {
    id: root
    property var first
    function check(ok,msg) { if (!ok) throw Error(msg); }
    Component.onCompleted: { const initialStatus = Network.wifiStatus; }
    Timer {
        running:true;repeat:true;interval:700
        property int step:0
        onTriggered: {
            switch (++step) {
                case 1:
                    root.check(Network.wifiNetworks.length===2, "Expected two grouped networks");
                    root.check(Network.active.ssid==="Connected" && Network.active.strength===62, "Must prefer active BSSID");
                    root.check(Network.wifiNetworks.some(n=>n.ssid==="Guest:wifi" && n.strength===56), "Escaped SSID or grouping");
                    root.first = Network.active;
                    root.first.askingPassword = true;
                    root.check(Network.wifiEnabled && Network.networkName==="Connected", "Radio status or name");
                    Network.rescanWifi();
                    break;
                case 2:
                    root.check(Network.wifiNetworks.length===2 && Network.active===root.first && root.first.askingPassword, "Lost identity after refresh");
                    root.check(Network.active.strength===78 && Network.wifiNetworks.some(n=>n.ssid==="Replacement"), "Changed network not updated");
                    root.check(!Network.wifiScanning, "Scan stuck");
                    root.check(Network.wifiStatus==="connected", "Incorrect wifi state");
                    console.log("NETWORK_OK",Network.ethernet,Network.networkStrength);
                    root.check(!Network.ethernet && Network.networkStrength===78,"Incorrect status");
                    Network.connectToWifiNetwork(Network.wifiNetworks.find(n=>n.ssid==="Replacement"));
                    break;
                case 3:
                    const ap=Network.wifiNetworks.find(n=>n.ssid==="Replacement");
                    root.check(ap.askingPassword,"Expected password request");
                    Network.changePassword(ap,"fixture");
                    break;
                case 4:
                    const retry=Network.wifiNetworks.find(n=>n.ssid==="Replacement");
                    root.check(retry.askingPassword, "Failed retry must re-prompt");
                    Network.connectToWifiNetwork(retry);
                    Network.rescanWifi();
                    break;
                case 5:
                    root.check(!Network.wifiScanning && Network.networkStrength===0 && Network.wifiNetworks.length===0,"Empty scan did not clear");
                    console.log("EMPTY_OK");
                    Qt.quit();
            }
        }
    }
    Timer {interval:5500; running:true; onTriggered:Qt.quit()}
}
