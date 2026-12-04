# ForgeLabs App Ad Studio

The site and product at [forgelaboratory.net](https://forgelaboratory.net): a self-serve tool that turns an app's real screens into a ready-to-test pack of vertical video ads. Anyone can paste a store link and preview the hooks without an account. With an account, the customer reviews what the Studio filled in and generates a sample pack, watermarked; a subscription gets the clean files. The pack has:
- three to five videos, each opening with a different hook, checked for false claims
- a voiceover
- captions
- 9:16 and 4:5 images
- ad copy
- a test plan

- **Product plan and decisions:** [docs/PLAN.md](docs/PLAN.md)
- **The method the product follows:** [docs/AD-PLAYBOOK.md](docs/AD-PLAYBOOK.md)
- **The case study it grew out of** (StockMatcherAI's ads): [docs/HOW-THE-ADS-ARE-MADE.md](docs/HOW-THE-ADS-ARE-MADE.md)

## How it fits together

| Part | Where | Runs on |
|---|---|---|
| Landing page, terms, privacy | `index.html`, `terms/`, `privacy/`, `assets/forge.css`, `assets/motion.*`, `assets/hero.js`, `assets/blackhole.js` | GitHub Pages (static, no build step) |
| The Studio app | `app/index.html`, `assets/studio.js`, `assets/app.css` | GitHub Pages; talks to Supabase from the browser |
| Database, sign-in, file storage | `supabase/migrations/` | The Studio's Supabase project (`cuijqoorjgvlyiyizgxi`) |
| AI hook writer (five angles) and claim check, also for visitors without an account | `supabase/functions/studio-ai/` | Supabase Edge Functions, calling Claude |
| Start from a store link (name, line, rating, icon, screenshots), also for visitors without an account | `supabase/functions/studio-store/` | Supabase Edge Functions, reading public App Store and Google Play listings |
| A sample's clean files, for a subscribed account | `supabase/functions/studio-files/` | Supabase Edge Functions, signing links to the private `studio-clean` bucket |
| The contact form (`contact/`), and subscription requests while Stripe isn't connected | `supabase/functions/site-contact/` | Supabase Edge Functions: stores the message, emails it to the owner through Google Workspace |
| Subscribing: Stripe Checkout, and Stripe's billing page | `supabase/functions/studio-billing/` | Supabase Edge Functions, calling Stripe |
| Stripe's events: paid, renewed, cancelled | `supabase/functions/stripe-webhook/` | Supabase Edge Functions (signed by Stripe, no Supabase sign-in), setting `subscribed_until` |
| Render engine | `engine/forge_engine/` | Python (Pillow + ffmpeg) |
| Visit counting, try limits and messages | `assets/visit.js`, `supabase/migrations/20261127120000_site.sql` | The browser calls `site_visit()` on the Studio's Supabase project: no cookies, no pixels. The edge functions call `site_try_allow()` and `site_message_add()`. `supabase/launch-report.sql` reads the visits. `site_waitlist_join()` is left from the old paid-plans waitlist |
| Not-found pages | `404.html`, `pricing/` (sends people to `/#pricing`) | GitHub Pages |
| Render worker | `engine/worker.py` | The owner's Windows PC, as a boot-time scheduled task (`engine/deploy/windows/`). Any machine with Python 3.11+ works; `engine/deploy/gcp.sh` can set up a GCP server (deleted to save cost) |

`remove/` and `unsubscribe/` belong to ForgeLabs' earlier lead product and stay live so its opt-outs keep working. They still talk to that product's own Supabase project (`xhtwtnsvdmabfvewjgwz`), which is separate from the Studio's.

Everything in this repository is public, because it's served by GitHub Pages. Secrets go in `.env.local` (gitignored) and in Supabase secrets, never in code. So do the owner's personal email address and the Workspace account that sends email: people reach the owner through `/contact/`.

## Running it

**Secrets.** Put these in `.env.local` at the repo root. The file is gitignored; never commit or paste them.

```
SUPABASE_ACCESS_TOKEN=...        # Supabase account token: deploys the migration and functions
SUPABASE_SERVICE_ROLE_KEY=...    # the worker's key for the ForgeLabs project
ELEVENLABS_API_KEY=...           # voiceovers
ANTHROPIC_API_KEY=...            # optional: AI hook suggestions (set as a Supabase secret); on the worker, the director and quality check
SMTP_USER=noreply@forgelaboratory.net   # optional, on the worker: emails (Google Workspace, with an app password)
SMTP_PASSWORD=...
ALERT_EMAIL=...                  # optional, on the worker: who hears when a pack fails or skips its quality check
SMTP_APP_PASSWORD=...            # Google app password: the sign-in emails (supabase/auth-email.mjs), and site-contact as SMTP_PASSWORD
SMTP_FROM=noreply@forgelaboratory.net
```

With the SMTP settings, the worker emails customers when a pack is ready or didn't finish (`MAIL_CUSTOMERS=0` turns that off) and sends alerts to `ALERT_EMAIL`. Without them, both only go to the worker's log.

**The site.** It's plain files: open them through any static server, or push to `main` and GitHub Pages publishes them.

**The engine**, from `engine/`:

```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m tests.test_golden                      # re-renders the approved x2 ad and compares frames
.venv/bin/python -m tests.test_screens                     # tablet screenshots shown whole, zooms moved off empty space
.venv/bin/python -m tests.make_fixture                     # draws a test app ("Habitly")
.venv/bin/python -m forge_engine.cli preview tests/fixture.job.json --out tests/out/fixture
.venv/bin/python -m forge_engine.cli pack JOB.json --out OUT   # spends ElevenLabs credits
```

**The worker**, from `engine/`. It takes jobs from the queue until stopped:

```
.venv/bin/python worker.py
```

**The worker on a Windows PC**: see `engine/deploy/windows/install.ps1`. It runs three workers side by side, as many as ElevenLabs Starter records at once (`FORGE_WORKERS` in the system environment changes that: raise it with the ElevenLabs plan, up to 8 on the current PC; see "Render capacity" in [docs/PLAN.md](docs/PLAN.md)). To update it after engine changes, from an administrator prompt: `schtasks /end /tn ForgeWorker` first, then `git pull` the PC's copy of the repo, then `schtasks /run /tn ForgeWorker`. Stop it before pulling: cmd.exe reads a running `run-worker.cmd` as it goes, so changing it underneath can run half a line. Worker 1 logs to `C:\forge\worker.log`, the others to `worker-2.log` and so on.

**The worker on Google Cloud** (the server was deleted to save cost; `engine/deploy/gcp.sh setup` recreates it), from the repo root, with Docker Desktop running:

```
engine/deploy/gcp.sh deploy    # after engine changes: rebuild the image, restart the worker
engine/deploy/gcp.sh secrets   # put the keys from .env.local into Secret Manager, restart
engine/deploy/gcp.sh logs      # recent worker log lines
```

**The backend.** These use the Supabase CLI v2; v3 rejects this config.

```
# database: run the migrations through the Management API or the SQL editor (each is safe to run again)
# functions:
npx -y supabase@2 functions deploy studio-ai --project-ref cuijqoorjgvlyiyizgxi --use-api
npx -y supabase@2 functions deploy studio-store --project-ref cuijqoorjgvlyiyizgxi --use-api
npx -y supabase@2 functions deploy studio-files --project-ref cuijqoorjgvlyiyizgxi --use-api
npx -y supabase@2 functions deploy site-contact --project-ref cuijqoorjgvlyiyizgxi --use-api
npx -y supabase@2 secrets set --project-ref cuijqoorjgvlyiyizgxi ANTHROPIC_API_KEY=...   # switches AI on
npx -y supabase@2 secrets set --project-ref cuijqoorjgvlyiyizgxi SMTP_USER=... SMTP_PASSWORD=... SMTP_FROM=noreply@forgelaboratory.net CONTACT_TO=...   # site-contact: who sends, and who receives
node --env-file=.env.local supabase/auth-email.mjs   # the sign-in emails and their templates, magic link included
node --env-file=.env.local supabase/auth-google.mjs  # "Continue with Google", once GOOGLE_CLIENT_ID and _SECRET are in .env.local
node --env-file=.env.local supabase/stripe-setup.mjs # Stripe: the three prices, the webhook, the billing page, and their secrets
```

Deploy `studio-billing` and `stripe-webhook` like the other functions; `stripe-webhook` has `verify_jwt = false` in `supabase/config.toml`, because Stripe signs its events instead.

`npx supabase` can't reach npm from the owner's PC (TLS is blocked there). The same deploys go through the Management API instead: `POST https://api.supabase.com/v1/projects/{ref}/functions/deploy?slug=NAME` (multipart: `metadata` and `file`), `POST .../database/query` for SQL and `POST .../secrets` for secrets, each with `SUPABASE_ACCESS_TOKEN`.

**Optional secret:** `STUDIO_AI_MODEL` overrides the AI model (the default is `claude-sonnet-5-5`).

## Plans and limits

Free preview, watermarked sample, then pay for the clean files.

Customers never see the word "pack": what they make and buy is a **set** of ads ("One set, $15", "5 sets a month"), or simply their ads. The code and the database keep `pack` (the job kind, `paid_packs`, `plan_packs`, the `studio_pack_15` price).

- **Preview, without an account:** the Studio's try page (`/app/` when signed out) reads a store link, writes five hooks and checks them, and draws the ad's first second over the app's first store screenshot. Nothing is rendered or downloadable. Each visitor gets 10 store imports and 15 AI calls a day, and all visitors together 500 AI calls a day (`site_try_allow()`); a visitor is a daily-salted hash of their IP address and browser, as for visit counts. The try stays in the browser for a week, and becomes the visitor's first app when they create an account.
- **Sample, with an account:** every account gets one sample pack (`studio_accounts.free_packs`). Its videos and images are watermarked ("SAMPLE", `engine/forge_engine/watermark.py`) and its clean files go to the `studio-clean` bucket, which accounts can't read. To give someone another sample, raise `free_packs`.
- **Clean packs, paid through Stripe** (`studio-billing` opens Checkout, `stripe-webhook` records the result):
  - **One pack, $15:** adds one to `studio_accounts.paid_packs` (it doesn't expire), or, bought from a sample's page, unlocks that sample's clean files (`studio_batches.unlocked`). A bought pack can also be spent on a sample later (`studio_unlock_batch()`). Each Checkout session counts once (`studio_payments`).
  - **Starter, $30 a month for 5 packs; Pro, $49 a month for 10:** while `subscribed_until` is in the future, packs come out clean, up to `plan_packs` every 30 days, and every earlier sample's clean files can be downloaded (`studio-files`). The webhook sets `subscribed_until` to the end of the paid month, plus a day while Stripe takes the next payment, sets `plan_packs` from the price, and ends it when the subscription is cancelled. "Manage billing" opens Stripe's page for the card, invoices, switching plan and cancelling.
  - `studio_queue()` spends the subscription's month first, then bought packs, then the free sample. A failed render gives back a bought pack or the sample.
  - Until `supabase/stripe-setup.mjs` has run, the buttons fall back to emailing the owner (`site-contact`), who can switch an account on by hand: `update studio_accounts set subscribed_until = now() + interval '1 month', plan_packs = 10 where id = '...';` or `set paid_packs = paid_packs + 1`.
- **Packs:** a pack is three to five videos, each opening with a different hook (`studio_queue()` and the worker refuse fewer, or the same hook twice). Setting `is_admin` removes all limits for that account.
- **Previews:** 40 a day per account.
- **Renders waiting:** two queued or running per account at a time, so one account can't fill the queue. The app shows how many renders are ahead and when the renderer is off.
- **AI calls:** 60 a day per account, and 2,000 a day across all accounts (`studio_ai_allow()`).
- **Recordings:** up to 120 seconds, read only as MP4 or MOV.
- **Failed packs:** a pack that fails is refunded automatically. A job is finished only by the worker holding it, so a late report from a stalled worker can't overwrite or refund a finished pack.
- **Samples need a current worker:** a worker only gets a sample if it says it can watermark (`studio_claim_job`'s `p_features`), so a worker running older code never hands out a clean pack by mistake; samples wait in the queue until the worker is updated.
- **Messages:** five an hour from one visitor, 200 a day in all (`site_message_add()`).
