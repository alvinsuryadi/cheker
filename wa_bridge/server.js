const http = require("http");
const fs = require("fs");
const path = require("path");
const pino = require("pino");
const QRCode = require("qrcode");
const qrcodeTerminal = require("qrcode-terminal");
const {
  default: makeWASocket,
  useMultiFileAuthState,
  DisconnectReason,
  fetchLatestBaileysVersion,
} = require("@whiskeysockets/baileys");

const PORT = parseInt(process.env.WA_BRIDGE_PORT || "8765", 10);
const HOST = process.env.WA_BRIDGE_HOST || "127.0.0.1";
const AUTH_DIR = path.join(__dirname, "auth_info");

let sock = null;
let connectionState = "starting"; // starting | qr | pairing | connecting | open | closed
let currentQrText = null;
let currentQrDataUrl = null;
let currentPairingCode = null;
let currentPairingPhone = null;
let pendingPairingPhone = normalizePhone(process.env.WA_PAIR_PHONE || getArgValue("--pair") || "");
let connectedUser = null;
let reconnectTimer = null;

function getArgValue(flag) {
  const idx = process.argv.indexOf(flag);
  if (idx !== -1 && process.argv[idx + 1]) {
    return process.argv[idx + 1];
  }
  return "";
}

function normalizePhone(input) {
  let digits = String(input || "").replace(/\D/g, "");
  if (!digits) return "";
  if (digits.startsWith("0")) {
    digits = "62" + digits.slice(1);
  }
  return digits;
}

function formatPairingCode(code) {
  const clean = String(code || "").trim().toUpperCase();
  if (clean.length === 8) {
    return `${clean.slice(0, 4)}-${clean.slice(4)}`;
  }
  return clean;
}

async function triggerPairing(phone) {
  const normalized = normalizePhone(phone);
  if (!normalized || normalized.length < 8) {
    throw new Error("Nomor HP tidak valid. Contoh: 6281234567890 atau 081234567890.");
  }
  if (!sock) {
    throw new Error("Socket WhatsApp belum siap. Coba lagi beberapa detik.");
  }
  if (sock.authState?.creds?.registered) {
    throw new Error("Perangkat sudah terdaftar/terhubung.");
  }
  const rawCode = await sock.requestPairingCode(normalized);
  currentPairingPhone = normalized;
  currentPairingCode = formatPairingCode(rawCode);
  connectionState = "pairing";
  console.log(`\n[WA Bridge] Kode Pairing untuk ${normalized}: ${currentPairingCode}`);
  console.log("[WA Bridge] Masukkan di WhatsApp HP > Perangkat Tertaut > Tautkan Perangkat > Tautkan dengan nomor telepon.\n");
  return { phone: normalized, pairingCode: currentPairingCode, rawCode };
}

function extractInviteCode(input) {
  if (!input || typeof input !== "string") return null;
  const trimmed = input.trim();
  const match = trimmed.match(/chat\.whatsapp\.com\/([A-Za-z0-9_-]+)/i);
  if (match) return match[1];
  if (/^[A-Za-z0-9_-]{10,40}$/.test(trimmed)) return trimmed;
  return null;
}

async function startSocket() {
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }

  fs.mkdirSync(AUTH_DIR, { recursive: true });
  const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR);

  let version;
  try {
    const v = await fetchLatestBaileysVersion();
    version = v.version;
  } catch {
    version = undefined;
  }

  connectionState = "connecting";
  sock = makeWASocket({
    version,
    auth: state,
    logger: pino({ level: "silent" }),
    printQRInTerminal: false,
    browser: ["WA Link Checker", "Chrome", "120.0.0"],
    syncFullHistory: false,
  });

  sock.ev.on("creds.update", saveCreds);

  sock.ev.on("connection.update", async (update) => {
    const { connection, lastDisconnect, qr } = update;

    if (qr) {
      if (pendingPairingPhone && !sock.authState?.creds?.registered && !currentPairingCode) {
        triggerPairing(pendingPairingPhone).catch((err) => {
          console.error("[WA Bridge] Gagal meminta kode pairing:", err.message);
        });
      } else if (!currentPairingCode) {
        connectionState = "qr";
        currentQrText = qr;
        try {
          currentQrDataUrl = await QRCode.toDataURL(qr, { width: 320, margin: 2 });
        } catch {
          currentQrDataUrl = null;
        }
        console.log("\n[WA Bridge] Scan QR Code berikut dengan WhatsApp di HP Anda (atau pakai Pairing Code via /pair):");
        qrcodeTerminal.generate(qr, { small: true });
      }
    }

    if (connection === "open") {
      connectionState = "open";
      currentQrText = null;
      currentQrDataUrl = null;
      currentPairingCode = null;
      currentPairingPhone = null;
      pendingPairingPhone = "";
      connectedUser = sock.user ? { id: sock.user.id, name: sock.user.name || "" } : null;
      console.log("[WA Bridge] Terhubung ke WhatsApp Web:", connectedUser?.id || "unknown");
    } else if (connection === "close") {
      connectedUser = null;
      const statusCode = lastDisconnect?.error?.output?.statusCode;
      const loggedOut = statusCode === DisconnectReason.loggedOut;
      console.log(`[WA Bridge] Koneksi terputus (code=${statusCode || "unknown"}).`);

      if (loggedOut) {
        connectionState = "closed";
        currentQrText = null;
        currentQrDataUrl = null;
        currentPairingCode = null;
        currentPairingPhone = null;
        fs.rmSync(AUTH_DIR, { recursive: true, force: true });
        console.log("[WA Bridge] Sesi logout. Membuat sesi baru...");
        reconnectTimer = setTimeout(startSocket, 1500);
      } else {
        connectionState = "connecting";
        reconnectTimer = setTimeout(startSocket, 3000);
      }
    }
  });
}

function readJsonBody(req) {
  return new Promise((resolve, reject) => {
    let data = "";
    req.on("data", (chunk) => {
      data += chunk;
      if (data.length > 1024 * 64) {
        reject(new Error("Payload too large"));
      }
    });
    req.on("end", () => {
      try {
        resolve(data ? JSON.parse(data) : {});
      } catch (err) {
        reject(err);
      }
    });
    req.on("error", reject);
  });
}

function sendJson(res, statusCode, payload) {
  const body = JSON.stringify(payload);
  res.writeHead(statusCode, {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Length": Buffer.byteLength(body),
  });
  res.end(body);
}

const server = http.createServer(async (req, res) => {
  if (req.method === "GET" && req.url === "/status") {
    return sendJson(res, 200, {
      connected: connectionState === "open",
      status: connectionState,
      qrText: currentQrText,
      qrDataUrl: currentQrDataUrl,
      pairingCode: currentPairingCode,
      pairingPhone: currentPairingPhone,
      user: connectedUser,
    });
  }

  if (req.method === "POST" && req.url === "/pair") {
    try {
      if (connectionState === "open") {
        return sendJson(res, 200, { ok: true, alreadyConnected: true, user: connectedUser });
      }
      const body = await readJsonBody(req);
      const result = await triggerPairing(body.phone || "");
      return sendJson(res, 200, { ok: true, ...result });
    } catch (err) {
      return sendJson(res, 400, { ok: false, error: String(err?.message || err) });
    }
  }

  if (req.method === "POST" && req.url === "/check") {
    try {
      const body = await readJsonBody(req);
      const code = extractInviteCode(body.code || body.link || "");
      if (!code) {
        return sendJson(res, 400, {
          valid: false,
          status: "INVALID_FORMAT",
          group_name: "",
          members: null,
          note: "Format kode/link undangan WhatsApp tidak valid.",
        });
      }

      if (connectionState !== "open" || !sock) {
        return sendJson(res, 503, {
          valid: null,
          status: "NOT_CONNECTED",
          group_name: "",
          members: null,
          note: "WhatsApp Web belum terhubung. Scan QR terlebih dahulu.",
        });
      }

      try {
        const info = await sock.groupGetInviteInfo(code);
        const members = typeof info.size === "number" ? info.size : null;
        return sendJson(res, 200, {
          valid: true,
          status: "REACHABLE",
          group_name: info.subject || "",
          members,
          note: "Data grup berhasil diambil dari WhatsApp Web.",
        });
      } catch (err) {
        const msg = String(err?.message || err || "").toLowerCase();
        const codeNum = err?.output?.statusCode || err?.data || null;

        if (
          codeNum === 404 ||
          codeNum === 410 ||
          codeNum === 401 ||
          msg.includes("not-authorized") ||
          msg.includes("item-not-found") ||
          msg.includes("gone") ||
          msg.includes("bad-request")
        ) {
          return sendJson(res, 200, {
            valid: false,
            status: "DEAD",
            group_name: "",
            members: null,
            note: "Link mati: kedaluwarsa, tidak valid, atau sudah direset.",
          });
        }

        if (codeNum === 429 || msg.includes("over-limit") || msg.includes("rate")) {
          return sendJson(res, 200, {
            valid: null,
            status: "RATE_LIMITED",
            group_name: "",
            members: null,
            note: "Terkena batas permintaan WhatsApp (rate limit); perlambat jeda.",
          });
        }

        return sendJson(res, 200, {
          valid: null,
          status: "CHECK_FAILED",
          group_name: "",
          members: null,
          note: `Gagal memeriksa via WhatsApp Web: ${String(err?.message || err).slice(0, 140)}`,
        });
      }
    } catch (err) {
      return sendJson(res, 400, { error: String(err?.message || err) });
    }
  }

  if (req.method === "POST" && req.url === "/logout") {
    try {
      if (sock) {
        await sock.logout().catch(() => {});
      }
    } finally {
      fs.rmSync(AUTH_DIR, { recursive: true, force: true });
      connectedUser = null;
      connectionState = "closed";
      startSocket();
    }
    return sendJson(res, 200, { ok: true, message: "Sesi dihapus, membuat QR baru." });
  }

  sendJson(res, 404, { error: "Not found" });
});

server.listen(PORT, HOST, () => {
  console.log(`[WA Bridge] Berjalan di http://${HOST}:${PORT}`);
  startSocket().catch((err) => {
    console.error("[WA Bridge] Gagal memulai socket:", err);
  });
});
