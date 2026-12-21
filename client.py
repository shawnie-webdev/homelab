import requests
import socket

def get_local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # Connects to a public DNS IP; no packets are actually sent
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
    except Exception:
        ip = "127.0.0.1"
    finally:
        s.close()
    return ip

## VARIABLES ##
JOIN_TOKEN = "join-token-here"
NAME = "device-name-here"

## attention-severity ranges from 0-5, and so do all the summaries
## where 0 is best, and 5 is very required attention
DATA = {
    "attention-severity": 0,
    "memory-summary" :  0,
    "temperature-summary" : 0,
    "local-ip" : get_local_ip(),
    "system-uptime" : 0,
    "system-running-processes" : 0
}

SERVER_URL = "https://homelab-q6r7.onrender.com"
## ##

DEVICE_ID = None
DEVICE_TOKEN = None
CONNECTED = False


def connect():
    global DEVICE_ID, DEVICE_TOKEN, CONNECTED

    try:
        response = requests.post(!1
            f"{SERVER_URL}/api/join",
            json={
                "joinToken": JOIN_TOKEN,
                "name": NAME,
                "data": DATA
            },
            timeout=15
        )

        response.raise_for_status()
        result = response.json()

        device = result["device"]
        DEVICE_ID = device["id"]
        DEVICE_TOKEN = device["token"]
        CONNECTED = True

        print(f"[HOMELAB] Connected as {NAME}")
        print(f"[HOMELAB] Device ID: {DEVICE_ID}")

        return True

    except (requests.RequestException, KeyError, ValueError) as error:
        print(f"[HOMELAB] Connection failed: {error}")
        return False


def disconnect():
    global CONNECTED

    CONNECTED = False
    print("[HOMELAB] Disconnected locally.")

    # The current API has no disconnect endpoint.
    # The server will mark this device offline after its
    # heartbeat timeout expires.


def update_data():
    if not CONNECTED or not DEVICE_ID or not DEVICE_TOKEN:
        print("[HOMELAB] Device is not connected.")
        return False

    try:
        response = requests.post(
            f"{SERVER_URL}/api/heartbeat",
            headers={
                "Authorization": f"Bearer {DEVICE_TOKEN}"
            },
            json={
                "id": DEVICE_ID,
                "data": DATA
            },
            timeout=15
        )

        response.raise_for_status()

        print("[HOMELAB] Data updated.")
        return True

    except requests.RequestException as error:
        print(f"[HOMELAB] Update failed: {error}")
        return False


if __name__ == "__main__":
    if connect():
        update_data()
