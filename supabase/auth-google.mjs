// Switches on "Continue with Google" for the Studio: sets the Google OAuth client on the Supabase
// project. The Studio shows the button as soon as Supabase reports Google as on.
//
//   node --env-file=.env.local supabase/auth-google.mjs
//
// .env.local: SUPABASE_ACCESS_TOKEN, GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET. Google only lets
// people create the client in its console (console.cloud.google.com, Google Auth Platform):
//   Branding   app name "ForgeLabs App Ad Studio"; a support address that isn't a personal one
//              (it's shown to everyone who signs in); authorized domains forgelaboratory.net
//              and supabase.co
//   Audience   External, then Publish app (the basic scopes it uses need no review)
//   Clients    Create client, Web application, with
//                Authorized JavaScript origins  https://forgelaboratory.net
//                Authorized redirect URIs       https://cuijqoorjgvlyiyizgxi.supabase.co/auth/v1/callback
// Secrets are never printed.

const REF = 'cuijqoorjgvlyiyizgxi';
const { SUPABASE_ACCESS_TOKEN: token, GOOGLE_CLIENT_ID: id, GOOGLE_CLIENT_SECRET: secret } = process.env;
if (!token || !id || !secret) {
  console.error('Add SUPABASE_ACCESS_TOKEN, GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET to .env.local first.');
  process.exit(1);
}
const r = await fetch(`https://api.supabase.com/v1/projects/${REF}/config/auth`, {
  method: 'PATCH', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
  body: JSON.stringify({ external_google_enabled: true, external_google_client_id: id, external_google_secret: secret }),
});
if (!r.ok) throw new Error(`Supabase answered ${r.status}: ${(await r.text()).slice(0, 300)}`);
const c = await r.json();
console.log('Google sign-in on:', c.external_google_enabled === true);
const s = await fetch(`https://${REF}.supabase.co/auth/v1/settings`, { headers: { apikey: process.env.SUPABASE_ANON_KEY || '' } });
if (s.ok) console.log('the Studio sees Google as on:', (await s.json()).external?.google === true);
