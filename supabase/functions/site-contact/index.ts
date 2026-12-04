// ForgeLabs: the contact form, and a signed-in account's request to subscribe.
//
//   POST { email, message, page? }        from /contact/ (anyone)
//   POST { kind: "subscribe", message? }  from the Studio, signed in: the account's own email is used
//   200  { ok: true }   400 bad_email or bad_message   429 too_many
//
// Each message is stored in site_messages (site_message_add() in supabase/migrations/
// 20261127120000_site.sql, which also limits how many come from one visitor), then emailed to
// the CONTACT_TO secret (kept out of this public repo) with Reply-To set to the sender, so a reply goes
// straight to them. The email goes through Google Workspace with the SMTP_USER and SMTP_PASSWORD
// secrets (the Studio's sign-in emails use the same account); SMTP_FROM sets the From address.
// Port 465, because Supabase blocks 25 and 587, through the few lines of SMTP below (a mail library,
// denomailer, crashed the function in Supabase's runtime). Without the secrets, or if sending fails,
// the message is still stored and the sender still sees it went through.

const SUPABASE_URL = Deno.env.get("SUPABASE_URL")!;
const ANON = Deno.env.get("SUPABASE_ANON_KEY")!;
const SERVICE = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const TO = Deno.env.get("CONTACT_TO");
const ORIGINS = ["https://forgelaboratory.net", "https://www.forgelaboratory.net", "http://localhost:8080"];
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

function cors(req: Request): Record<string, string> {
  const origin = req.headers.get("origin") ?? "";
  return {
    "Access-Control-Allow-Origin": ORIGINS.includes(origin) ? origin : ORIGINS[0],
    "Access-Control-Allow-Headers": "authorization, apikey, content-type, x-client-info",
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Vary": "Origin",
  };
}

function json(req: Request, status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { ...cors(req), "Content-Type": "application/json" } });
}

function cut(s: unknown, n: number): string {
  return String(s ?? "").replace(/\r\n/g, "\n").trim().slice(0, n);
}

const service = { apikey: SERVICE, Authorization: `Bearer ${SERVICE}`, "Content-Type": "application/json" };

const enc = new TextEncoder();
function b64(s: string): string {
  let bin = "";
  for (const byte of enc.encode(s)) bin += String.fromCharCode(byte);
  return btoa(bin);
}

/* One message to Google's SMTP server over TLS: greeting, EHLO, AUTH PLAIN, the envelope, then the
   message itself, its body in base64 so no line needs escaping */
export async function smtp(user: string, pass: string, from: string, to: string, replyTo: string, subject: string, text: string) {
  const conn = await Deno.connectTls({ hostname: "smtp.gmail.com", port: 465 });
  const dec = new TextDecoder();
  let buf = "";
  // A reply is done at its first line with a space after the code ("250 OK", not "250-...")
  const reply = async (): Promise<string> => {
    for (;;) {
      const lines = buf.split("\r\n");
      const end = lines.findIndex((l, i) => i < lines.length - 1 && /^\d{3} /.test(l));
      if (end >= 0) {
        buf = lines.slice(end + 1).join("\r\n");
        return lines.slice(0, end + 1).join("\n");
      }
      const chunk = new Uint8Array(4096);
      const n = await conn.read(chunk);
      if (n === null) throw new Error("the mail server closed the connection");
      buf += dec.decode(chunk.subarray(0, n));
    }
  };
  const say = async (line: string | null, code: number) => {
    if (line !== null) await conn.write(enc.encode(line + "\r\n"));
    const r = await reply();
    if (!r.startsWith(String(code))) throw new Error(`${line === null ? "greeting" : line.split(" ")[0]}: ${r.slice(0, 160)}`);
  };
  try {
    await say(null, 220);
    await say("EHLO forgelaboratory.net", 250);
    await say(`AUTH PLAIN ${b64(`\0${user}\0${pass}`)}`, 235);
    await say(`MAIL FROM:<${from}>`, 250);
    await say(`RCPT TO:<${to}>`, 250);
    await say("DATA", 354);
    await say([
      `From: ForgeLabs site <${from}>`, `To: <${to}>`, `Reply-To: <${replyTo}>`, `Subject: =?UTF-8?B?${b64(subject)}?=`,
      `Date: ${new Date().toUTCString()}`, `Message-ID: <${crypto.randomUUID()}@forgelaboratory.net>`, "MIME-Version: 1.0",
      "Content-Type: text/plain; charset=UTF-8", "Content-Transfer-Encoding: base64", "",
      ...(b64(text).match(/.{1,76}/g) ?? []), ".",
    ].join("\r\n"), 250);
    await say("QUIT", 221).catch(() => {});
  } finally {
    try { conn.close(); } catch { /* already closed */ }
  }
}

async function send(subject: string, text: string, replyTo: string): Promise<boolean> {
  const user = Deno.env.get("SMTP_USER"), pass = (Deno.env.get("SMTP_PASSWORD") ?? "").replace(/\s+/g, "");
  if (!user || !pass || !TO) return false;
  try {
    await smtp(user, pass, Deno.env.get("SMTP_FROM") ?? user, TO, replyTo, subject, text);
    return true;
  } catch (e) {
    console.error("sending failed:", (e as Error).message);
    return false;
  }
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors(req) });
  if (req.method !== "POST") return json(req, 405, { error: "method_not_allowed" });
  let body: Record<string, unknown>;
  try {
    body = await req.json();
  } catch {
    return json(req, 400, { error: "bad_json" });
  }

  // A signed-in account (not just the site's public key): its own, confirmed email
  const who = await fetch(`${SUPABASE_URL}/auth/v1/user`, { headers: { apikey: ANON, Authorization: req.headers.get("authorization") ?? "" } });
  const user = who.ok ? await who.json() : null;
  const kind = body.kind === "subscribe" && user?.id ? "subscribe" : "contact";
  const email = cut(user?.email ?? body.email, 254).toLowerCase();
  const message = cut(body.message, 4000);
  if (!EMAIL.test(email)) return json(req, 400, { error: "bad_email" });
  if (kind === "contact" && message.length < 2) return json(req, 400, { error: "bad_message" });

  const r = await fetch(`${SUPABASE_URL}/rest/v1/rpc/site_message_add`, {
    method: "POST", headers: service,
    body: JSON.stringify({
      p_ip: (req.headers.get("x-forwarded-for") ?? "").split(",")[0].trim(), p_ua: req.headers.get("user-agent") ?? "",
      p_kind: kind, p_email: email, p_account: user?.id ?? null, p_page: cut(body.page, 200), p_message: message,
    }),
  });
  const id = r.ok ? await r.json() : null;
  if (!r.ok) console.error("site_message_add", r.status, (await r.text()).slice(0, 200));
  if (!id) return json(req, 429, { error: "too_many" });

  const subject = kind === "subscribe" ? `Subscription request from ${email}` : `Message from ${email}`;
  const text = kind === "subscribe"
    ? `${email} asked to pay from the Studio's plans page (account ${user.id}), before online payment was switched on.\n\n` +
      `To turn it on once they've paid, run in the SQL editor:\n` +
      `  update studio_accounts set subscribed_until = now() + interval '1 month' where id = '${user.id}';\n` +
      (message ? `\nTheir note:\n${message}\n` : "")
    : `${message}\n\n-- \nSent from ${cut(body.page, 200) || "the contact form"} on forgelaboratory.net. Reply to answer ${email}.\n`;
  if (await send(subject, text, email)) {
    await fetch(`${SUPABASE_URL}/rest/v1/site_messages?id=eq.${id}`, { method: "PATCH", headers: service, body: JSON.stringify({ emailed: true }) })
      .catch(() => {});
  }
  return json(req, 200, { ok: true });
});
