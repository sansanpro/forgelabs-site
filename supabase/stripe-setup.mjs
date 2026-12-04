// Connects the owner's Stripe account to the Studio. Safe to run again: it finds what it made
// before instead of making it twice.
//
//   node --env-file=.env.local supabase/stripe-setup.mjs
//
// .env.local: STRIPE_SECRET_KEY or STRIPE_API_KEY (live or test; a restricted key works if it can write Products,
// Prices, Checkout Sessions, Customer portal and Webhook endpoints, and read Subscriptions) and
// SUPABASE_ACCESS_TOKEN. It makes, in Stripe:
//   - the prices, found again by their lookup keys:
//       studio_pack_15      $15 once, one pack           (product "ForgeLabs App Ad Studio pack")
//       studio_monthly_30   $30 a month, 5 packs          (product "ForgeLabs App Ad Studio Starter")
//       studio_monthly_49   $49 a month, 10 packs         (product "ForgeLabs App Ad Studio Pro")
//     Starter and Pro are separate products because Stripe's billing page only switches a
//     subscription between products, each with one price a month.
//   - the webhook to supabase/functions/stripe-webhook, for checkout and subscription events
//   - the Studio's own customer portal settings (card, invoices, switching between the two monthly
//     plans, cancelling at the end of the period), leaving any others the account has alone
// and stores STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET and STRIPE_PORTAL_CONFIG as Supabase secrets
// for studio-billing and stripe-webhook. Secrets are never printed.

const REF = 'cuijqoorjgvlyiyizgxi';
const HOOK = `https://${REF}.supabase.co/functions/v1/stripe-webhook`;
const EVENTS = ['checkout.session.completed', 'checkout.session.async_payment_succeeded',
  'customer.subscription.created', 'customer.subscription.updated', 'customer.subscription.deleted'];
const APP = 'forgelabs-studio';
const PRODUCTS = {
  pack: { name: 'ForgeLabs App Ad Studio pack', description: 'One pack of three to five video ads for your app, without the watermark.' },
  starter: { name: 'ForgeLabs App Ad Studio Starter', description: '5 packs of video ads for your app every month, without the watermark.' },
  pro: { name: 'ForgeLabs App Ad Studio Pro', description: '10 packs of video ads for your app every month, without the watermark.' },
};
const PRICES = [
  { lookup: 'studio_pack_15', product: 'pack', amount: 1500, packs: 1, nickname: 'One pack, $15' },
  { lookup: 'studio_monthly_30', product: 'starter', amount: 3000, packs: 5, interval: 'month', nickname: 'Starter, 5 packs, $30 a month' },
  { lookup: 'studio_monthly_49', product: 'pro', amount: 4900, packs: 10, interval: 'month', nickname: 'Pro, 10 packs, $49 a month' },
];
const key = (process.env.STRIPE_SECRET_KEY || process.env.STRIPE_API_KEY || '').replace(/^["']|["']$/g, '');
const token = process.env.SUPABASE_ACCESS_TOKEN;
if (!key || !token) {
  console.error('Add STRIPE_SECRET_KEY and SUPABASE_ACCESS_TOKEN to .env.local first.');
  process.exit(1);
}

/* Stripe's API takes form fields; nested ones as a[b][c], lists as a[0] */
function form(o, prefix = '', out = new URLSearchParams()) {
  for (const [k, v] of Object.entries(o)) {
    const name = prefix ? `${prefix}[${k}]` : k;
    if (v && typeof v === 'object') form(v, name, out);
    else out.append(name, String(v));
  }
  return out;
}
async function stripe(method, path, body) {
  const r = await fetch(`https://api.stripe.com/v1/${path}`, {
    method, headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/x-www-form-urlencoded' },
    body: body ? form(body) : undefined,
  });
  const d = await r.json();
  if (!r.ok) throw new Error(`Stripe ${method} ${path}: ${r.status} ${d.error?.message ?? ''}`);
  return d;
}

console.log(`Stripe account in ${key.includes('_live_') ? 'live' : 'test'} mode`);

// The products, found by their metadata
const products = {};
const existing = (await stripe('GET', 'products?limit=100&active=true')).data.filter((p) => p.metadata?.app === APP);
for (const [kind, p] of Object.entries(PRODUCTS)) {
  products[kind] = existing.find((x) => x.metadata.kind === kind) ??
    await stripe('POST', 'products', { ...p, metadata: { app: APP, kind } });
}

// The prices, found by their lookup keys. One on the wrong product (an earlier layout) is
// replaced: the new price takes over its lookup key, and the old one is archived.
const prices = {};
const found = (await stripe('GET', `prices?active=true&limit=10&${PRICES.map((p) => `lookup_keys[]=${p.lookup}`).join('&')}`)).data;
for (const p of PRICES) {
  const had = found.find((x) => x.lookup_key === p.lookup);
  if (had && had.product === products[p.product].id) prices[p.lookup] = had;
  else {
    prices[p.lookup] = await stripe('POST', 'prices', {
      product: products[p.product].id, currency: 'usd', unit_amount: p.amount, lookup_key: p.lookup, nickname: p.nickname,
      metadata: { app: APP, packs: p.packs }, ...(p.interval ? { recurring: { interval: p.interval } } : {}),
      ...(had ? { transfer_lookup_key: true } : {}),
    });
    if (had) await stripe('POST', `prices/${had.id}`, { active: false });
  }
  const x = prices[p.lookup];
  console.log(`${p.lookup}: ${x.id} ($${x.unit_amount / 100}${x.recurring ? ' a ' + x.recurring.interval : ' once'})`);
}
// Products from an earlier layout, with no prices left on them, are archived
for (const old of existing.filter((x) => !PRODUCTS[x.metadata.kind])) {
  const left = (await stripe('GET', `prices?product=${old.id}&active=true&limit=1`)).data;
  if (!left.length) { await stripe('POST', `products/${old.id}`, { active: false }); console.log('archived the old product', old.id); }
}

// The webhook: its secret is only shown when it's made, so an old one is replaced
const old = (await stripe('GET', 'webhook_endpoints?limit=100')).data.filter((w) => w.url === HOOK);
for (const w of old) await stripe('DELETE', `webhook_endpoints/${w.id}`);
const hook = await stripe('POST', 'webhook_endpoints', {
  url: HOOK, enabled_events: Object.fromEntries(EVENTS.map((e, i) => [i, e])), description: 'ForgeLabs App Ad Studio', metadata: { app: APP },
});
console.log(old.length ? 'replaced the webhook:' : 'made the webhook:', hook.id);

// The Studio's own customer portal settings
const portalSettings = {
  business_profile: { headline: 'ForgeLabs App Ad Studio' },
  features: {
    customer_update: { enabled: true, allowed_updates: { 0: 'email' } },
    invoice_history: { enabled: true },
    payment_method_update: { enabled: true },
    subscription_cancel: { enabled: true, mode: 'at_period_end' },
    subscription_update: {
      enabled: true, default_allowed_updates: { 0: 'price' }, proration_behavior: 'create_prorations',
      products: {
        0: { product: products.starter.id, prices: { 0: prices.studio_monthly_30.id } },
        1: { product: products.pro.id, prices: { 0: prices.studio_monthly_49.id } },
      },
    },
  },
  metadata: { app: APP },
};
const mine = (await stripe('GET', 'billing_portal/configurations?limit=100&active=true')).data.find((c) => c.metadata?.app === APP);
const portal = mine ? await stripe('POST', `billing_portal/configurations/${mine.id}`, portalSettings)
  : await stripe('POST', 'billing_portal/configurations', portalSettings);
console.log(mine ? 'updated the portal settings:' : 'made the portal settings:', portal.id);

// The secrets the two functions read
const r = await fetch(`https://api.supabase.com/v1/projects/${REF}/secrets`, {
  method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
  body: JSON.stringify([
    { name: 'STRIPE_SECRET_KEY', value: key },
    { name: 'STRIPE_WEBHOOK_SECRET', value: hook.secret },
    { name: 'STRIPE_PORTAL_CONFIG', value: portal.id },
  ]),
});
if (!r.ok) throw new Error(`Supabase secrets: ${r.status} ${(await r.text()).slice(0, 200)}`);
console.log('stored STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET and STRIPE_PORTAL_CONFIG as Supabase secrets');
