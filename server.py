import getpass
import secrets

import requests
from flask import Flask, jsonify, render_template_string
from ssh_terminal import register_ssh_terminal

# ------------------------------------------------------------
# Configuration
# ------------------------------------------------------------

SERVER_URL = "https://homelab-q6r7.onrender.com"
HOST = "127.0.0.1"  # Keep the dashboard accessible only locally.
PORT = 5000
REFRESH_INTERVAL = 10_000  # milliseconds

ADMIN_PASSWORD = getpass.getpass("Homelab admin password: ")

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)
register_ssh_terminal(app)

SESSION = requests.Session()
SESSION.headers.update({"Accept": "application/json"})


# ------------------------------------------------------------
# Remote Homelab API
# ------------------------------------------------------------

def api_get_devices():
    response = SESSION.get(f"{SERVER_URL}/api/list", timeout=15)
    response.raise_for_status()
    payload = response.json()
    return payload["devices"]


def api_get_device(device_id):
    response = SESSION.post(
        f"{SERVER_URL}/api/info",
        json={"id": device_id, "password": ADMIN_PASSWORD},
        timeout=15,
    )
    response.raise_for_status()
    return response.json()["device"]


# ------------------------------------------------------------
# Dashboard page
# ------------------------------------------------------------

HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Homelab Dashboard</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/xterm@5.3.0/css/xterm.css">
<script src="https://cdn.jsdelivr.net/npm/xterm@5.3.0/lib/xterm.js"></script>
<style>
* { box-sizing: border-box; }
body {
    margin: 0;
    padding: 30px;
    background: #101410;
    color: #e5eee5;
    font-family: system-ui, sans-serif;
}
header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 12px;
    margin-bottom: 25px;
}
h1 { margin: 0; color: #65e879; }
#status { color: #9ca99c; font-size: 14px; }
#devices {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
    gap: 15px;
}
.device {
    padding: 20px;
    border: 1px solid #414b41;
    border-radius: 12px;
    background: #303630;
    cursor: pointer;
    transition: transform .15s, border-color .15s;
}
.device:hover { transform: translateY(-3px); border-color: #a0b0a0; }
.device.online { background: #163b22; border-color: #39bd61; }
.device h2 { margin: 0 0 12px; font-size: 19px; overflow-wrap: anywhere; }
.indicator { font-size: 13px; color: #c4cfc4; }
.dot {
    display: inline-block;
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: #888;
    margin-right: 6px;
}
.online .dot { background: #53ed7b; }
#details {
    display: none;
    position: fixed;
    inset: 0;
    background: #000a;
    align-items: center;
    justify-content: center;
    padding: 20px;
}
.panel {
    width: 100%;
    max-width: 600px;
    max-height: 85vh;
    overflow: auto;
    background: #1c241d;
    border: 1px solid #425a45;
    border-radius: 14px;
    padding: 24px;
}
.panel h2 { color: #65e879; overflow-wrap: anywhere; }
pre {
    background: #0d120e;
    color: #b9edc1;
    padding: 15px;
    border-radius: 8px;
    overflow: auto;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
}
button {
    background: #285d35;
    color: white;
    border: 0;
    border-radius: 7px;
    padding: 10px 16px;
    cursor: pointer;
}
button:hover { background: #347c45; }
.empty { color: #899589; padding: 20px; }
</style>
</head>
<body>
<header>
    <h1>Homelab</h1>
    <div id="status">Connecting...</div>
</header>

<main id="devices"><div class="empty">Loading devices...</div></main>

<div id="details">
    <section class="panel" role="dialog" aria-modal="true" aria-labelledby="device-name">
        <h2 id="device-name">Device</h2>
        <p id="device-meta"></p>
        <h3>Device data</h3>
        <pre id="device-data">Loading...</pre>
        <hr style="border-color:#425a45;margin:22px 0">
        <h3>SSH terminal</h3>
        <p class="indicator">Connect using the device's SSH account. SSH keys are read by the local dashboard; passwords are not stored.</p>
        <form id="ssh-form" onsubmit="connectSSH(event)">
            <label>Host / IP <input id="ssh-host" required maxlength="253" placeholder="192.168.1.50"></label>
            <label>Username <input id="ssh-user" required maxlength="64" autocomplete="off" placeholder="pi"></label>
            <label>Port <input id="ssh-port" type="number" min="1" max="65535" value="22" required></label>
            <label>Private key path (optional) <input id="ssh-key" maxlength="1024" placeholder="~/.ssh/id_ed25519"></label>
            <button type="submit" id="ssh-connect">Connect via SSH</button>
        </form>
        <div id="ssh-terminal-wrap" style="display:none;margin-top:16px">
            <div id="ssh-status" class="indicator">Connecting...</div>
            <div id="ssh-terminal" style="height:360px;background:#050805;padding:8px;border-radius:8px"></div>
            <button type="button" onclick="disconnectSSH()">Disconnect SSH</button>
        </div>
        <button type="button" onclick="closeDetails()" style="margin-top:18px">Close</button>
    </section>
</div>

<script>
const REFRESH_INTERVAL = {{ refresh_interval }};
const devicesContainer = document.getElementById("devices");
const statusElement = document.getElementById("status");
const details = document.getElementById("details");
let selectedDevice = null;
let sshSocket = null;
let sshTerminal = null;

async function loadDevices() {
    try {
        const response = await fetch("/local/devices");
        if (!response.ok) throw new Error("Dashboard API error");

        const devices = await response.json();
        devicesContainer.replaceChildren();
        statusElement.textContent = `${devices.length} registered device(s)`;

        if (devices.length === 0) {
            const empty = document.createElement("div");
            empty.className = "empty";
            empty.textContent = "No devices registered yet.";
            devicesContainer.appendChild(empty);
            return;
        }

        for (const device of devices) {
            const block = document.createElement("button");
            block.type = "button";
            block.className = "device" + (device.online ? " online" : "");
            block.style.textAlign = "left";
            block.style.color = "inherit";

            const name = document.createElement("h2");
            name.textContent = device.name;

            const indicator = document.createElement("div");
            indicator.className = "indicator";
            const dot = document.createElement("span");
            dot.className = "dot";
            indicator.append(dot, document.createTextNode(
                device.online ? "Active" : "Inactive"
            ));

            const lastActive = document.createElement("p");
            lastActive.className = "indicator";
            lastActive.textContent = "Last active: " + device.lastActive;

            block.append(name, indicator, lastActive);
            block.addEventListener("click", () => openDevice(device));
            devicesContainer.appendChild(block);
        }
    } catch (error) {
        statusElement.textContent = "Connection failed";
        console.error(error);
    }
}

async function openDevice(device) {
    selectedDevice = device.id;
    details.style.display = "flex";
    document.getElementById("device-name").textContent = device.name;
    document.getElementById("device-meta").textContent = "ID: " + device.id;

    const dataElement = document.getElementById("device-data");
    dataElement.textContent = "Loading device data...";

    try {
        const response = await fetch(
            "/local/device/" + encodeURIComponent(device.id)
        );
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || "Could not retrieve data");
        if (selectedDevice !== device.id) return;

        dataElement.textContent = JSON.stringify(result.data, null, 4);
        document.getElementById("ssh-host").value = result.data?.["local-ip"] || "";
        document.getElementById("device-meta").textContent =
            "ID: " + result.id + "\\nLast active: " + result.lastActive;
    } catch (error) {
        if (selectedDevice === device.id) {
            dataElement.textContent = "Error: " + error.message;
        }
    }
}

function connectSSH(event) {
    event.preventDefault();
    disconnectSSH();

    const host = document.getElementById("ssh-host").value.trim();
    const username = document.getElementById("ssh-user").value.trim();
    const port = Number(document.getElementById("ssh-port").value);
    const keyPath = document.getElementById("ssh-key").value.trim();

    if (!host || !username || !Number.isInteger(port) || port < 1 || port > 65535) {
        return;
    }

    const terminalWrap = document.getElementById("ssh-terminal-wrap");
    const status = document.getElementById("ssh-status");
    terminalWrap.style.display = "block";
    status.textContent = "Connecting...";
    document.getElementById("ssh-connect").disabled = true;

    if (sshTerminal) sshTerminal.dispose();
    sshTerminal = new Terminal({ cursorBlink: true, fontSize: 13, convertEol: true });
    sshTerminal.open(document.getElementById("ssh-terminal"));

    const scheme = location.protocol === "https:" ? "wss:" : "ws:";
    sshSocket = new WebSocket(scheme + "//" + location.host + "/local/ssh");
    sshSocket.onopen = () => {
        sshSocket.send(JSON.stringify({ host, username, port, keyPath }));
        status.textContent = "SSH session starting...";
    };
    sshSocket.onmessage = event => {
        sshTerminal.write(event.data);
        status.textContent = "Connected";
    };
    sshSocket.onerror = () => {
        status.textContent = "SSH connection error";
    };
    sshSocket.onclose = () => {
        status.textContent = "SSH session closed";
        document.getElementById("ssh-connect").disabled = false;
    };
    sshTerminal.onData(data => {
        if (sshSocket && sshSocket.readyState === WebSocket.OPEN) sshSocket.send(data);
    });
}

function disconnectSSH() {
    if (sshSocket) {
        sshSocket.close();
        sshSocket = null;
    }
    if (sshTerminal) {
        sshTerminal.dispose();
        sshTerminal = null;
    }
    document.getElementById("ssh-connect").disabled = false;
}

function closeDetails() {
    disconnectSSH();
    details.style.display = "none";
    selectedDevice = null;
}

details.addEventListener("click", event => {
    if (event.target === details) closeDetails();
});

loadDevices();
setInterval(loadDevices, REFRESH_INTERVAL);
</script>
</body>
</html>
"""


@app.get("/")
def dashboard():
    return render_template_string(HTML, refresh_interval=REFRESH_INTERVAL)


@app.get("/local/devices")
def devices():
    try:
        return jsonify(api_get_devices())
    except requests.RequestException:
        app.logger.exception("Could not retrieve device list")
        return jsonify({"error": "Could not contact the Homelab API"}), 502
    except (KeyError, ValueError):
        app.logger.exception("Invalid device-list response")
        return jsonify({"error": "Invalid response from the Homelab API"}), 502


@app.get("/local/device/<device_id>")
def device_info(device_id):
    try:
        device = api_get_device(device_id)
        return jsonify({
            "id": device["id"],
            "name": device["name"],
            "data": device["data"],
            "lastActive": device["lastActive"],
        })
    except requests.HTTPError as error:
        status = error.response.status_code if error.response is not None else 502
        return jsonify({"error": f"Remote API returned HTTP {status}"}), 502
    except requests.RequestException:
        app.logger.exception("Could not retrieve device information")
        return jsonify({"error": "Could not contact the Homelab API"}), 502
    except (KeyError, ValueError):
        app.logger.exception("Invalid device information response")
        return jsonify({"error": "Invalid response from the Homelab API"}), 502


if __name__ == "__main__":
    print("\\nHomelab Dashboard")
    print("-----------------")
    print(f"API: {SERVER_URL}")
    print(f"Website: http://{HOST}:{PORT}")
    print("Press Ctrl+C to stop.\\n")
    app.run(host=HOST, port=PORT, debug=False, use_reloader=False)
