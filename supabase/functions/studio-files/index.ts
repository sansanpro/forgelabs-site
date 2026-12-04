// ForgeLabs App Ad Studio: the clean files of a sample, for an account with a subscription, or for a
// sample bought clean with one pack (studio_batches.unlocked).
//
//   POST { batch }   a sample the caller made (its videos and images are watermarked)
//   200  { links: { "videos/h1-pain.mp4": url, ..., "<name>-ad-pack.zip": url }, zip }
//        each link signed for an hour; zip is the clean zip's path in links
//   403  not_subscribed (and not bought)     404  not_found (not the caller's, or not a sample)
//
// The worker keeps a sample's clean files in the studio-clean bucket, which has no storage
// policies, so only the service role used here can read them (supabase/migrations/
// 20261108120000_studio.sql). Subscribing is studio_accounts.subscribed_until, set by the owner.

const SUPABASE_URL = Deno.env.get("SUPABASE_URL")!;
const ANON = Deno.env.get("SUPABASE_ANON_KEY")!;
const SERVICE = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const ORIGINS = ["https://forgelaboratory.net", "https://www.forgelaboratory.net", "http://localhost:8080"];
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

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

const service = { apikey: SERVICE, Authorization: `Bearer ${SERVICE}`, "Content-Type": "application/json" };

async function row(table: string, query: string): Promise<Record<string, unknown> | null> {
  const r = await fetch(`${SUPABASE_URL}/rest/v1/${table}?${query}`, { headers: service });
  if (!r.ok) throw new Error(`${table}: ${r.status}`);
  return (await r.json())[0] ?? null;
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors(req) });
  if (req.method !== "POST") return json(req, 405, { error: "method_not_allowed" });
  const auth = req.headers.get("authorization") ?? "";
  const who = await fetch(`${SUPABASE_URL}/auth/v1/user`, { headers: { apikey: ANON, Authorization: auth } });
  const user = who.ok ? await who.json() : null;
  if (!user?.id) return json(req, 401, { error: "not_signed_in" });

  let body: Record<string, unknown>;
  try {
    body = await req.json();
  } catch {
    return json(req, 400, { error: "bad_json" });
  }
  const batch = String(body.batch ?? "");
  if (!UUID.test(batch)) return json(req, 404, { error: "not_found" });

  try {
    const a = await row("studio_accounts", `id=eq.${user.id}&select=is_admin,subscribed_until`);
    const paid = !!a && (a.is_admin === true || (typeof a.subscribed_until === "string" && Date.parse(a.subscribed_until) > Date.now()));
    const b = await row("studio_batches", `id=eq.${batch}&owner=eq.${user.id}&select=result,unlocked`);
    if (!paid && b?.unlocked !== true) return json(req, 403, { error: "not_subscribed" });
    const clean = (b?.result as Record<string, unknown> | null)?.clean as { base?: string; files?: string[]; zip?: string } | undefined;
    // The worker wrote these paths, but they're still checked to sit in the owner's own folder
    if (!clean?.base || !String(clean.base).startsWith(`${user.id}/`) || !Array.isArray(clean.files)) {
      return json(req, 404, { error: "not_found" });
    }
    const files = clean.files.filter((f) => typeof f === "string" && !f.includes("..")).slice(0, 100);
    const r = await fetch(`${SUPABASE_URL}/storage/v1/object/sign/studio-clean`, {
      method: "POST", headers: service, body: JSON.stringify({ expiresIn: 3600, paths: files.map((f) => `${clean.base}/${f}`) }),
    });
    if (!r.ok) throw new Error(`sign: ${r.status} ${(await r.text()).slice(0, 200)}`);
    const links: Record<string, string> = {};
    for (const x of await r.json()) {
      if (x.signedURL) links[String(x.path).slice(String(clean.base).length + 1)] = `${SUPABASE_URL}/storage/v1${x.signedURL}`;
    }
    return json(req, 200, { links, zip: clean.zip ?? null });
  } catch (e) {
    console.error("studio-files", (e as Error).message);
    return json(req, 500, { error: "files_failed" });
  }
});
