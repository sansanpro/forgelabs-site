// ForgeLabs App Ad Studio: the AI half of hook writing.
//
//   POST { action: "suggest_angles", brief, screens?, angle?, avoid? }
//        one hook from each of five angles, strongest first; with angle, new hooks for that angle only
//   POST { action: "suggest_hooks", brief, screens? }     hooks by category, from docs/AD-PLAYBOOK.md's rules
//   POST { action: "check_hooks", brief, hooks: [text] }  each hook checked against the brief
//   POST { action: "draft_script", brief, screens }       body lines matched to the uploaded screens
//
// The copywriter: suggest_hooks and draft_script see the screenshots (screens[].path, signed with the
// caller's own token, so storage rules decide what can be read), write a draft, then an editor pass
// applies the two-second clarity test to every line and rewrites or drops the weak ones.
//
// Needs the ANTHROPIC_API_KEY secret. Without it every action answers 503 ai_unavailable and the
// app falls back to its templates and the in-browser hook lint. STUDIO_AI_MODEL overrides the
// model (default claude-sonnet-5-5). Each account gets 60 calls a day (studio_ai_allow()).
//
// A visitor without an account (the site's public key, from the Studio's try page) can ask for
// suggest_angles and check_hooks only, a few times a day (site_try_allow() in
// supabase/migrations/20261127120000_site.sql; more answer 429 try_limit). It has no uploads, so
// suggest_angles takes screen_urls instead: the store's own screenshot links, from studio-store.
import Anthropic from "npm:@anthropic-ai/sdk@1.3.0";

const MODEL = Deno.env.get("STUDIO_AI_MODEL") ?? "claude-sonnet-5-5";
const KEY = Deno.env.get("ANTHROPIC_API_KEY");
const SUPABASE_URL = Deno.env.get("SUPABASE_URL")!;
const ANON = Deno.env.get("SUPABASE_ANON_KEY")!;
const ORIGINS = ["https://forgelaboratory.net", "https://www.forgelaboratory.net", "http://localhost:8080"];

const STORE_IMAGE = /^https:\/\/(is\d-ssl\.mzstatic\.com|play-lh\.googleusercontent\.com)\/[^\s"'<>]+$/;
const TRY_ACTIONS = ["suggest_angles", "check_hooks"];

const CATEGORIES = ["comparison", "problem", "outcome", "anti-gatekeeping", "callout", "curiosity", "values"];
const ANGLES = ["pain", "result", "watch", "comparison", "proof"];

const RULES = `You write the first line of short vertical video ads for apps: the hook. Most viewers decide
in about two seconds whether to keep watching, so the hook does most of the work.

The clarity test: a stranger must be able to picture the app, or feel the problem, within two
seconds of hearing the line. Clever, abstract or poetic lines fail. "It's like Tinder, but for
stocks" works because the viewer already knows how Tinder works. "Your money is already saying
something" failed: it sounds good but doesn't say what the app is.

Rules for every hook:
1. Every claim must be true of this app today, according to the brief. The brief is short, so stay
   inside it: never invent numbers, results, ratings, user counts or features. Use a number only if
   the brief states it. Features you can see in the app's screenshots are true too, but numbers,
   names and results shown in them are sample data: never quote them as claims. The store listing
   is the developer's own words: the features it describes are true, but its superlatives,
   rankings and numbers are unproven, except the store rating and number of ratings.
2. Never imply the app knows or sees anything about the viewer (their money, health, location,
   messages, photos) unless the brief says it does. "Where your money's been going" implies access
   to someone's finances.
3. Describe the situation, not the person. Ad platforms reject wording that asserts or implies
   the viewer's personal attributes: health, finances, debt, beliefs, age, sexuality, ethnicity,
   religion, disability. "Are you struggling with debt?" is a classic rejection.
4. Another brand's name may appear only as a comparison ("It's like X, but for Y").
5. One idea per hook, short enough to say in about three seconds (usually 12 words or fewer).
6. No superlatives you can't prove (best, #1, guaranteed), no "you won't believe".
7. Write in plain, natural spoken English. No hashtags, emoji or quotation marks around the line.
8. The ad shows the app's real screens, never a person, unless the brief says the customer filmed
   themselves. So never write "Watch me…", "I tried…" or anything that promises someone on camera;
   "Watch this…" about the app is fine.
9. Store reviews are real users' words: use them to learn which features people value and how they
   describe them. Never quote a review, name a reviewer, or present a reviewer's result as a fact.`;

const HOOK_CATEGORIES = `Categories:
- comparison: explains the app by something familiar. "It's [known thing], but for [this app's thing]."
- problem: names a frustration the viewer already has.
- outcome: shows the result the viewer wants, without the usual pain.
- anti-gatekeeping: says the field was made to sound hard on purpose.
- callout: describes the viewer's own behaviour back to them, without asserting personal attributes.
- curiosity: opens a question the ad answers.
- values: ties the app to something the viewer cares about.`;

const ANGLE_GUIDE = `Angles:
- pain: names a frustration the viewer already has, which this app removes.
- result: the result the viewer wants, as if it's already happening, without the usual effort.
- watch: invites the viewer to watch the app do one thing ("Watch this turn a receipt into a
  budget"). The ad shows the app straight after the hook, so it must be something the app does.
- comparison: explains the app by something everyone knows. "It's [known thing], but for [this
  app's thing]."
- proof: social proof, only from the store rating and number of ratings in the brief, or another
  fact the brief states. Round down, never up ("over 12,000 ratings" for 12,345). If the brief has
  no such fact, fewer than 50 ratings or a rating under 4.0, write this one from the strongest
  other angle instead and label it with that angle.`;

const anglesSchema = {
  type: "object",
  properties: {
    hooks: {
      type: "array",
      items: {
        type: "object",
        properties: {
          angle: { type: "string", enum: ANGLES },
          text: { type: "string" },
          benefit: { type: "string" },
          why: { type: "string" },
        },
        required: ["angle", "text", "benefit", "why"],
        additionalProperties: false,
      },
    },
  },
  required: ["hooks"],
  additionalProperties: false,
};

const hooksSchema = {
  type: "object",
  properties: {
    hooks: {
      type: "array",
      items: {
        type: "object",
        properties: {
          category: { type: "string", enum: CATEGORIES },
          text: { type: "string" },
          benefit: { type: "string" },
          why: { type: "string" },
        },
        required: ["category", "text", "benefit", "why"],
        additionalProperties: false,
      },
    },
  },
  required: ["hooks"],
  additionalProperties: false,
};

const checkSchema = {
  type: "object",
  properties: {
    results: {
      type: "array",
      items: {
        type: "object",
        properties: {
          text: { type: "string" },
          verdict: { type: "string", enum: ["ok", "warn", "block"] },
          reasons: { type: "array", items: { type: "string" } },
          rewrite: { type: "string" },
        },
        required: ["text", "verdict", "reasons", "rewrite"],
        additionalProperties: false,
      },
    },
  },
  required: ["results"],
  additionalProperties: false,
};

const scriptSchema = {
  type: "object",
  properties: {
    body: {
      type: "array",
      items: {
        type: "object",
        properties: {
          say: { type: "string" },
          head: { type: "string" },
          screen: { type: "string" },
          motion: { type: "string", enum: ["rise", "page", "zoom", "play"] },
        },
        required: ["say", "head", "screen", "motion"],
        additionalProperties: false,
      },
    },
    benefit: { type: "string" },
    end_line: { type: "string" },
  },
  required: ["body", "benefit", "end_line"],
  additionalProperties: false,
};

type Brief = Record<string, unknown>;

function cut(v: unknown, n: number): string {
  return String(v ?? "").replace(/\s+/g, " ").trim().slice(0, n);
}

function describe(brief: Brief): string {
  const lines = [
    `App name: ${cut(brief.name, 80)}`,
    `What it does: ${cut(brief.one_liner, 300)}`,
    `Platforms: ${cut(brief.platforms, 80) || "not stated"}`,
    `A familiar comparison: ${cut(brief.comparison, 200) || "none given"}`,
    `Category, for ad policy: ${cut(brief.category, 80) || "general"}`,
  ];
  // Briefs from before the shorter form had more fields; use them when they're there
  const extra: [string, string, number][] = [
    ["audience", "Who it's for", 300], ["problem", "The problem they feel", 400], ["outcome", "The outcome they want", 300],
    ["cant_do", "What the app can NOT do or see", 600], ["facts", "Provable facts and numbers", 800],
  ];
  for (const [key, label, n] of extra) if (cut(brief[key], n)) lines.push(`${label}: ${cut(brief[key], n)}`);
  // From the store listing, when the project started from one
  const rating = Number(brief.store_rating), count = Math.floor(Number(brief.store_ratings));
  if (rating > 0 && count > 0) lines.push(`Store rating: ${rating.toFixed(1)} out of 5, from ${count.toLocaleString("en-US")} ratings`);
  if (cut(brief.store_text, 1500)) lines.push(`The store listing (the developer's own words): ${cut(brief.store_text, 1500)}`);
  const reviews = (Array.isArray(brief.store_reviews) ? brief.store_reviews : []).map((r) => cut(r, 300)).filter(Boolean).slice(0, 8);
  if (reviews.length) lines.push(`What users say in top store reviews (their words, not claims to repeat):\n${reviews.map((r) => `- ${r}`).join("\n")}`);
  lines.push(brief.has_selfie ? "The customer filmed a short selfie clip that opens the ad." : "The ad shows only the app's screens: no person appears.");
  return lines.join("\n");
}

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

async function allowed(auth: string): Promise<boolean> {
  const r = await fetch(`${SUPABASE_URL}/rest/v1/rpc/studio_ai_allow`, {
    method: "POST",
    headers: { apikey: ANON, Authorization: auth, "Content-Type": "application/json" },
    body: "{}",
  });
  return r.ok && (await r.json()) === true;
}

/* Whether the token is a signed-in account's, not the site's public key */
async function isUser(auth: string): Promise<boolean> {
  const r = await fetch(`${SUPABASE_URL}/auth/v1/user`, { headers: { apikey: ANON, Authorization: auth } });
  return r.ok && !!(await r.json()).id;
}

/* A visitor without an account: counted per visitor (a hash of their IP address and browser) and per day */
async function tryAllowed(req: Request): Promise<boolean> {
  const key = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
  const r = await fetch(`${SUPABASE_URL}/rest/v1/rpc/site_try_allow`, {
    method: "POST",
    headers: { apikey: key, Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
    body: JSON.stringify({ p_ip: (req.headers.get("x-forwarded-for") ?? "").split(",")[0].trim(),
                           p_ua: req.headers.get("user-agent") ?? "", p_kind: "ai" }),
  });
  return r.ok && (await r.json()) === true;
}

type Block = { type: "text"; text: string } | { type: "image"; source: { type: "url"; url: string } };

/* Up to six store screenshots by their public links, for a visitor who hasn't uploaded anything */
function storeImages(urls: unknown): Block[] {
  return (Array.isArray(urls) ? urls : []).filter((u) => typeof u === "string" && STORE_IMAGE.test(u)).slice(0, 6)
    .flatMap((u, i): Block[] => [{ type: "text", text: `Store screenshot ${i + 1}:` }, { type: "image", source: { type: "url", url: u } }]);
}

async function ask(client: Anthropic, system: string, prompt: string | Block[], schema: Record<string, unknown>, effort: "low" | "medium" | "high") {
  const send = (content: string | Block[]) => client.beta.messages.create({
    model: MODEL,
    max_tokens: 16000,
    betas: ["server-side-fallback-2026-07-01"],
    fallbacks: "default",
    output_config: { effort, format: { type: "json_schema", schema } },
    system,
    messages: [{ role: "user", content }],
  });
  let response;
  try {
    response = await send(prompt);
  } catch (e) {
    // A screenshot the API can't take (too large, unreadable): write from the words alone
    if (!(e instanceof Anthropic.BadRequestError) || typeof prompt === "string") throw e;
    console.error("retrying without screenshots:", e.message);
    response = await send(prompt.filter((b) => b.type === "text"));
  }
  if (response.stop_reason === "refusal") return { declined: true as const };
  const text = response.content.find((b) => b.type === "text");
  if (!text || text.type !== "text") throw new Error(`no text in the reply (stop reason ${response.stop_reason})`);
  return { declined: false as const, data: JSON.parse(text.text) };
}

/* Up to six screenshots as image blocks, each signed for ten minutes with the caller's token. */
async function screenshots(auth: string, screens: unknown): Promise<Block[]> {
  const list = (Array.isArray(screens) ? screens : []).filter((s) =>
    s && s.kind !== "recording" && /^[0-9a-f-]{36}\/[\w\-./]+\.(png|jpe?g|webp)$/i.test(String(s.path ?? "")) &&
    !String(s.path).includes("..")).slice(0, 6);
  const out: Block[] = [];
  for (const s of list) {
    const r = await fetch(`${SUPABASE_URL}/storage/v1/object/sign/studio-uploads/${s.path}`, {
      method: "POST",
      headers: { apikey: ANON, Authorization: auth, "Content-Type": "application/json" },
      body: JSON.stringify({ expiresIn: 600 }),
    });
    if (!r.ok) continue;
    const { signedURL } = await r.json();
    if (!signedURL) continue;
    out.push({ type: "text", text: `Screenshot ${cut(s.label, 80) || cut(s.id, 60)}${s.id ? ` (id ${cut(s.id, 60)})` : ""}:` });
    out.push({ type: "image", source: { type: "url", url: `${SUPABASE_URL}/storage/v1${signedURL}` } });
  }
  return out;
}

const EDITOR = `${RULES}

You are now the editor. Read each line as a stranger scrolling past would hear it, once, with no
context. Apply the clarity test: within two seconds, can they picture the app or feel the problem?
Keep lines that pass exactly as written. Rewrite lines that fail (abstract, clever, vague, too long,
or breaking a rule) so they pass while keeping the idea. Drop a line only if it can't be saved.`;

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors(req) });
  if (req.method !== "POST") return json(req, 405, { error: "method_not_allowed" });
  if (!KEY) return json(req, 503, { error: "ai_unavailable" });
  const auth = req.headers.get("authorization") ?? "";
  if (!auth.startsWith("Bearer ")) return json(req, 401, { error: "not_signed_in" });

  let body: Record<string, unknown>;
  try {
    body = await req.json();
  } catch {
    return json(req, 400, { error: "bad_json" });
  }
  const brief = (body.brief ?? {}) as Brief;
  if (!cut(brief.name, 80) || !cut(brief.one_liner, 300)) return json(req, 400, { error: "brief_incomplete" });
  const user = await allowed(auth);
  if (!user) {
    if (await isUser(auth)) return json(req, 429, { error: "ai_daily_limit" });
    if (!TRY_ACTIONS.includes(String(body.action))) return json(req, 401, { error: "not_signed_in" });
    if (!(await tryAllowed(req))) return json(req, 429, { error: "try_limit" });
  }
  const client = new Anthropic({ apiKey: KEY });

  try {
    if (body.action === "suggest_angles") {
      // With an angle: new hooks for that angle only, unlike the ones in avoid (regenerating one)
      const one = ANGLES.includes(String(body.angle)) ? String(body.angle) : "";
      const avoid = (Array.isArray(body.avoid) ? body.avoid : []).map((t) => cut(t, 160)).filter(Boolean).slice(0, 20);
      const ask_ = one
        ? `Write three different hooks for the ${one} angle only, unlike these:\n${avoid.join("\n") || "(none yet)"}\n` +
          `Label each with the ${one} angle, even if you have to write it from another.`
        : `Write one hook for each angle (five in total), strongest first: the one most likely to stop a ` +
          `stranger scrolling comes first.`;
      const shots = [...(user ? await screenshots(auth, body.screens) : []), ...storeImages(body.screen_urls)];
      const draft = await ask(client, `${RULES}\n\n${ANGLE_GUIDE}`,
        [{ type: "text", text: describe(brief) }, ...shots, { type: "text", text:
          `${ask_} For each, give a benefit line of at most 60 characters that sits under the hook on an ` +
          `image ad and says what the app does, and one short sentence on why the hook works.` }],
        anglesSchema, "medium");
      if (draft.declined) return json(req, 422, { error: "ai_declined" });
      const r = await ask(client, `${EDITOR}\n\n${ANGLE_GUIDE}`,
        `${describe(brief)}\n\nDraft hooks (angle | hook | benefit):\n` +
          (draft.data.hooks ?? []).map((h: Record<string, string>) => `${h.angle} | ${h.text} | ${h.benefit}`).join("\n") +
          `\n\nReturn the edited list, strongest first. For each hook, "why" says in one short sentence why it passes the clarity test.`,
        anglesSchema, "medium");
      if (r.declined) return json(req, 422, { error: "ai_declined" });
      const seen = new Set(avoid.map((t) => t.toLowerCase()));
      const hooks = (r.data.hooks ?? []).map((h: Record<string, string>) => ({
        angle: ANGLES.includes(h.angle) ? h.angle : (one || "custom"),
        text: cut(h.text, 160), benefit: cut(h.benefit, 140), why: cut(h.why, 300),
      })).filter((h: { text: string }) => h.text.length >= 3 && !seen.has(h.text.toLowerCase()));
      return json(req, 200, { hooks });
    }

    if (body.action === "suggest_hooks") {
      const shots = await screenshots(auth, body.screens);
      const draft = await ask(client, `${RULES}\n\n${HOOK_CATEGORIES}`,
        [{ type: "text", text: describe(brief) }, ...shots, { type: "text", text:
          `Write two hooks for each category (14 in total). For each, give a benefit line of ` +
          `at most 60 characters that sits under the hook on an image ad and says what the app does, and one ` +
          `short sentence on why the hook works. Skip a category rather than break a rule.` }],
        hooksSchema, "medium");
      if (draft.declined) return json(req, 422, { error: "ai_declined" });
      const r = await ask(client, `${EDITOR}\n\n${HOOK_CATEGORIES}`,
        `${describe(brief)}\n\nDraft hooks (category | hook | benefit):\n` +
          (draft.data.hooks ?? []).map((h: Record<string, string>) => `${h.category} | ${h.text} | ${h.benefit}`).join("\n") +
          `\n\nReturn the edited list. For each hook, "why" says in one short sentence why it passes the clarity test.`,
        hooksSchema, "medium");
      if (r.declined) return json(req, 422, { error: "ai_declined" });
      const hooks = (r.data.hooks ?? []).map((h: Record<string, string>) => ({
        category: CATEGORIES.includes(h.category) ? h.category : "custom",
        text: cut(h.text, 160), benefit: cut(h.benefit, 140), why: cut(h.why, 300),
      })).filter((h: { text: string }) => h.text.length >= 3);
      return json(req, 200, { hooks });
    }

    if (body.action === "check_hooks") {
      const hooks = (Array.isArray(body.hooks) ? body.hooks : []).map((t) => cut(t, 160)).filter(Boolean).slice(0, 20);
      if (!hooks.length) return json(req, 400, { error: "no_hooks" });
      const r = await ask(client, `${RULES}\n\nYou are now the claim checker. Judge each hook against the brief and the rules.
verdict "block": a claim the brief doesn't support, an invented number, implied access to the viewer's data, or
personal-attribute wording a platform would likely reject. "warn": true but risky or unclear (a brand name, a
regulated category, vague wording, too long to say in three seconds). "ok": passes. Give short plain reasons,
and for block or warn a rewrite that fixes the problem while keeping the idea (empty for ok).`,
        `${describe(brief)}\n\nHooks to check, one per line:\n${hooks.map((h, i) => `${i + 1}. ${h}`).join("\n")}`,
        checkSchema, "medium");
      if (r.declined) return json(req, 422, { error: "ai_declined" });
      return json(req, 200, { results: r.data.results ?? [] });
    }

    if (body.action === "draft_script") {
      const screens = (Array.isArray(body.screens) ? body.screens : []).slice(0, 30).map((s: Record<string, unknown>) => ({
        id: cut(s.id, 60), label: cut(s.label, 80), kind: s.kind === "recording" ? "recording" : "screen",
      })).filter((s) => s.id);
      if (!screens.length) return json(req, 400, { error: "no_screens" });
      const SCRIPT = `${RULES}\n\nYou are now writing the body of the ad: what comes after the hook. It must be
solution-first: the moment the hook ends, the viewer sees the app doing the thing. Three or four scenes.
Each scene: one spoken line of at most 14 words naming a concrete feature (no adjectives like smart or
powerful), a heading of at most 28 characters for the top of the screen, the id of the screen that shows
it, and a motion: "rise" (the phone slides up), "page" (swipes across from the previous scene's screen),
"zoom" (enlarges part of the screen so small text is readable) or "play" (only for screen recordings).
Say what the app does, never how to use it: an ad isn't a tutorial, so no "Tap", "Swipe" or "Click".
Write the lines from the store listing and the reviews, not only from what the screenshots say: lead
with the features reviewers mention most, in the plain words they use. End on the most satisfying moment. Also give a benefit line (at most 60 characters) and an end-card
line (at most 40 characters) that says what the app does. Match each line to the screen that shows it.`;
      const list = `Screens you can use (id: label, kind):\n${screens.map((s) => `${s.id}: ${s.label || "unlabelled"} (${s.kind})`).join("\n")}`;
      const shots = await screenshots(auth, body.screens);
      const draft = await ask(client, SCRIPT, [{ type: "text", text: describe(brief) }, ...shots, { type: "text", text: list }],
        scriptSchema, "low");
      if (draft.declined) return json(req, 422, { error: "ai_declined" });
      const r = await ask(client, `${EDITOR}\n\n${SCRIPT}`,
        [{ type: "text", text: describe(brief) }, ...shots, { type: "text", text: `${list}\n\nDraft script:\n${JSON.stringify(draft.data, null, 1)}\n\n` +
          `Edit it: each spoken line must name something the viewer can see on its screen, in words a stranger gets at once, ` +
          `and each heading must sharpen its line without adding a claim. Return the edited script.` }],
        scriptSchema, "low");
      if (r.declined) return json(req, 422, { error: "ai_declined" });
      const ids = new Set(screens.map((s) => s.id));
      const body_ = (r.data.body ?? []).filter((s: Record<string, string>) => ids.has(s.screen)).slice(0, 5)
        .map((s: Record<string, string>) => ({ say: cut(s.say, 160), head: cut(s.head, 40), screen: s.screen, motion: s.motion }));
      return json(req, 200, { body: body_, benefit: cut(r.data.benefit, 140), end_line: cut(r.data.end_line, 60) });
    }

    return json(req, 400, { error: "unknown_action" });
  } catch (e) {
    if (e instanceof Anthropic.RateLimitError) return json(req, 429, { error: "ai_busy" });
    if (e instanceof Anthropic.APIError) {
      console.error("anthropic", e.status, e.message);
      return json(req, 502, { error: "ai_failed" });
    }
    console.error("studio-ai", e);
    return json(req, 500, { error: "ai_failed" });
  }
});
