// ForgeLabs App Ad Studio: paying through Stripe.
//
//   POST { action: "checkout", plan: "pack", batch? }  200 { url }  one pack, $15; with batch, it gets
//                                                       that sample's clean files
//   POST { action: "checkout", plan: "starter" | "pro" }  200 { url }  a subscription: $30 a month for
//                                                       5 packs, or $49 for 10
//   POST { action: "portal" }                          200 { url }  Stripe's billing page: card,
//                                                       invoices, switching plan, cancelling
//   503 billing_unavailable until Stripe is set up   409 already_subscribed   404 not_found, no_customer
//
// The prices are found by their lookup keys, which supabase/stripe-setup.mjs gives them. Checkout
// carries the account's id, and stripe-webhook does the rest once Stripe says it's paid.

const SUPABASE_URL = Deno.env.get("SUPABASE_URL")!;
const ANON = Deno.env.get("SUPABASE_ANON_KEY")!;
const SERVICE = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const KEY = Deno.env.get("STRIPE_SECRET_KEY") ?? "";
const PORTAL = Deno.env.get("STRIPE_PORTAL_CONFIG") ?? "";
const ORIGINS = ["https://forgelaboratory.net", "https://www.forgelaboratory.net", "http://localhost:8080"];
const APP = "forgelabs-studio";  // on every session and subscription, so stripe-webhook knows its own
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const PLANS: Record<string, { lookup: string; mode: "payment" | "subscription" }> = {
  pack: { lookup: "studio_pack_15", mode: "payment" },
  starter: { lookup: "studio_monthly_30", mode: "subscription" },
  pro: { lookup: "studio_monthly_49", mode: "subscription" },
};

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

async function stripe(path: string, params?: Record<string, string>): Promise<Record<string, any>> {
  const r = await fetch(`https://api.stripe.com/v1/${path}`, {
    method: params ? "POST" : "GET",
    headers: { Authorization: `Bearer ${KEY}`, "Content-Type": "application/x-www-form-urlencoded" },
    body: params ? new URLSearchParams(params) : undefined,
  });
  const d = await r.json();
  if (!r.ok) throw new Error(`${path}: ${r.status} ${d.error?.message ?? ""}`);
  return d;
}

/* Lookup key to price id, asked of Stripe once per running instance */
let prices: Record<string, string> | null = null;
async function priceFor(lookup: string): Promise<string | undefined> {
  if (!prices) {
    const keys = Object.values(PLANS).map((p) => `lookup_keys[]=${p.lookup}`).join("&");
    const d = await stripe(`prices?active=true&limit=10&${keys}`);
    prices = Object.fromEntries(d.data.map((p: Record<string, string>) => [p.lookup_key, p.id]));
  }
  return prices[lookup];
}

async function row(table: string, query: string): Promise<Record<string, any>> {
  const r = await fetch(`${SUPABASE_URL}/rest/v1/${table}?${query}`, { headers: { apikey: SERVICE, Authorization: `Bearer ${SERVICE}` } });
  return (r.ok ? (await r.json())[0] : null) ?? {};
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors(req) });
  if (req.method !== "POST") return json(req, 405, { error: "method_not_allowed" });
  if (!KEY) return json(req, 503, { error: "billing_unavailable" });
  const who = await fetch(`${SUPABASE_URL}/auth/v1/user`, { headers: { apikey: ANON, Authorization: req.headers.get("authorization") ?? "" } });
  const user = who.ok ? await who.json() : null;
  if (!user?.id) return json(req, 401, { error: "not_signed_in" });
  let body: Record<string, unknown>;
  try {
    body = await req.json();
  } catch {
    return json(req, 400, { error: "bad_json" });
  }

  try {
    const a = await row("studio_accounts", `id=eq.${user.id}&select=stripe_customer,stripe_subscription,subscribed_until`);
    const origin = ORIGINS.includes(req.headers.get("origin") ?? "") ? req.headers.get("origin")! : ORIGINS[0];

    if (body.action === "portal") {
      if (!a.stripe_customer) return json(req, 404, { error: "no_customer" });
      const s = await stripe("billing_portal/sessions", {
        customer: a.stripe_customer, return_url: `${origin}/app/#/subscribe`, ...(PORTAL ? { configuration: PORTAL } : {}),
      });
      return json(req, 200, { url: s.url });
    }
    const plan = PLANS[String(body.plan)];
    if (body.action !== "checkout" || !plan) return json(req, 400, { error: "unknown_action" });
    const price = await priceFor(plan.lookup);
    if (!price) return json(req, 503, { error: "billing_unavailable" });
    const params: Record<string, string> = {
      mode: plan.mode,
      "line_items[0][price]": price,
      "line_items[0][quantity]": "1",
      client_reference_id: user.id,
      "metadata[user_id]": user.id,
      "metadata[app]": APP,
      allow_promotion_codes: "true",
    };
    // Someone who has paid before keeps their Stripe customer, and with it their card and invoices
    if (a.stripe_customer) params.customer = a.stripe_customer;
    else params.customer_email = user.email;

    if (plan.mode === "payment") {
      let back = `${origin}/app/#/subscribe`;
      if (body.batch !== undefined) {
        // Only the caller's own sample, and only one whose clean files aren't theirs yet
        const b = UUID.test(String(body.batch))
          ? await row("studio_batches", `id=eq.${body.batch}&owner=eq.${user.id}&select=id,project_id,unlocked,result->clean`)
          : {};
        if (!b.id || !b.clean || b.unlocked) return json(req, 404, { error: "not_found" });
        params["metadata[batch]"] = b.id;
        back = `${origin}/app/#/app/${b.project_id}/make/${b.id}`;
      }
      if (!a.stripe_customer) params.customer_creation = "always";
      params["payment_intent_data[metadata][app]"] = APP;
      params.success_url = `${origin}/app/#/paid/${body.batch ? params["metadata[batch]"] : "pack"}`;
      params.cancel_url = back;
    } else {
      if (a.stripe_subscription && a.subscribed_until && Date.parse(a.subscribed_until) > Date.now()) {
        return json(req, 409, { error: "already_subscribed" });
      }
      params["subscription_data[metadata][user_id]"] = user.id;
      params["subscription_data[metadata][app]"] = APP;
      params.success_url = `${origin}/app/#/subscribe/done`;
      params.cancel_url = `${origin}/app/#/subscribe`;
    }
    const s = await stripe("checkout/sessions", params);
    return json(req, 200, { url: s.url });
  } catch (e) {
    console.error("studio-billing", (e as Error).message);
    return json(req, 502, { error: "billing_failed" });
  }
});
