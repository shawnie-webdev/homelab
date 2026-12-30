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

// -----------------------------------------------------------------------------
// Configuration
// -----------------------------------------------------------------------------

function requiredSecret(name) {
  const value = process.env[name];

  if (typeof value !== "string" || value.length < 32) {
    throw new Error(`${name} must be configured with a secret of at least 32 characters`);
  }

  return value;
}

const JOIN_TOKEN = requiredSecret("JOIN_TOKEN");
const ADMIN_PASSWORD = requiredSecret("ADMIN_PASSWORD");

if (JOIN_TOKEN === ADMIN_PASSWORD) {
  throw new Error("JOIN_TOKEN and ADMIN_PASSWORD must be different secrets");
}

const PORT = Number(process.env.PORT || 8080);
const HOST = process.env.HOST || "0.0.0.0";
const ONLINE_WINDOW_SECONDS = Math.max(
  15,
  Number.parseInt(process.env.ONLINE_WINDOW_SECONDS || "120", 10)
);
const DATABASE_PATH = resolve(
  process.env.DATABASE_PATH || "./data/homelab.sqlite"
);

if (!Number.isInteger(PORT) || PORT < 1 || PORT > 65535) {
  throw new Error("PORT must be a valid TCP port");
}

if (!Number.isFinite(ONLINE_WINDOW_SECONDS)) {
  throw new Error("ONLINE_WINDOW_SECONDS must be a valid number");
}

// -----------------------------------------------------------------------------
// Database
// -----------------------------------------------------------------------------

mkdirSync(dirname(DATABASE_PATH), { recursive: true });

const db = new Database(DATABASE_PATH);
db.pragma("journal_mode = WAL");
db.pragma("foreign_keys = ON");
db.pragma("busy_timeout = 5000");

db.exec(`
  CREATE TABLE IF NOT EXISTS devices (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    data_json  TEXT NOT NULL,
    token_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_seen  TEXT NOT NULL
  );

  CREATE INDEX IF NOT EXISTS idx_devices_name
  ON devices(name COLLATE NOCASE);
`);

const statements = {
  insertDevice: db.prepare(`
    INSERT INTO devices (
      id, name, data_json, token_hash, created_at, last_seen
    ) VALUES (
      @id, @name, @data, @tokenHash, @createdAt, @lastSeen
    )
  `),

  getDevice: db.prepare("SELECT * FROM devices WHERE id = ?"),

  listDevices: db.prepare(`
    SELECT id, name, last_seen
    FROM devices
    ORDER BY name COLLATE NOCASE
  `),

  updateDevice: db.prepare(`
    UPDATE devices
    SET data_json = ?, last_seen = ?
    WHERE id = ?
  `)
};

// -----------------------------------------------------------------------------
// Helpers
// -----------------------------------------------------------------------------

function sha256(value) {
  return createHash("sha256").update(value, "utf8").digest();
}

function secureEquals(provided, expected) {
  if (typeof provided !== "string" || typeof expected !== "string") {
    return false;
  }

  // Hashing both values gives timingSafeEqual fixed-length buffers.
  return timingSafeEqual(sha256(provided), sha256(expected));
}

function isObject(value) {
  return value !== null &&
    typeof value === "object" &&
    !Array.isArray(value);
}

function isValidName(name) {
  return typeof name === "string" &&
    name.trim().length >= 1 &&
    name.trim().length <= 64;
}

function isValidId(id) {
  return typeof id === "string" &&
    /^[a-f0-9]{32}$/i.test(id);
}

function getBearerToken(req) {
  const header = req.get("authorization") || "";
  const match = header.match(/^Bearer ([a-f0-9]{64})$/i);
  return match ? match[1] : null;
}

function deviceFromRow(row) {
  let data;

  try {
    data = JSON.parse(row.data_json);
  } catch {
    data = null;
  }

  return {
    id: row.id,
    name: row.name,
    data,
    createdAt: row.created_at,
    lastActive: row.last_seen
  };
}

function sendError(res, status, error) {
  return res.status(status).json({ ok: false, error });
}

// -----------------------------------------------------------------------------
// Express application
// -----------------------------------------------------------------------------

const app = express();

app.disable("x-powered-by");
// Render forwards requests through one trusted proxy. Avoid `true`, which trusts all hops.
app.set("trust proxy", process.env.TRUST_PROXY === "true" ? 1 : false);

app.use(helmet());
app.use(express.json({
  limit: "32kb",
  strict: true,
  type: "application/json"
}));

const apiLimiter = rateLimit({
  windowMs: 60 * 1000,
  limit: 120,
  standardHeaders: "draft-8",
  legacyHeaders: false
});

const joinLimiter = rateLimit({
  windowMs: 60 * 1000,
  limit: 5,
  standardHeaders: "draft-8",
  legacyHeaders: false,
  message: { ok: false, error: "Too many registration attempts" }
});

const infoLimiter = rateLimit({
  windowMs: 60 * 1000,
  limit: 10,
  standardHeaders: "draft-8",
  legacyHeaders: false,
  message: { ok: false, error: "Too many information requests" }
});

app.use("/api", apiLimiter);

// -----------------------------------------------------------------------------
// GET /api/health
// -----------------------------------------------------------------------------

app.get("/api/health", (_req, res) => {
  res.json({
    ok: true,
    service: "homelab-device-api",
    timestamp: new Date().toISOString()
  });
});

// -----------------------------------------------------------------------------
// POST /api/join
// Register a device. A device-specific token is generated and returned once.
// -----------------------------------------------------------------------------

app.post("/api/join", joinLimiter, (req, res) => {
  const body = req.body ?? {};
  const { name, data, joinToken } = body;

  if (!secureEquals(joinToken, JOIN_TOKEN)) {
    return sendError(res, 401, "Invalid registration token");
  }

  if (!isValidName(name)) {
    return sendError(res, 400, "name must be a string of 1-64 characters");
  }

  if (!isObject(data)) {
    return sendError(res, 400, "data must be a JSON object");
  }

  const id = randomBytes(16).toString("hex");
  const deviceToken = randomBytes(32).toString("hex");
  const now = new Date().toISOString();

  try {
    statements.insertDevice.run({
      id,
      name: name.trim(),
      data: JSON.stringify(data),
      tokenHash: sha256(deviceToken).toString("hex"),
      createdAt: now,
      lastSeen: now
    });
  } catch (error) {
    console.error("Device registration failed:", error);
    return sendError(res, 500, "Could not register device");
  }

  return res.status(201).json({
    ok: true,
    device: {
      id,
      name: name.trim(),
      lastActive: now
    },
    deviceToken,
    message: "Store deviceToken securely. It cannot be retrieved again."
  });
});

// -----------------------------------------------------------------------------
// GET /api/list
// Public directory. Deliberately does not return private device data or tokens.
// -----------------------------------------------------------------------------

app.get("/api/list", (_req, res) => {
  const now = Date.now();

  const devices = statements.listDevices.all().map((row) => {
    const lastSeen = Date.parse(row.last_seen);
    const ageMs = Number.isFinite(lastSeen)
      ? Math.max(0, now - lastSeen)
      : null;

    return {
      id: row.id,
      name: row.name,
      lastActive: row.last_seen,
      online: ageMs !== null &&
        ageMs <= ONLINE_WINDOW_SECONDS * 1000
    };
  });

  return res.json({
    ok: true,
    count: devices.length,
    devices
  });
});

// -----------------------------------------------------------------------------
// POST /api/heartbeat
// Authenticated device heartbeat and optional data update.
// -----------------------------------------------------------------------------

app.post("/api/heartbeat", (req, res) => {
  const { id, data } = req.body ?? {};
  const deviceToken = getBearerToken(req);

  if (!isValidId(id)) {
    return sendError(res, 400, "A valid device id is required");
  }

  if (!deviceToken) {
    return sendError(res, 401, "A valid Bearer device token is required");
  }

  if (data !== undefined && !isObject(data)) {
    return sendError(res, 400, "data must be a JSON object when provided");
  }

  const device = statements.getDevice.get(id);

  if (!device) {
    return sendError(res, 404, "Device not found");
  }

  const suppliedHash = sha256(deviceToken);
  const storedHash = Buffer.from(device.token_hash, "hex");

  if (
    storedHash.length !== suppliedHash.length ||
    !timingSafeEqual(suppliedHash, storedHash)
  ) {
    return sendError(res, 401, "Invalid device token");
  }

  const now = new Date().toISOString();
  const nextData = data === undefined
    ? device.data_json
    : JSON.stringify(data);

  statements.updateDevice.run(nextData, now, id);

  return res.json({
    ok: true,
    id,
    lastActive: now
  });
});

// -----------------------------------------------------------------------------
// POST /api/info
// Administrator-only lookup of a device's complete stored information.
// -----------------------------------------------------------------------------

app.post("/api/info", infoLimiter, (req, res) => {
  const { id, password } = req.body ?? {};

  if (!secureEquals(password, ADMIN_PASSWORD)) {
    return sendError(res, 401, "Invalid password");
  }

  if (!isValidId(id)) {
    return sendError(res, 400, "A valid device id is required");
  }

  const device = statements.getDevice.get(id);

  if (!device) {
    return sendError(res, 404, "Device not found");
  }

  return res.json({
    ok: true,
    device: deviceFromRow(device)
  });
});

// -----------------------------------------------------------------------------
// 404 and error handling
// -----------------------------------------------------------------------------

app.use((_req, res) => {
  sendError(res, 404, "Endpoint not found");
});

app.use((error, _req, res, _next) => {
  if (error instanceof SyntaxError && "body" in error) {
    return sendError(res, 400, "Invalid JSON body");
  }

  if (error?.type === "entity.too.large") {
    return sendError(res, 413, "Request body is too large");
  }

  console.error("Unhandled request error:", error);
  return sendError(res, 500, "Internal server error");
});

// -----------------------------------------------------------------------------
// Start and graceful shutdown
// -----------------------------------------------------------------------------

const server = app.listen(PORT, HOST, () => {
  console.log("Homelab Device API started");
  console.log(`Listening on http://${HOST}:${PORT}`);
  console.log(`Database: ${DATABASE_PATH}`);
  console.log(`Online window: ${ONLINE_WINDOW_SECONDS}s`);
});

function shutdown(signal) {
  console.log(`Received ${signal}; shutting down...`);

  server.close(() => {
    db.close();
    console.log("HTTP server and database closed.");
    process.exit(0);
  });

  setTimeout(() => {
    console.error("Graceful shutdown timed out.");
    process.exit(1);
  }, 10_000).unref();
}

process.on("SIGINT", () => shutdown("SIGINT"));
process.on("SIGTERM", () => shutdown("SIGTERM"));
