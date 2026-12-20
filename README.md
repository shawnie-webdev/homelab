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

## Raspberry Pi heartbeat example

```bash
curl -X POST http://YOUR_SERVER:8080/api/heartbeat \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_DEVICE_TOKEN" \
  -d '{"id":"DEVICE_ID","data":{"temp":1.23}}'
```

## Security

- Use HTTPS through a reverse proxy such as Caddy or Nginx before exposing this service to the internet.
- Keep `.env`, the SQLite database, and device tokens private.
- Only trusted devices should receive `JOIN_TOKEN`.
- `/api/list` is public and reveals device names and activity. Add authentication if that should be private.
- Back up the `data/` directory.
