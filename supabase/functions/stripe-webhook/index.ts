// ForgeLabs App Ad Studio: Stripe's webhook. It turns Stripe's events into what the Studio checks.
//
//   checkout.session.completed (or async_payment_succeeded, for slower ways to pay)
//     a subscription   links the Stripe customer and subscription to the account
//     one pack         studio_pack_paid(): the sample it was bought for is unlocked, or the account
//                      gets a pack to spend; each Checkout session counts once
//   customer.subscription.created, updated
//                    subscribed_until: the end of the paid period, plus a day while Stripe takes the
//                    next payment; plan_packs: 5 or 10, from the price (switching plans changes it)
//   customer.subscription.deleted   ends it now
//
// A subscription that's past due keeps what was paid for while Stripe retries the card. Only events
// for the Studio's own sessions and subscriptions (metadata app = forgelabs-studio) are used, in
// case the Stripe account sells other things too. Stripe signs every event with
// STRIPE_WEBHOOK_SECRET (the Stripe-Signature header), checked here, so the function takes no
// Supabase sign-in (verify_jwt = false in supabase/config.toml). supabase/stripe-setup.mjs makes
// the endpoint and stores the secret.

const SUPABASE_URL = Deno.env.get("SUPABASE_URL")!;
const SERVICE = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const SECRET = Deno.env.get("STRIPE_WEBHOOK_SECRET") ?? "";
const KEY = Deno.env.get("STRIPE_SECRET_KEY") ?? "";
const APP = "forgelabs-studio";
const GRACE_S = 24 * 3600;
const PACKS: Record<string, number> = { studio_monthly_30: 5, studio_monthly_49: 10 };  // by the price's lookup key
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const service = { apikey: SERVICE, Authorization: `Bearer ${SERVICE}`, "Content-Type": "application/json" };

type Price = { lookup_key?: string; metadata?: Record<string, string> };
type Subscription = {
  id: string; customer: string; status: string; metadata?: Record<string, string>;
  current_period_end?: number; items?: { data?: { current_period_end?: number; price?: Price }[] };
};

/* Stripe's scheme: HMAC-SHA256 of "timestamp.body", any v1 signature matching, within five minutes */
async function verify(body: string, header: string): Promise<boolean> {
  let t = "";
  const sigs: string[] = [];
  for (const part of header.split(",")) {
    const [k, v] = part.split("=");
    if (k === "t") t = v;
    if (k === "v1" && v) sigs.push(v);
  }
  if (!SECRET || !t || !sigs.length || Math.abs(Date.now() / 1000 - Number(t)) > 300) return false;
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(SECRET), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const mac = new Uint8Array(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(`${t}.${body}`)));
  const hex = Array.from(mac, (b) => b.toString(16).padStart(2, "0")).join("");
  return sigs.some((s) => s.length === hex.length && [...s].reduce((d, c, i) => d | (c.charCodeAt(0) ^ hex.charCodeAt(i)), 0) === 0);
}

async function update(where: string, fields: Record<string, unknown>) {
  const r = await fetch(`${SUPABASE_URL}/rest/v1/studio_accounts?${where}`, { method: "PATCH", headers: service, body: JSON.stringify(fields) });
  if (!r.ok) throw new Error(`studio_accounts: ${r.status} ${(await r.text()).slice(0, 200)}`);
}

/* The period end moved from the subscription to its items in Stripe's 2025 API; either works */
function periodEnd(sub: Subscription): number | null {
  return sub.current_period_end ?? sub.items?.data?.[0]?.current_period_end ?? null;
}

async function apply(sub: Subscription) {
  if (sub.metadata?.app !== APP) return;
  const uid = sub.metadata?.user_id ?? "";
  const where = UUID.test(uid) ? `id=eq.${uid}` : `stripe_customer=eq.${encodeURIComponent(sub.customer)}`;
  const fields: Record<string, unknown> = { stripe_customer: sub.customer, stripe_subscription: sub.id };
  const price = sub.items?.data?.[0]?.price;
  const packs = PACKS[price?.lookup_key ?? ""] ?? Number(price?.metadata?.packs);
  if (packs > 0) fields.plan_packs = packs;
  if (sub.status === "active" || sub.status === "trialing") {
    const end = periodEnd(sub);
    if (end) fields.subscribed_until = new Date((end + GRACE_S) * 1000).toISOString();
  } else if (["canceled", "unpaid", "incomplete_expired"].includes(sub.status)) {
    fields.subscribed_until = new Date().toISOString();
  }
  await update(where, fields);
}

async function paid(o: Record<string, any>) {
  const uid = o.client_reference_id ?? "";
  if (o.metadata?.app !== APP || !UUID.test(uid)) return;
  if (o.mode === "subscription") {
    await update(`id=eq.${uid}`, { stripe_customer: o.customer, stripe_subscription: o.subscription });
    // The subscription's own event usually comes too, but this doesn't wait for it
    if (KEY && o.subscription) {
      const r = await fetch(`https://api.stripe.com/v1/subscriptions/${o.subscription}`, { headers: { Authorization: `Bearer ${KEY}` } });
      if (r.ok) {
        const sub = await r.json();
        await apply({ ...sub, metadata: { ...sub.metadata, app: APP, user_id: uid } });
      }
    }
  } else if (o.mode === "payment" && o.payment_status === "paid") {
    const batch = UUID.test(o.metadata?.batch ?? "") ? o.metadata.batch : null;
    const r = await fetch(`${SUPABASE_URL}/rest/v1/rpc/studio_pack_paid`, {
      method: "POST", headers: service,
      body: JSON.stringify({ p_session: o.id, p_account: uid, p_batch: batch, p_amount: o.amount_total ?? null }),
    });
    if (!r.ok) throw new Error(`studio_pack_paid: ${r.status} ${(await r.text()).slice(0, 200)}`);
    if (o.customer) await update(`id=eq.${uid}&stripe_customer=is.null`, { stripe_customer: o.customer });
  }
}

Deno.serve(async (req) => {
  if (req.method !== "POST") return new Response("method not allowed", { status: 405 });
  const body = await req.text();
  if (!(await verify(body, req.headers.get("stripe-signature") ?? ""))) return new Response("bad signature", { status: 400 });
  const event = JSON.parse(body);
  const o = event.data?.object ?? {};
  try {
    if (event.type === "checkout.session.completed" || event.type === "checkout.session.async_payment_succeeded") {
      await paid(o);
    } else if (event.type === "customer.subscription.deleted") {
      await apply({ ...o, status: "canceled" });
    } else if (event.type === "customer.subscription.created" || event.type === "customer.subscription.updated") {
      await apply(o);
    }
    return new Response(JSON.stringify({ received: true }), { headers: { "Content-Type": "application/json" } });
  } catch (e) {
    // A 500 makes Stripe send the event again later
    console.error("stripe-webhook", event.type, (e as Error).message);
    return new Response("failed", { status: 500 });
  }
});
