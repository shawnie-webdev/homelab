import os
import re
import signal
import socket
import subprocess
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

# Load .env from the same directory as this script, regardless of the
# directory from which the script is launched.
SCRIPT_DIR = Path(__file__).resolve().parent
load_dotenv(SCRIPT_DIR / ".env")

## CONFIGURATION (.env) ##
JOIN_TOKEN = os.getenv("JOIN_TOKEN", "").strip()
NAME = os.getenv("DEVICE_NAME", socket.gethostname()).strip()
SERVER_URL = os.getenv(
    "SERVER_URL",
    "https://homelab-q6r7.onrender.com",
).strip().rstrip("/")
HEARTBEAT_INTERVAL = max(5, int(os.getenv("HEARTBEAT_INTERVAL", "30")))
## ##

DEVICE_ID = None
DEVICE_TOKEN = None
CONNECTED = False
RUNNING = True


def get_local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # Opens a UDP socket toward a public resolver to pick the outbound interface IP
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def get_uptime_seconds():
    with open("/proc/uptime", "r", encoding="utf-8") as f:
        return int(float(f.read().split()[0]))


def get_memory_usage_pct():
    meminfo = {}
    with open("/proc/meminfo", "r", encoding="utf-8") as f:
        for line in f:
            parts = line.split(":", 1)
            if len(parts) == 2:
                key = parts[0].strip()
                match = re.search(r"(\d+)", parts[1])
                if match:
                    meminfo[key] = int(match.group(1))

    total = meminfo.get("MemTotal", 0)
    available = meminfo.get("MemAvailable", 0)
    if total <= 0:
        return 0.0
    return ((total - available) / total) * 100.0


def get_cpu_temp_c():
    thermal_path = "/sys/class/thermal/thermal_zone0/temp"
    try:
        with open(thermal_path, "r", encoding="utf-8") as f:
            return int(f.read().strip()) / 1000.0
    except (OSError, ValueError):
        return None


def get_running_processes():
    try:
        output = subprocess.check_output(
            ["ps", "-e", "--no-headers"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        return len([line for line in output.splitlines() if line.strip()])
    except (OSError, subprocess.SubprocessError):
        return sum(1 for entry in os.listdir("/proc") if entry.isdigit())


def pct_to_severity(pct, thresholds=(50, 65, 75, 85, 95)):
    for score, limit in enumerate(thresholds):
        if pct < limit:
            return score
    return 5


def temp_to_severity(temp_c):
    if temp_c is None:
        return 0
    # Typical Pi throttling starts around 80-85 C
    return pct_to_severity(temp_c, thresholds=(50, 60, 70, 75, 80))


def collect_data():
    mem_pct = get_memory_usage_pct()
    temp_c = get_cpu_temp_c()

    mem_summary = pct_to_severity(mem_pct)
    temp_summary = temp_to_severity(temp_c)
    attention_severity = max(mem_summary, temp_summary)

    return {
        "attention-severity": attention_severity,
        "memory-summary": mem_summary,
        "temperature-summary": temp_summary,
        "local-ip": get_local_ip(),
        "system-uptime": get_uptime_seconds(),
        "system-running-processes": get_running_processes(),
    }


def connect():
    global DEVICE_ID, DEVICE_TOKEN, CONNECTED

    if not JOIN_TOKEN:
        print("[HOMELAB] JOIN_TOKEN is missing. Set it in the local .env file.")
        return False

    payload = {
        "joinToken": JOIN_TOKEN,
        "name": NAME,
        "data": collect_data(),
    }

    try:
        response = requests.post(
            f"{SERVER_URL}/api/join",
            json=payload,
            timeout=15,
        )
        response.raise_for_status()
        result = response.json()

        device = result["device"]
        DEVICE_ID = device["id"]
        DEVICE_TOKEN = result["deviceToken"]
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


def update_data():
    if not CONNECTED or not DEVICE_ID or not DEVICE_TOKEN:
        print("[HOMELAB] Device is not connected.")
        return False

    try:
        response = requests.post(
            f"{SERVER_URL}/api/heartbeat",
            headers={"Authorization": f"Bearer {DEVICE_TOKEN}"},
            json={
                "id": DEVICE_ID,
                "data": collect_data(),
            },
            timeout=15,
        )
        response.raise_for_status()
        print("[HOMELAB] Data updated.")
        return True
    except requests.RequestException as error:
        print(f"[HOMELAB] Update failed: {error}")
        return False


def handle_stop(signum, frame):
    global RUNNING
    RUNNING = False
    disconnect()


if __name__ == "__main__":
    signal.signal(signal.SIGINT, handle_stop)
    signal.signal(signal.SIGTERM, handle_stop)

    while RUNNING and not connect():
        time.sleep(10)

    while RUNNING:
        if not update_data():
            # Re-join once if the server restarted and invalidated the session
            CONNECTED = False
            connect()
        for _ in range(HEARTBEAT_INTERVAL):
            if not RUNNING:
                break
            time.sleep(1)
