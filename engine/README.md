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

## Files

| File | What it does |
|---|---|
| `forge_engine/job.py` | Loads and checks a job, fills in defaults |
| `forge_engine/theme.py` | Builds a readable theme from a brand colour |
| `forge_engine/render.py` | Draws frames; encodes videos, review strips and stills |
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
| `tests/test_worker.py` | The worker's checks, without Supabase, including that a pack has three to five different hooks, and where a sample's files and a subscriber's go |
| `tests/test_agents.py` | The director and the quality check, with a stand-in for Claude |
| `tests/test_voice.py` | ElevenLabs calls: a 429 or a dropped connection is waited out and tried again |
| `tests/test_captions.py` | Captions write the app's name where the voice was given its spoken spelling |
| `tests/test_watermark.py` | A sample's videos and images are watermarked, with their sound and length, and the clean pack is left alone |
| `tests/test_screens.py` | Tablet and desktop screenshots shown whole, and zooms moved off empty space |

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
- **`voice`**: an ElevenLabs voice. `id`, `model` (default `eleven_v4`), `seed`, `speed`, `stability` and `similarity`.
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

- `assets/fonts/Inter.ttf` is under the SIL Open Font License (`OFL.txt`).
- `assets/sfx/*.wav` were generated with ElevenLabs sound effects (`tools/make_sfx.py`). ElevenLabs says its sound effects are royalty-free for commercial projects, and paid plans need no attribution (elevenlabs.io/sound-effects/commercial). Keep them on a paid plan.
- `assets/hand-phone.png` comes from an AI image generated in Canva. **Check Canva's terms cover commercial use in a product before charging for the hand opening.**
