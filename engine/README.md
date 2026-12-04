# The App Ad Studio engine

The engine turns a **job** (JSON) into a test pack of 9:16 video ads, stills, captions, ad copy and a test plan. It's generalized from the renderer that made StockMatcherAI's ads ([docs/HOW-THE-ADS-ARE-MADE.md](../docs/HOW-THE-ADS-ARE-MADE.md)). The golden test checks it still reproduces the approved x2 ad.

```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m forge_engine.cli preview JOB.json --out OUT    # review strips, no voice, seconds
.venv/bin/python -m forge_engine.cli pack JOB.json --out OUT       # the pack; spends ElevenLabs credits
.venv/bin/python -m forge_engine.cli frames JOB.json --hook ID --at 0,1.2 --out OUT [--estimate]
.venv/bin/python worker.py                                         # renders the Studio's queue
```

`ELEVENLABS_API_KEY` must be set for a pack, unless every hook has a prerecorded voice.

With `ANTHROPIC_API_KEY` set (and the `anthropic` package installed), Claude works on every pack. `--no-ai` skips both steps below. Without the key, or when the check fails, the pack still renders, but `quality-check.txt` and the manifest's `quality` say it didn't run and why (`{"ran": false, "reason": ...}`), and the Studio shows the customer a warning.
- **The director** looks at each body scene's screenshot and line. It decides what the customer left on auto: the move, the band to zoom into, an empty heading, and which moments get a sound. The worker makes it once per batch and keeps it in storage (`direction.json`), so the pack matches the approved preview.
- **The quality check** looks at frames of every ad before encoding, along with the script, the brief and a transcript of each voiceover. It fixes zoom bands and headings, records a voiceover again when words are missing, checks the fixed scenes once more, and writes `quality-check.txt`. It flags claims but never changes them.

`FORGE_AI_MODEL` overrides the model (default `claude-sonnet-5-5`; set `claude-opus-5-5` if its judgement falls short).

The director also finds the spot on each screenshot that its line names, and the word that names it. The ad rings that spot as the word is said, and when the line describes tapping or ticking, a fingertip taps it. For a screen recording it picks the stretch that shows what the line says, and the ad plays that stretch, sped up or slowed down within limits, to fit the line.

**Music.** Every video gets a music bed. One instrumental is composed for each set with ElevenLabs Music (`forge_engine/music.py`), in a mood that suits the app's category: upbeat for habits and fitness, calm for finance and productivity. It sits at -24 dBFS between phrases and drops 14 dB under the voice, following the word timings. It costs about $0.08 a set. Every ad in a set shares the track, so a hook test still compares only the hooks. If the music can't be composed, the videos go out without it and the manifest's `music` says so.

## Templates

A set's template decides how its ads look and move (`forge_engine/templates.py`). Every ad in a set shares it, so a hook test still compares only the hooks. Different apps, and different sets for one app, don't look alike.

| `template` | What it looks like |
|---|---|
| `demo` | A fast-cut demo: the hook flashes through the app's screens, hard cuts on every line, punch-ins that snap to what each line names, words that pop in as they're said, a brand-colour end card |
| `problem` | Problem, then the fix: the hook alone on a plain background, a circle of the brand colour wiping in with the app, a tick by each heading, captions on a band |
| `compare` | Before and after: under the hook, the old way (`compare.before`, written by the director if left out) struck out beside the app; then the app's side takes over the frame |
| `features` | Top features, numbered: a big number and title for each beat, dots for progress, phones sliding in one after another, a numbered recap on the end card |
| `showcase` | The original look, fixed: a hand (or the drawn phone) swiping under the hook, headings typed at the top, captions on a pill |
| `ugc` | Creator style: a hand holding the phone over the recording, moving slightly as hands do, outlined captions, hard cuts, and the customer's selfie clip (`selfie`) as the opener |
| `auto` | The default: the app's category picks (`styles.py`), swayed by the hooks' angles (a pain hook leans to `problem`, a comparison to `compare`); a selfie clip means `ugc` |

Left on auto, the rest suits the app too:
- **Colours** come from the app icon and screenshots (`theme.palette`), unless the customer picked one (`theme.picked`).
- **The font** suits the category: Outfit for habits and fitness, Manrope for finance, DM Sans for productivity, Nunito for education, Fraunces with DM Sans for lifestyle, food and travel. `brand.font` overrides it.
- **The voice** suits the category's mood (upbeat or calm), and varies with the app's name, so different apps don't share one voice. `voice.delivery` is `polished` or `conversational` (looser and more like someone talking).
- **The music** suits the category: upbeat, calm, warm, playful or energetic.

`tests/make_fixture_finance.py` draws a second made-up app, a budgeting app in finance (`tests/fixture-finance.job.json`), to try the templates on a different kind of app from Habitly.

## Layout rules

Every template keeps these rules. `tests/test_render_checks.py` renders the Habitly fixture in every template and both phone styles, and checks them frame by frame. It compares pixels, drawing each frame again without its captions or without the phone's frame:

1. No frame shows a screen before the scene that first shows it. The opening's swipes end on the first scene's screen and never borrow a screen that a later scene shows first (`Job.opening_screens`). A swipe out of a recording starts from the frame it stopped on.
2. Captions sit at the top of the lower third (`CAP_TOP`, y=1290), and in a body scene the phone's screen ends above it (`VIEW_B`). No caption pixel lands on the app. Captions wait until the scene before has gone, and the cut comes a moment before the scene's first word, so the first caption isn't late.
3. The app is only ever shown inside its phone. A zoom enlarges the phone, frame and all (`render.device`), and crops it softly at the edges of its space.
4. A typed heading finishes at least half a second before its scene cuts away. Typing speeds up in a short scene. When even that would be too fast to read, the heading fades in instead (`head_span`).

## Files

| File | What it does |
|---|---|
| `forge_engine/job.py` | Loads and checks a job, fills in defaults |
| `forge_engine/theme.py` | Builds a readable theme from a brand colour |
| `forge_engine/render.py` | What every template shares: screens, the phone and the hand (`device`), captions, headings, taps, the timeline; encodes videos, review strips and stills |
| `forge_engine/templates.py` | How each template draws the hook, the body scenes and the end card |
| `forge_engine/legacy.py` | The original look, unchanged, for the golden test only (`"template": "original"`) |
| `forge_engine/music.py` | Composes the set's music bed and ducks it under the voice |
| `forge_engine/styles.py` | What suits each kind of app: fonts, music mood, voices, templates |
| `forge_engine/voice.py` | ElevenLabs voiceover with word timing, and the product-name check |
| `forge_engine/agents.py` | Claude as the director and the quality check |
| `forge_engine/sfx.py` | Mixes the sound effects from `assets/sfx/` |
| `forge_engine/pack.py` | Builds the preview or the pack: files, captions, ad copy, test plan, zip |
| `forge_engine/watermark.py` | Makes a sample from a finished pack: "SAMPLE" over every video and image, and a zip of its own |
| `worker.py` | Takes jobs from Supabase, checks them as untrusted input, renders, uploads. A sample's clean files go to `studio-clean`, its watermarked copy to `studio-renders` |
| `tools/make_hand_asset.py` | Cuts a green-screen hand photo into `assets/hand-phone.png` |
| `tools/make_sfx.py` | Makes candidate sound effects with ElevenLabs, and installs the picked ones into `assets/sfx/` |
| `tests/test_golden.py` | Re-renders StockMatcherAI's x2 and compares it with frames from the shipped video |
| `tests/make_fixture.py`, `tests/fixture.job.json` | A made-up habit tracker with screenshots, a recording and an icon |
| `tests/make_fixture_finance.py`, `tests/fixture-finance.job.json` | A made-up budgeting app, for a second category |
| `tests/test_worker.py` | The worker's checks, without Supabase, including that a pack has three to five different hooks, and where a sample's files and a subscriber's go |
| `tests/test_agents.py` | The director and the quality check, with a stand-in for Claude |
| `tests/test_voice.py` | ElevenLabs calls: a 429 or a dropped connection is waited out and tried again |
| `tests/test_captions.py` | Captions write the app's name where the voice was given its spoken spelling |
| `tests/test_watermark.py` | A sample's videos and images are watermarked, with their sound and length, and the clean pack is left alone |
| `tests/test_screens.py` | Tablet and desktop screenshots shown whole, and zooms moved off empty space |
| `tests/test_render_checks.py` | The layout rules above, frame by frame, in every template |
| `tests/test_music.py` | The music drops 12 to 18 dB under the voice, fades in and out, loops to fill a long ad, and is mixed into the video |
| `tools/get_fonts.py` | Downloads the ad fonts (SIL Open Font License) into `assets/fonts/` |

## The job format

Paths are relative to the job file. Every hook shares the body and the call to action, so a test compares only the hooks.

```json
{
  "brand": {
    "name": "Habitly",
    "spoken_name": "Habit-lee",
    "icon": "icon",
    "theme": {"style": "dark", "accent": "#3B82F6"}
  },
  "screens": {
    "today":  {"path": "shots/today.png", "status_bar": true},
    "scroll": {"path": "shots/scroll.mp4"},
    "icon":   {"path": "shots/icon.png", "kind": "icon"}
  },
  "hooks": [
    {"id": "h1-comparison", "say": "It's like Duolingo, but for your habits.",
     "benefit": "Streaks you can see make it stick.", "accent_from": 4}
  ],
  "opening": {"style": "hand", "motion": "page", "screens": ["today", "done", "stats"]},
  "body": [
    {"say": "Tick off a habit and watch your day fill up.", "head": "Tap to tick it off", "screen": "scroll", "motion": "play"},
    {"say": "Every streak shows how far you've come.", "head": "See your streaks", "screen": "stats", "motion": "page"},
    {"say": "Your best week, in one chart.", "head": "Your best week", "screen": "stats", "motion": "zoom", "zoom": [0.12, 0.5]}
  ],
  "cta": {"say": "Download Habitly on the App Store.", "button": "Download on the App Store",
          "lines": ["Build habits that stick."], "headline": "Download Habitly free"},
  "voice": {"id": "JBFqnCBsd6RMkjVDRZzb", "speed": 1.15},
  "disclaimer": "",
  "outputs": {"video": true, "stills": ["9x16", "4x5"], "srt": true}
}
```

### brand
- **`name`** is shown on screen.
- **`spoken_name`** is how the voice spells it. When it's one word, captions still write `name`.
- **`icon`** is a screen key; the icon goes on the end card.
- **`theme`** takes `style` (`dark` or `light`) and `accent`, and optionally `bg`, `glow`, `text`, `on` and `highlight`. When `bg` is given with `accent`, both are used exactly as given; otherwise the accent is adjusted until text on it is readable.

### screens
- **`kind`** is one of `image`, `video`, `card` or `icon`. It's worked out from the file extension if you leave it out.
- **`status_bar`**: `true` (the default) means a screenshot taken on a phone, with its own status bar. `false` is for captures without one: a status bar is drawn above them, as StockMatcherAI's browser captures needed.

### hooks
- **`screen`**: the screen behind the hook (optional).
- **`accent_from`**: the index of the first word in the accent colour, counting from 0. Leave it out and the accent starts at the second sentence.
- **`voice`**: `{audio, words}`, a prerecorded voiceover. The golden test uses this.

### opening
| `style` | What happens |
|---|---|
| `hand` | A hand holds the phone, already swiping on frame one |
| `phone` | The drawn phone, already swiping |
| `rise` | The phone slides up |

The swipe (`motion`) is one of:
- `page`: swipes across your screens. Any three work.
- `card`: StockMatcherAI's card cutouts. Takes `screens` (two deck screens) and `cards` (two cards).

### body scenes
- **`auto`**: `true` lets the director choose the move, and the zoom band when the move is a zoom.
- **`tap`**: `{"word": 0, "at": [x, y], "press": true}` rings the spot `at` (shares of the screen) as word `word` of the line is said. With `press`, a fingertip taps it too. **`focus`**: `[x, y]`, a spot the scene zooms towards. The director fills both.
- **`clip`**: `[from, to]`, the seconds of a screen recording that the scene plays. The stretch is played between half and double speed to fit the line. The director fills it.
- **`sfx`**: the scene's sounds, replacing the defaults. `[{"sound": "whoosh"}]` lands on the scene's move; `[{"sound": "tap", "word": 2}]` lands on a word of the line, counted from 0. The director writes these.

### body motions
| `motion` | What happens |
|---|---|
| `rise` | The phone slides up |
| `page` | Swipes across from the previous scene's screen |
| `zoom` | Enlarges a band of the screen: `zoom: [top, bottom]` as shares of the phone's height. A band over a nearly empty stretch of a screenshot moves to the busiest stretch of the same height |
| `play` | A screen recording plays inside the phone |
| `swipe` | A card cutout flies off: `card`, `dir` |

### Other fields
- **`template`**: how the ad looks (see Templates above). `auto` (the default) suits the app. `original` is the StockMatcherAI look, kept only for the golden test.
- **`selfie`**: the customer's own clip of 10 seconds or less, the opener of a `ugc` ad. Its sound isn't used.
- **`compare`**: `{"before": "..."}`, the old way the `compare` template strikes out.
- **hooks' `angle`**: `pain`, `result`, `watch`, `comparison` or `proof`, which sways the auto template.
- **`music`**: `{"mood": "upbeat"}` (or `calm`, `warm`, `playful`, `energetic`). Without a mood, the music suits the app's category. `false` means no music.
- **`brand.font`**: a font from `assets/fonts/` for headings (`inter`, `manrope`, `dmsans`, `sora`, `outfit`, `nunito`, `fraunces`, `spacegrotesk`, `jakarta`, `bricolage`). Left out, it suits the category.
- **`brand.theme.picked`**: `false` (or no accent) takes the colours from the icon and screenshots.
- **`voice`**: an ElevenLabs voice. `id` (`auto` picks one that suits the app), `delivery`, `model` (default `eleven_v4`), `seed`, `speed`, `stability`, `similarity` and `style`.
- **`brief`**: `{one_liner, comparison, category}`, what the director and the quality check judge claims against.
- **`display`**: extra spoken-to-written spellings for captions, such as `{"P.E.": "P/E"}`. Dotted letters like "A.I." are always shown as "AI".
- **`hook_reveal`**: `all` (the default) puts the whole hook on screen from the first frame, for viewers who decide with the sound off. `spoken` brings each word in as it's said, the original look the golden test uses.
- **Screenshots** close to a phone's shape fill the screen. Squarer ones (tablet, desktop, old 16:9 phones) are shown whole on a blurred copy of themselves instead of being cropped. Recordings are decoded once as MP4 or MOV, with a time limit, and refused past 120 seconds.
- **`effects`**: `true` (the default) or `false`, or an object that switches `sfx`, `type` and `camera` on or off one by one.
  - **`sfx`:** off unless the object switches it on. A few sounds per ad, never under every word:
    - a whoosh on a swipe or a change of screen
    - a tap on a word like "tap"
    - a hit when the end card lands

    The director can choose these per scene instead. The sounds are ElevenLabs recordings in `assets/sfx/`.
  - **`type`:** the hook and the headings type out letter by letter with a cursor, timed to the voice.
  - **`camera`:** a slow push-in on every scene. Zoom scenes zoom in from the whole screen and pull back out before the next scene, and scenes zoom through instead of fading.
  - **`false`:** the original look. The golden job uses it.

## Output

```
OUT/videos/<hook>.mp4                    1080x1920, 30 fps, H.264, AAC, -16 LUFS, captions burned in
OUT/images/<hook>-9x16.png, -4x5.png
OUT/captions/<hook>.srt
OUT/ad-copy.txt, test-plan.txt, manifest.json
OUT/<name>-ad-pack.zip                   everything above
```

A preview writes one `<hook>-preview.jpg` strip per hook: one frame from each scene, side by side.

## Licences

- `assets/fonts/*.ttf` are under the SIL Open Font License: `OFL.txt` for Inter, and `licenses/` for the others (from the google/fonts repository, `tools/get_fonts.py`).
- Music beds are composed per set with ElevenLabs Music. Its terms (elevenlabs.io/music-terms) allow all online and offline commercial use on paid plans, without attribution, except film, TV, radio and studio games. They forbid building a music library, so no tracks are kept between sets. Keep ElevenLabs on a paid plan.
- `assets/sfx/*.wav` were generated with ElevenLabs sound effects (`tools/make_sfx.py`). ElevenLabs says its sound effects are royalty-free for commercial projects, and paid plans need no attribution (elevenlabs.io/sound-effects/commercial). Keep them on a paid plan.
- `assets/hand-phone.png` comes from an AI image generated in Canva. **Check Canva's terms cover commercial use in a product before charging for the hand opening.**
