/**
 * Cloudflare Email Worker: recibe los correos que llegan a u-<token>@TU_DOMINIO_DE_CORREO
 * (reenviados desde Gmail por el usuario) y los envía firmados a Osfin.
 *
 * Variables del Worker (Settings → Variables):
 *   OSFIN_URL       https://tu-dominio/webhooks/correo/
 *   OSFIN_SECRET    el mismo valor que INBOUND_EMAIL_SECRET en el .env del servidor (secreto)
 *
 * Email Routing → Routing rules → Catch-all → "Send to a Worker" → este Worker.
 */
const MAX_TEXT = 20000;

function decodeQuotedPrintable(s) {
  return s.replace(/=\r?\n/g, "").replace(/=([0-9A-F]{2})/gi, (_, h) => String.fromCharCode(parseInt(h, 16)));
}

function stripHtml(html) {
  return html
    .replace(/<style[\s\S]*?<\/style>/gi, " ")
    .replace(/<script[\s\S]*?<\/script>/gi, " ")
    .replace(/<br\s*\/?>|<\/p>|<\/tr>|<\/div>/gi, "\n")
    .replace(/<[^>]+>/g, " ")
    .replace(/&nbsp;/g, " ").replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">")
    .replace(/[ \t]+/g, " ")
    .replace(/\n\s+/g, "\n")
    .trim();
}

function decodePart(body, encoding) {
  const enc = (encoding || "").toLowerCase();
  if (enc.includes("base64")) {
    try {
      const bin = atob(body.replace(/\s+/g, ""));
      return new TextDecoder("utf-8").decode(Uint8Array.from(bin, (c) => c.charCodeAt(0)));
    } catch (e) { return body; }
  }
  if (enc.includes("quoted-printable")) {
    const raw = decodeQuotedPrintable(body);
    try { return new TextDecoder("utf-8").decode(Uint8Array.from(raw, (c) => c.charCodeAt(0))); } catch (e) { return raw; }
  }
  return body;
}

/** Extrae el texto legible de un correo MIME (prefiere text/plain, si no, text/html sin etiquetas). */
function extractText(raw) {
  const plain = [], html = [];
  const walk = (chunk) => {
    const split = chunk.search(/\r?\n\r?\n/);
    if (split < 0) return;
    const headers = chunk.slice(0, split);
    const body = chunk.slice(split).replace(/^\r?\n\r?\n/, "");
    const ctype = (headers.match(/content-type:\s*([^;\r\n]+)/i) || [])[1] || "text/plain";
    const enc = (headers.match(/content-transfer-encoding:\s*([^\r\n]+)/i) || [])[1];
    const boundary = (headers.match(/boundary="?([^";\r\n]+)"?/i) || [])[1];
    if (/multipart\//i.test(ctype) && boundary) {
      body.split("--" + boundary).slice(1).forEach((p) => { if (!p.startsWith("--")) walk(p.replace(/^\r?\n/, "")); });
    } else if (/text\/plain/i.test(ctype)) {
      plain.push(decodePart(body, enc));
    } else if (/text\/html/i.test(ctype)) {
      html.push(stripHtml(decodePart(body, enc)));
    }
  };
  walk(raw);
  return (plain.join("\n").trim() || html.join("\n").trim()).slice(0, MAX_TEXT);
}

async function hmacHex(secret, data) {
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(secret), { name: "HMAC", hash: "SHA-256" },
    false, ["sign"]);
  const sig = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(data));
  return [...new Uint8Array(sig)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export default {
  async email(message, env) {
    const raw = await new Response(message.raw).text();
    const payload = JSON.stringify({
      to: message.to,
      from: message.from,
      subject: message.headers.get("subject") || "",
      message_id: message.headers.get("message-id") || "",
      text: extractText(raw),
    });
    const res = await fetch(env.OSFIN_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Osfin-Signature": await hmacHex(env.OSFIN_SECRET, payload) },
      body: payload,
    });
    if (res.status >= 500) {
      // Cloudflare reintentará más tarde
      throw new Error("Osfin respondió " + res.status);
    }
  },
};
