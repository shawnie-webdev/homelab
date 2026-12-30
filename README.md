# Homelab Device API

A small Node.js service for registering devices, tracking their last activity, and retrieving reported JSON data.

## Install

Requires Node.js 20 or newer.

```bash
npm install
cp .env.example .env
```

Set different random values for `JOIN_TOKEN` and `ADMIN_PASSWORD`. Generate each with `openssl rand -hex 32`.

Start with `npm start`. The default bind address is `127.0.0.1:8080`. Set `HOST=0.0.0.0` only when other machines on your LAN should connect. SQLite data is stored in `data/homelab.sqlite`.

## API

### POST /api/join

Requires the shared registration token.

```json
{
  "name": "Living Room Pi",
  "joinToken": "YOUR_JOIN_TOKEN",
  "data": { "temp": 1.23 }
}
```

Returns a generated device `id` and unique `deviceToken`. Save both securely on the device; the token is only returned once.

### GET /api/list

Returns device IDs, names, last activity timestamps, and an online indicator. It does not expose device data.

### POST /api/heartbeat

Devices call this periodically to update last activity and optionally replace their data. Send `Authorization: Bearer YOUR_DEVICE_TOKEN`.

```json
{ "id": "DEVICE_ID", "data": { "temp": 1.23 } }
```

Omit `data` to keep the previous data. Default online window: 120 seconds.

### POST /api/info

Requires the admin password in the JSON body.

```json
{ "id": "DEVICE_ID", "password": "YOUR_ADMIN_PASSWORD" }
```

Returns the full stored device information.

### GET /api/health

Simple service health check.

## Raspberry Pi client configuration

The Python device client reads settings from a local `.env` file beside `client-pi.py`.
Copy `.env.example` to `.env` (or create a separate client-side `.env`) and set:

```dotenv
JOIN_TOKEN=your_registration_token
DEVICE_NAME=raspberry-pi
SERVER_URL=https://homelab-q6r7.onrender.com
HEARTBEAT_INTERVAL=30
```

Install dependencies with `pip install -r requirements.txt`, then run `python client-pi.py`.
The client loads `.env` relative to its own location, not the current working directory.
Never commit the real `.env` file or share its secrets.

## Raspberry Pi heartbeat example

```bash
curl -X POST http://YOUR_SERVER:8080/api/heartbeat \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_DEVICE_TOKEN" \
  -d '{"id":"DEVICE_ID","data":{"temp":1.23}}'
```

## SSH device management (local dashboard)

The local Python dashboard can launch a native terminal window and connect to a
registered device using the system OpenSSH client on the computer running `server.py`.
The hosted device API does not proxy SSH traffic and does not store SSH credentials.

- Select a device, enter its SSH hostname/IP, username, and port (normally 22).
- Optionally provide a private-key file path on the dashboard computer. Leave it blank
  to use the local OpenSSH agent/default identity files.
- The SSH client uses normal host-key verification. Verify a device's fingerprint on
  first connection; do not disable host-key checking.
- Key passphrases should be handled by your local `ssh-agent`. The dashboard does not
  collect or store SSH passwords.
- Keep the dashboard bound to `127.0.0.1`. The terminal is launched on the computer
  running the dashboard, not on a remote browser's computer.

The dashboard requires the system `ssh` client and a supported terminal emulator
such as Kitty, Alacritty, Foot, Konsole, or xterm.


## DEVFO device status page (Debian)

Run `devfo.py` on each Debian device (including Raspberry Pi OS based on Debian) to
serve its own live status page. It reads local system metrics and reports its Tailscale
IPv4 address when the Tailscale CLI is available.

Install dependencies and start it:

```bash
sudo apt update
sudo apt install -y python3-venv
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
sudo --preserve-env=PATH .venv/bin/python devfo.py
```

By default DEVFO binds to `0.0.0.0:80`, leaving SSH on port 22 alone. Open
`http://100.x.x.x/devfo` using that device's Tailscale IP. Port 80 is privileged
on Linux, so run with suitable permission (or grant the Python interpreter
`CAP_NET_BIND_SERVICE`). To use an unprivileged port instead, set
`DEVFO_PORT=8080` and browse to `http://100.x.x.x:8080/devfo`.

Optional per-device labels:

```bash
DEVFO_DEVICE_NAME="Living Room Pi" DEVFO_DEVICE_VERSION="1.0" python devfo.py
```

The page refreshes telemetry every five seconds and shows hostname, user, temperature,
uptime, memory, CPU, OS and device details, plus memory and CPU doughnut charts.
Temperature availability depends on sensor support and permissions. The page is
reachable by any device allowed by your Tailscale network policy; keep that tailnet
restricted to trusted devices.

## Security

- Use HTTPS through a reverse proxy such as Caddy or Nginx before exposing this service to the internet.
- Keep `.env`, the SQLite database, and device tokens private.
- Only trusted devices should receive `JOIN_TOKEN`.
- `/api/list` is public and reveals device names and activity. Add authentication if that should be private.
- Back up the `data/` directory.

## Local Python dashboard

The repository also includes `server.py`, a local dashboard for viewing registered devices and their reported data.

Requires Python 3.10 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python server.py
```

On Windows, activate the environment with `.venv\\Scripts\\activate` instead.

When prompted, enter the same `ADMIN_PASSWORD` configured on the hosted Homelab API. Then open http://127.0.0.1:5000 in your browser. The dashboard refreshes the device list every 10 seconds. Select a device to retrieve its latest JSON data.

The dashboard binds to `127.0.0.1` and is intended for local use. Do not change this to `0.0.0.0` unless you add suitable authentication and network protections.
