import "dotenv/config";
import express from "express";
import helmet from "helmet";
import rateLimit from "express-rate-limit";
import Database from "better-sqlite3";
import {
  createHash,
  randomBytes,
  timingSafeEqual
} from "node:crypto";
import { mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";

const required = ["JOIN_TOKEN", "ADMIN_PASSWORD"];
for (const key of required) {
  if (!process.env[key] || process.env[key].length < 24) {
    throw new Error(`${key} must be set to a secret of at least 24 characters`);
  }
}

const PORT = Number(process.env.PORT || 8080);
const HOST = process.env.HOST || "127.0.0.1";
const ONLINE_WINDOW_SECONDS = Math.max(
  15,
  Number(process.env.ONLINE_WINDOW_SECONDS || 120)
);
const databasePath = resolve(process.env.DATABASE_PATH || "./data/homelab.sqlite");

mkdirSync(dirname(databasePath), { recursive: true });

const db = new Database(databasePath);
db.pragma("journal_mode = WAL");
db.pragma("foreign_keys = ON");

db.exec(`
  CREATE TABLE IF NOT EXISTS devices (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    data_json TEXT NOT NULL,
    token_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_seen TEXT NOT NULL
  );
`);

const app = express();
app.disable("x-powered-by");
app.use(helmet());
app.use(express.json({ limit: "32kb", strict: true }));

const apiLimiter = rateLimit({
  windowMs: 60_000,
  limit: 120,
  standardHeaders: "draft-8",
  legacyHeaders: false
});
app.use("/api", apiLimiter);

const joinLimiter = rateLimit({
  windowMs: 60_000,
  limit: 5,
  standardHeaders: "draft-8",
  legacyHeaders: false,
  message: { error: "Too many registration attempts. Try again later." }
});
app.use("/api/join", joinLimiter);

function hash(value) {
  return createHash("sha256").update(value, "utf8").digest();
}

function secretMatches(provided, expected) {
  if (typeof provided !== "string") return false;
  const a = hash(provided);
  const b = hash(expected);
  return timingSafeEqual(a, b);
}

function isPlainObject(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function parseDevice(row) {
  return {
    id: row.id,
    name: row.name,
    data: JSON.parse(row.data_json),
    createdAt: row.created_at,
    lastActive: row.last_seen
  };
}

const findDevice = db.prepare("SELECT * FROM devices WHERE id = ?");
const updateDevice = db.prepare(
  "UPDATE devices SET data_json = ?, last_seen = ? WHERE id = ?"
);

// Basic service check.
app.get("/api/health", (_req, res) => {
  res.json({ ok: true, service: "homelab-device-api" });
});

// Register a device. The registration token is shared only by trusted devices.
// A unique device token is returned once and must be kept by that device.
app.post("/api/join", (req, res) => {
  const { name, data, joinToken } = req.body ?? {};

  if (!secretMatches(joinToken, process.env.JOIN_TOKEN)) {
    return res.status(401).json({ error: "Invalid registration token" });
  }

  if (typeof name !== "string" || name.trim().length < 1 || name.trim().length > 64) {
    return res.status(400).json({ error: "name must be a string of 1-64 characters" });
  }

  if (!isPlainObject(data)) {
    return res.status(400).json({ error: "data must be a JSON object" });
  }

  const id = randomBytes(16).toString("hex");
  const deviceToken = randomBytes(32).toString("hex");
  const now = new Date().toISOString();

  db.prepare(`
    INSERT INTO devices (id, name, data_json, token_hash, created_at, last_seen)
    VALUES (?, ?, ?, ?, ?, ?)
  `).run(id, name.trim(), JSON.stringify(data), hash(deviceToken).toString("hex"), now, now);

  return res.status(201).json({
    ok: true,
    device: { id, name: name.trim(), lastActive: now },
    deviceToken,
    message: "Save deviceToken securely; it is only returned during registration."
  });
});

// Public directory: names and activity only, never device data or credentials.
app.get("/api/list", (_req, res) => {
  const rows = db.prepare(
    "SELECT id, name, last_seen FROM devices ORDER BY name COLLATE NOCASE"
  ).all();

  const now = Date.now();
  const devices = rows.map((row) => {
    const lastSeenMs = Date.parse(row.last_seen);
    return {
      id: row.id,
      name: row.name,
      lastActive: row.last_seen,
      online: Number.isFinite(lastSeenMs) &&
        now - lastSeenMs <= ONLINE_WINDOW_SECONDS * 1000
    };
  });

  res.json({ count: devices.length, devices });
});

// Device heartbeat/data update. Device token is sent in the Authorization header.
app.post("/api/heartbeat", (req, res) => {
  const { id, data } = req.body ?? {};
  const authorization = req.get("authorization") || "";
  const match = authorization.match(/^Bearer ([a-f0-9]{64})$/i);

  if (typeof id !== "string" || !match) {
    return res.status(400).json({
      error: "Provide id in the JSON body and Authorization: Bearer <deviceToken>"
    });
  }

  if (data !== undefined && !isPlainObject(data)) {
    return res.status(400).json({ error: "data must be a JSON object" });
  }

  const row = findDevice.get(id);
  if (!row) return res.status(404).json({ error: "Device not found" });

  const providedHash = hash(match[1]).toString("hex");
  const expectedHash = row.token_hash;
  const tokenValid = timingSafeEqual(
    Buffer.from(providedHash, "hex"),
    Buffer.from(expectedHash, "hex")
  );

  if (!tokenValid) return res.status(401).json({ error: "Invalid device token" });

  const now = new Date().toISOString();
  updateDevice.run(
    data === undefined ? row.data_json : JSON.stringify(data),
    now,
    id
  );

  res.json({ ok: true, id, lastActive: now });
});

// Admin-only lookup for a device's full information.
app.post("/api/info", (req, res) => {
  const { id, password } = req.body ?? {};

  if (!secretMatches(password, process.env.ADMIN_PASSWORD)) {
    return res.status(401).json({ error: "Invalid password" });
  }

  if (typeof id !== "string" || id.length > 64) {
    return res.status(400).json({ error: "id is required" });
  }

  const row = findDevice.get(id);
  if (!row) return res.status(404).json({ error: "Device not found" });

  return res.json({ device: parseDevice(row) });
});

app.use((err, _req, res, _next) => {
  if (err instanceof SyntaxError && "body" in err) {
    return res.status(400).json({ error: "Invalid JSON body" });
  }
  console.error("Unhandled request error:", err);
  return res.status(500).json({ error: "Internal server error" });
});

app.listen(PORT, HOST, () => {
  console.log(`Homelab API listening on http://${HOST}:${PORT}`);
});
