// supabase/functions/stripe-webhook against signed events, run in Node with a stand-in for Deno and
// for Supabase: a correctly signed event is used, a wrong signature or an old timestamp is refused,
// subscriptions set subscribed_until and plan_packs, one-pack payments go to studio_pack_paid, and
// events that aren't the Studio's are left alone.
//
//   node tests/stripe-webhook.mjs
import { createHmac } from 'node:crypto';
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const SECRET = 'whsec_test', USER = '6f1f7c1e-0000-4000-8000-000000000001', BATCH = '7a2b8c3d-0000-4000-8000-000000000002';
const env = { SUPABASE_URL: 'https://sb.test', SUPABASE_SERVICE_ROLE_KEY: 'service', STRIPE_WEBHOOK_SECRET: SECRET, STRIPE_SECRET_KEY: 'sk_test_x' };
let handler;
globalThis.Deno = { env: { get: (k) => env[k] }, serve: (h) => { handler = h; } };
const patches = [], packs = [];
globalThis.fetch = async (url, opts = {}) => {
  url = String(url);
  if (url.startsWith('https://sb.test/rest/v1/studio_accounts')) {
    patches.push({ where: url.split('?')[1], fields: JSON.parse(opts.body) });
    return new Response(null, { status: 204 });
  }
  if (url === 'https://sb.test/rest/v1/rpc/studio_pack_paid') {
    const args = JSON.parse(opts.body);
    const fresh = !packs.some((p) => p.p_session === args.p_session);
    packs.push(args);
    return Response.json(fresh);
  }
  if (url.startsWith('https://api.stripe.com/v1/subscriptions/')) {
    return Response.json({ id: 'sub_1', customer: 'cus_1', status: 'active', metadata: { app: 'forgelabs-studio', user_id: USER },
      items: { data: [{ current_period_end: 2000000000, price: { lookup_key: 'studio_monthly_30' } }] } });
  }
  throw new Error('unexpected fetch ' + url);
};
// The function is TypeScript with only type annotations, which Node strips
const dir = mkdtempSync(join(tmpdir(), 'hook-'));
writeFileSync(join(dir, 'index.ts'), readFileSync(join(ROOT, 'supabase/functions/stripe-webhook/index.ts')));
await import(pathToFileURL(join(dir, 'index.ts')).href);

const errors = [];
const check = (ok, what) => { console.log((ok ? 'ok   ' : 'FAIL ') + what); if (!ok) errors.push(what); };
const send = (event, { secret = SECRET, t = Math.floor(Date.now() / 1000) } = {}) => {
  const body = JSON.stringify(event);
  const sig = createHmac('sha256', secret).update(`${t}.${body}`).digest('hex');
  return handler(new Request('https://hook.test', { method: 'POST', body, headers: { 'stripe-signature': `t=${t},v1=${sig}` } }));
};
const APP = { app: 'forgelabs-studio' };
const sub = (status, extra = {}) => ({ id: 'sub_1', customer: 'cus_1', status, metadata: { ...APP, user_id: USER },
  items: { data: [{ current_period_end: 2000000000, price: { lookup_key: 'studio_monthly_49' } }] }, ...extra });
const until = (end) => new Date((end + 86400) * 1000).toISOString();
const reset = () => { patches.length = 0; };

let r = await send({ type: 'customer.subscription.updated', data: { object: sub('active') } }, { secret: 'whsec_wrong' });
check(r.status === 400 && !patches.length, 'a wrong signature is refused');
r = await send({ type: 'customer.subscription.updated', data: { object: sub('active') } }, { t: Math.floor(Date.now() / 1000) - 600 });
check(r.status === 400 && !patches.length, 'a ten-minute-old event is refused');

r = await send({ type: 'checkout.session.completed', data: { object: { mode: 'subscription', client_reference_id: USER, customer: 'cus_1', subscription: 'sub_1', metadata: APP } } });
check(r.status === 200 && patches[0].where === `id=eq.${USER}` && patches[0].fields.stripe_customer === 'cus_1', 'a subscription checkout links the Stripe customer to the account');
check(patches[1]?.fields.subscribed_until === until(2000000000) && patches[1].fields.plan_packs === 5, 'Starter: paid to the period end, plus a day, with 5 packs');

reset();
await send({ type: 'customer.subscription.updated', data: { object: sub('active', { items: { data: [{ price: { lookup_key: 'studio_monthly_49' } }] }, current_period_end: 2100000000 }) } });
check(patches[0].fields.subscribed_until === until(2100000000) && patches[0].fields.plan_packs === 10, 'switching to Pro, or renewing: 10 packs, to the new period end');
reset();
await send({ type: 'customer.subscription.updated', data: { object: sub('past_due') } });
check(patches[0].fields.subscribed_until === undefined, 'past due keeps what was paid for while Stripe retries');
reset();
await send({ type: 'customer.subscription.deleted', data: { object: sub('active') } });
check(Math.abs(Date.parse(patches[0].fields.subscribed_until) - Date.now()) < 5000, 'a cancelled subscription ends now');
reset();
await send({ type: 'customer.subscription.updated', data: { object: sub('active', { metadata: APP }) } });
check(patches[0]?.where === 'stripe_customer=eq.cus_1', 'without the account id it finds the account by its Stripe customer');

reset();
const session = (id, extra = {}) => ({ id, mode: 'payment', payment_status: 'paid', client_reference_id: USER, customer: 'cus_1', amount_total: 1500, metadata: { ...APP, ...extra } });
r = await send({ type: 'checkout.session.completed', data: { object: session('cs_1', { batch: BATCH }) } });
check(r.status === 200 && packs.length === 1 && packs[0].p_batch === BATCH && packs[0].p_session === 'cs_1' && packs[0].p_amount === 1500,
  'one pack bought for a sample goes to studio_pack_paid with that sample');
check(patches[0]?.where === `id=eq.${USER}&stripe_customer=is.null`, 'it keeps the Stripe customer, if the account had none');
await send({ type: 'checkout.session.completed', data: { object: session('cs_2') } });
check(packs[1]?.p_batch === null, 'one pack bought on its own is a pack to spend');
await send({ type: 'checkout.session.completed', data: { object: { ...session('cs_3'), payment_status: 'unpaid' } } });
check(packs.length === 2, 'an unpaid session (a slower way to pay) waits for its async_payment_succeeded event');
await send({ type: 'checkout.session.async_payment_succeeded', data: { object: session('cs_3') } });
check(packs.length === 3 && packs[2].p_session === 'cs_3', '... which then counts');

reset();
const before = packs.length;
await send({ type: 'checkout.session.completed', data: { object: { ...session('cs_other'), metadata: {} } } });
await send({ type: 'customer.subscription.updated', data: { object: sub('active', { metadata: { user_id: USER } }) } });
check(packs.length === before && !patches.length, "another product's checkout or subscription is left alone");

console.log(errors.length ? `\n${errors.length} problem(s)` : '\nall passed');
process.exit(errors.length ? 1 : 0);
