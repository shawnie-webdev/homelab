
import requests

## VARIABLES ##
JOIN_TOKEN = "join-token-here"
NAME = "device-name-here"
DATA = {
    "insert": "initial data here"
}

SERVER_URL = "https://homelab-q6r7.onrender.com"
## ##

DEVICE_ID = None
DEVICE_TOKEN = None
CONNECTED = False


def connect():
    global DEVICE_ID, DEVICE_TOKEN, CONNECTED

    try:
        response = requests.post(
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
