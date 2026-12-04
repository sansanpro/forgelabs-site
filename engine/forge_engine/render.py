"""Draws the frames of a 9:16 ad, and encodes videos, review strips and stills.

Generalized from the StockMatcherAI renderer (docs/HOW-THE-ADS-ARE-MADE.md, section 6). The theme,
screens, scenes and copy come from the job; how each scene looks (where the phone and the text go,
how one scene turns into the next, the captions, the end card) comes from the job's template
(templates.py). This file has what every template shares.

Rules every template keeps, which tests/test_render_checks.py checks frame by frame through
Ad.trace:
- Text stays inside the 9:16 safe zone's top and sides (top 14%, sides 6%).
- In a body scene the phone's screen ends above the lower third (VIEW_B) and the captions start at
  the top of it (CAP_TOP), so a caption never covers the app.
- The app is only ever shown in its phone, drawn or held in the hand photo. A zoom enlarges the
  phone, frame and all, and crops it at the edges of its space; it never floats a bare screenshot.
- A heading that types out finishes at least half a second before its scene cuts away, or fades
  in instead when the scene is too short to type it.
- No frame shows a screen before the scene that first shows it: the opening swipes end on the
  first scene's screen (job.Job.opening_screens), and a swipe out of a recording starts from the
  frame it stopped on.
"""
import math
import os
import re
import subprocess

import imageio_ffmpeg
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(os.path.dirname(HERE), 'assets')
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

W, H, FPS = 1080, 1920, 30
SAFE_T, SAFE_B, SAFE_X = 269, 1248, 66
CAP_TOP = 1290  # the lower third starts at 1280; captions sit at the top of it
CAP_W = 800     # the widest a caption runs, clear of the buttons platforms put down the right edge
VIEW_B = 1262   # the lowest a phone's screen reaches in a body scene
LEVELS = {'whoosh': .45, 'tap': .5, 'typing': .35, 'hit': .6}  # each sound's level in the effects mix
TAP_WORD = re.compile(r"^(tap|taps|tapped|tapping|tick|ticks|ticked|press|presses|pressed|click|clicks|"
                      r"check|checks|checked|swipe|swipes|swiped)\b", re.I)


# ---------- text ----------
FONT_FILES = {  # tools/get_fonts.py; fonts.py says what each is for
    'inter': 'Inter.ttf', 'manrope': 'manrope.ttf', 'dmsans': 'dmsans.ttf', 'sora': 'sora.ttf',
    'outfit': 'outfit.ttf', 'nunito': 'nunito.ttf', 'fraunces': 'fraunces.ttf',
    'spacegrotesk': 'spacegrotesk.ttf', 'jakarta': 'jakarta.ttf', 'bricolage': 'bricolage.ttf',
}

fonts = {}
def F(size, weight=700, family='inter'):
    k = (size, weight, family)
    if k not in fonts:
        f = ImageFont.truetype(os.path.join(ASSETS, 'fonts', FONT_FILES.get(family, 'Inter.ttf')), size)
        values = []
        for a in f.get_variation_axes():
            name = a['name'].decode() if isinstance(a['name'], bytes) else str(a['name'])
            name = name.lower()
            if name == 'weight':
                v = weight
            elif name.startswith('optical'):
                v = min(32, max(14, size)) if family == 'inter' else size
            elif name == 'wonky':
                v = 0
            else:
                v = a['default']
            values.append(max(a['minimum'], min(a['maximum'], v)))
        if values:
            f.set_variation_by_axes(values)
        fonts[k] = f
    return fonts[k]

sprites = {}
def sprite(text, size, color, weight=700, family='inter', stroke=0, stroke_fill=(0, 0, 0)):
    k = (text, size, tuple(color), weight, family, stroke, tuple(stroke_fill))
    if k not in sprites:
        if len(sprites) > 6000:
            sprites.clear()  # a worker renders many ads in one process
        f = F(size, weight, family)
        asc, desc = f.getmetrics()
        im = Image.new('RGBA', (int(f.getlength(text)) + 8 + 2 * stroke, asc + desc + 6 + 2 * stroke), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((stroke, stroke), text, font=f, fill=tuple(color) + (255,), stroke_width=stroke,
                                stroke_fill=tuple(stroke_fill) + (255,) if stroke else None)
        sprites[k] = im
    return sprites[k]

def fit_size(text, size, width, weight=700, floor=30, family='inter'):
    """The largest size up to `size` at which one line of text fits the width."""
    while size > floor and F(size, weight, family).getlength(text) > width:
        size -= 4
    return size

def clamp(x): return max(0.0, min(1.0, x))
def ease(x): return 1 - (1 - clamp(x)) ** 3
def smooth(x):
    v = clamp(x)
    return v * v * (3 - 2 * v)

def put(fr, im, x, y, o=1.0):
    if o <= 0: return
    if o < 1:
        im = im.copy()
        im.putalpha(im.getchannel('A').point(lambda v: int(v * o)))
    fr.paste(im, (int(x), int(y)), im)

def cursor(fr, x, y, size, color):
    """The typing caret: a bar as tall as the capitals."""
    ImageDraw.Draw(fr).rectangle((int(x), int(y + size * .14), int(x + max(4, size * .07)), int(y + size * 1.06)), fill=color)

def zoomed(im, z, bg):
    """The frame scaled by z about its centre, cropped (z > 1) or framed in bg (z < 1)."""
    w, h = int(W * z), int(H * z)
    big = im.resize((w, h), Image.BILINEAR)
    if z >= 1:
        return big.crop(((w - W) // 2, (h - H) // 2, (w - W) // 2 + W, (h - H) // 2 + H))
    out = bg.copy()
    out.paste(big, ((W - w) // 2, (H - h) // 2))
    return out

def typed_span(s, e):
    """When a spoken word's letters appear: from just before it starts, over most of its length."""
    return s - .04, max(.12, (e - s) * .9)

DOTTED = re.compile(r'^((?:[A-Za-z]\.){2,})([,!?;:]*)$')

def shown(word, display):
    """How a spoken word is written on screen: the job's own spellings first, then letters
    spelled with dots for the voice ("A.I.") written without them ("AI"). Punctuation after a
    word stays: "Habit-lee." is written "Habitly."."""
    if word in display: return display[word]
    core = word.rstrip(',.!?;:')
    if core in display: return display[core] + word[len(core):]
    m = DOTTED.match(word)
    if m: return m.group(1).replace('.', '') + m.group(2)
    return word

def wrap(words, size, width, weight=700, display=None, family='inter'):
    display = display or {}
    f = F(size, weight, family); lines = [[]]; cur = 0
    sp = f.getlength(' ')
    for w in words:
        l = f.getlength(shown(w, display))
        if lines[-1] and cur + sp + l > width:
            lines.append([]); cur = 0
        cur += (sp if lines[-1] else 0) + l
        lines[-1].append(w)
    return lines


# ---------- screens ----------
SHOT_W, SHOT_H = 1179, 2556   # a capture at iPhone size: 393x852 points at 3x
BAND = 165                    # the status bar drawn above a capture that has none
SCREEN_W, SCREEN_H = SHOT_W, SHOT_H + BAND
BEZEL = 34
PHONE_W = SCREEN_W + 2 * BEZEL
PHONE_H = SCREEN_H + 2 * BEZEL
CARD_TOP = 243  # where the swipe card starts in a deck capture (StockMatcherAI's layout)

def rounded_mask(size, r):
    m = Image.new('L', (size[0] * 2, size[1] * 2), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, m.width - 1, m.height - 1), r * 2, fill=255)
    return m.resize(size, Image.LANCZOS)

def cover(im, w, h):
    """Scales im to fill w x h, keeping the top (where the status bar is) and the centre."""
    s = max(w / im.width, h / im.height)
    if abs(s - 1) > 1e-3 or im.size != (w, h):
        im = im.resize((max(w, round(im.width * s)), max(h, round(im.height * s))), Image.LANCZOS)
    x = (im.width - w) // 2
    return im.crop((x, 0, x + w, h))

def fit(im, w, h):
    """A screenshot fitted to w x h. One close to the phone's shape fills it (cover); a tablet,
    desktop or old 16:9 phone screenshot is shown whole on a blurred copy of itself, instead of
    losing its sides."""
    if (im.height / im.width) / (h / w) >= .85:
        return cover(im, w, h)
    bg = cover(im, max(1, w // 8), max(1, h // 8)).filter(ImageFilter.GaussianBlur(6)).resize((w, h), Image.BILINEAR)
    bg = Image.blend(bg, Image.new('RGB', (w, h), (0, 0, 0)), .35)
    s = min(w / im.width, h / im.height)
    fg = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)
    bg.paste(fg, ((w - fg.width) // 2, (h - fg.height) // 2))
    return bg

def with_band(shot):
    """A capture with no status bar of its own gets one drawn above it."""
    top = shot.getpixel((SHOT_W // 2, 4))
    dark = sum(top) < 380
    ink = (255, 255, 255) if dark else (24, 14, 18)
    screen = Image.new('RGB', (SCREEN_W, SCREEN_H), top)
    screen.paste(shot, (0, BAND))
    d = ImageDraw.Draw(screen)
    d.text((120, 66), '9:41', font=F(50, 600), fill=ink)
    for i, h in enumerate((18, 26, 34, 42)):
        d.rounded_rectangle((SHOT_W - 250 + i * 18, 106 - h, SHOT_W - 238 + i * 18, 106), 3, fill=ink)
    d.rounded_rectangle((SHOT_W - 150, 72, SHOT_W - 76, 108), 10, fill=ink)
    return screen


# A customer's recording is read only as MP4/MOV from a local file. Left to guess, ffmpeg would
# also read a playlist dressed up as an .mp4, and follow it to other files on the machine.
SAFE_INPUT = ['-protocol_whitelist', 'file', '-f', 'mov']

def check_recording(path, longest=120):
    """Decodes a screen recording once, with a time limit, before it's used. Refuses a file that
    isn't a real MP4 or MOV, won't decode, or runs longer than `longest` seconds. Returns its
    length in seconds."""
    try:
        r = subprocess.run([FFMPEG, '-hide_banner', '-nostats', *SAFE_INPUT, '-i', path, '-t', str(longest + 1),
                            '-map', '0:v:0', '-f', 'null', '-'],
                           capture_output=True, encoding='utf-8', errors='replace', timeout=90)
    except subprocess.TimeoutExpired:
        raise ValueError('A screen recording took too long to read. Upload a shorter MP4 or MOV.')
    m = re.search(r'Duration: (\d+):(\d+):(\d+(?:\.\d+)?)', r.stderr)
    if r.returncode or not m:
        raise ValueError("A screen recording couldn't be read. Upload it as an MP4 or MOV.")
    secs = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    if secs > longest:
        raise ValueError(f'A screen recording is longer than {longest} seconds. Trim it and upload it again.')
    return secs


class Recording:
    """A screen recording, played at FPS and fitted to w x h. Reads forward and starts again
    if asked for an earlier moment; after the last frame it holds that frame."""
    def __init__(self, path, w, h):
        self.path, self.w, self.h = path, w, h
        self.proc, self.i, self.last = None, -1, None

    def _start(self):
        self.close()
        w, h = self.w, self.h
        vf = f'fps={FPS},scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}:(iw-{w})/2:0'
        self.proc = subprocess.Popen([FFMPEG, '-v', 'error', *SAFE_INPUT, '-i', self.path, '-vf', vf, '-f', 'rawvideo',
                                      '-pix_fmt', 'rgb24', '-'], stdout=subprocess.PIPE)
        self.i = -1

    def frame(self, t):
        want = max(0, int(t * FPS))
        if self.proc is None or want < self.i:
            self._start()
        n = self.w * self.h * 3
        while self.i < want:
            buf = self.proc.stdout.read(n)
            if len(buf) < n:
                self.i = want  # ended: hold the last frame
                break
            self.last = Image.frombytes('RGB', (self.w, self.h), buf)
            self.i += 1
        return self.last or Image.new('RGB', (self.w, self.h), (0, 0, 0))

    def close(self):
        if self.proc:
            self.proc.kill(); self.proc.wait(); self.proc = None


def video_length(path):
    """A recording's length in seconds (0 when it can't be read)."""
    r = subprocess.run([FFMPEG, '-hide_banner', *SAFE_INPUT, '-i', path], capture_output=True, encoding='utf-8', errors='replace')
    m = re.search(r'Duration: (\d+):(\d+):(\d+(?:\.\d+)?)', r.stderr)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0


class Screens:
    """The job's screens, prepared once for the drawn phone and for the hand photo.

    A screenshot taken on a phone has its own status bar, so it fills the screen. A capture
    with none (a browser at phone size, as StockMatcherAI's were) gets a drawn status bar on
    the phone and sits below the photo's notch in the hand."""
    def __init__(self, specs):
        self.specs = specs
        self.cache = {}
        self.readers = {}
        self.posters = {}  # key -> the moment of a recording that stands for it as a still

    def spec(self, key):
        if key not in self.specs: raise KeyError(f'unknown screen {key}')
        return self.specs[key]

    def is_video(self, key):
        return self.spec(key).get('kind') == 'video'

    def _open(self, key):
        k = ('open', key)
        if k not in self.cache:
            self.cache[k] = Image.open(self.spec(key)['path']).convert('RGB')
        return self.cache[k]

    def raw(self, key):
        """A capture without a status bar, at SHOT_W x SHOT_H."""
        k = ('raw', key)
        if k not in self.cache:
            im = self._open(key)
            if (im.height / im.width) / (SHOT_H / SHOT_W) < .85:
                im = fit(im, SHOT_W, SHOT_H)
            if im.width != SHOT_W:
                im = im.resize((SHOT_W, round(im.height * SHOT_W / im.width)), Image.LANCZOS)
            if im.height != SHOT_H:
                canvas = Image.new('RGB', (SHOT_W, SHOT_H), im.getpixel((SHOT_W // 2, im.height - 2)))
                canvas.paste(im.crop((0, 0, SHOT_W, min(SHOT_H, im.height))), (0, 0))
                im = canvas
            self.cache[k] = im
        return self.cache[k]

    def card(self, key):
        k = ('card', key)
        if k not in self.cache:
            im = Image.open(self.spec(key)['path']).convert('RGBA')
            im.putalpha(rounded_mask(im.size, 66))
            self.cache[k] = im
        return self.cache[k]

    def recording(self, key, owner):
        k = (key, owner)
        if k not in self.readers:
            self.readers[k] = Recording(self.spec(key)['path'], SCREEN_W, SCREEN_H)
        return self.readers[k]

    def length(self, key):
        k = ('length', key)
        if k not in self.cache:
            self.cache[k] = video_length(self.spec(key)['path'])
        return self.cache[k]

    def still_frame(self, key, at=None):
        """A screen as a still: the image, or a recording's frame at `at` seconds (by default the
        moment the ad first plays it, else half a second in)."""
        if self.is_video(key):
            at = self.posters.get(key, .5) if at is None else at
            k = ('first', key, round(at, 2))
            if k not in self.cache:
                r = Recording(self.spec(key)['path'], SCREEN_W, SCREEN_H)
                self.cache[k] = r.frame(at); r.close()
            return self.cache[k]
        return None

    def phone(self, key, frame=None, at=None):
        """The screen at SCREEN_W x SCREEN_H, without the island (the phone draws that)."""
        if frame is None:
            frame = self.still_frame(key, at)
            k = ('phone', key, round(self.posters.get(key, .5) if at is None else at, 2) if frame is not None else None)
            if k in self.cache: return self.cache[k]
        else:
            k = None
        spec = self.spec(key)
        if spec.get('status_bar', True) or spec.get('kind') == 'video':
            im = fit(frame if frame is not None else self._open(key), SCREEN_W, SCREEN_H)
        else:
            im = with_band(frame if frame is not None else self.raw(key))
        if k: self.cache[k] = im
        return im

    def busy_band(self, key, a, b):
        """A zoom band (shares of the screen's height) moved to the busiest stretch of the
        screen when the one asked for is nearly empty, so a zoom never fills the frame with
        blank background. Returns (a, b)."""
        g = self.phone(key).convert('L').resize((90, 300), Image.BILINEAR).filter(ImageFilter.FIND_EDGES)
        px = list(g.getdata())
        rows = [sum(px[y * 90 + 1:y * 90 + 89]) for y in range(1, 299)]  # the filter's border rows and columns are noise
        n, top = len(rows), max(0, min(len(rows) - 1, int(a * len(rows))))
        span = max(1, min(n - top, int((b - a) * n)))
        if sum(rows[top:top + span]) / span >= .3 * sum(rows) / n:
            return a, b
        best = max(range(n - span + 1), key=lambda i: sum(rows[i:i + span]))
        return round(best / n, 3), round((best + span) / n, 3)

    def hand(self, key, w, h, frame=None, at=None):
        """The screen for the hand photo's w x h screen box."""
        if frame is None:
            frame = self.still_frame(key, at)
            k = ('hand', key, w, h, round(self.posters.get(key, .5) if at is None else at, 2) if frame is not None else None)
            if k in self.cache: return self.cache[k]
        else:
            k = None
        spec = self.spec(key)
        if spec.get('status_bar', True) or spec.get('kind') == 'video':
            im = fit(frame if frame is not None else self._open(key), w, h)
        else:
            shot = frame if frame is not None else self.raw(key)
            sized = shot.resize((w, int(SHOT_H * w / SHOT_W)), Image.BILINEAR)
            im = Image.new('RGB', (w, h), shot.getpixel((SHOT_W // 2, 4)))
            im.paste(sized, (0, HAND_NOTCH))
        if k: self.cache[k] = im
        return im

    def icon(self, key, size):
        if not key or key not in self.specs: return None
        k = ('icon', key, size)
        if k not in self.cache:
            im = cover(self._open(key), size, size).convert('RGBA')
            im.putalpha(rounded_mask(im.size, int(size * .225)))
            self.cache[k] = im
        return self.cache[k]

    def close(self):
        for r in self.readers.values(): r.close()


# A view is what the phone shows at one moment:
#   ('static', key)                     a screen (a recording's frame at .5 s)
#   ('poster', key, t)                  a recording's frame at t seconds, as a still
#   ('card', base, card, dx, rot)       a card flying off a deck screen (dx: share of the width)
#   ('page', a, b, q[, a_t])            swiping from screen a to screen b, q from 0 to 1; a_t: the
#                                       moment of recording a to swipe away from
#   ('video', key, t, owner)            a recording, t seconds in

def view_keys(view):
    """The screens a view puts on the phone."""
    kind = view[0]
    if kind == 'card': return [view[1], view[2]]
    if kind == 'page':
        q = view[3]
        return [view[1]] if q <= 0 else [view[2]] if q >= 1 else [view[1], view[2]]
    return [view[1]]

def view_id(view):
    """A key for caching what a still view looks like, or None when it moves."""
    if view[0] == 'static': return ('static', view[1])
    if view[0] == 'poster': return ('poster', view[1], round(view[2], 2))
    return None

def _page_side(S, key, at, w=None, h=None):
    if at is not None and S.is_video(key):
        frame = S.recording(key, ('page-out', key)).frame(at)
        return S.phone(key, frame=frame) if w is None else S.hand(key, w, h, frame=frame)
    return S.phone(key) if w is None else S.hand(key, w, h)

def phone_view(S, view):
    kind = view[0]
    if kind == 'static':
        return S.phone(view[1])
    if kind == 'poster':
        return S.phone(view[1], at=view[2])
    if kind == 'card':
        _, base, card, dx, rot = view
        im = S.phone(base).copy()
        c = S.card(card)
        r = c.rotate(-rot, resample=Image.BILINEAR, expand=True)
        im.paste(r, ((SHOT_W - r.width) // 2 + int(dx * SHOT_W), BAND + CARD_TOP - (r.height - c.height) // 2), r)
        return im
    if kind == 'page':
        a, b, q = view[1:4]
        at = view[4] if len(view) > 4 else None
        if q <= 0: return _page_side(S, a, at)
        if q >= 1: return S.phone(b)
        off = int(q * SCREEN_W)
        im = Image.new('RGB', (SCREEN_W, SCREEN_H))
        im.paste(_page_side(S, a, at), (-off, 0))
        im.paste(S.phone(b), (SCREEN_W - off, 0))
        return im
    _, key, t, owner = view
    return S.phone(key, frame=S.recording(key, owner).frame(t))

SCREEN_MASK = None

def make_shell(screen, frame=True):
    """The phone: a black body, the screen with rounded corners, and the island. Without its
    frame (tests only), just the screen."""
    global SCREEN_MASK
    if SCREEN_MASK is None: SCREEN_MASK = rounded_mask((SCREEN_W, SCREEN_H), 136)
    im = Image.new('RGBA', (PHONE_W, PHONE_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if frame:
        d.rounded_rectangle((0, 0, PHONE_W - 1, PHONE_H - 1), 170, fill=(10, 6, 8, 255), outline=(84, 70, 76, 255), width=5)
    scr = screen.convert('RGBA')
    scr.putalpha(SCREEN_MASK)
    im.alpha_composite(scr, (BEZEL, BEZEL))
    if frame:
        d.rounded_rectangle((BEZEL + SHOT_W // 2 - 190, BEZEL + 36, BEZEL + SHOT_W // 2 + 190, BEZEL + 140), 52, fill=(0, 0, 0, 255))
    return im

def shell(S, view, frame=True):
    k = view_id(view)
    if k is None:
        return make_shell(phone_view(S, view), frame)
    k = ('shell', k, frame)
    if k not in S.cache:
        S.cache[k] = make_shell(phone_view(S, view), frame)
    return S.cache[k]

def draw_phone(fr, S, view, top, width, crop=None, room=0):
    """The original look's phone (legacy.py and the stills): draws it at `top`. crop = (y0, y1)
    as shares of the phone: zooms that band of the screen to the full width, centred in `room`."""
    src = shell(S, view)
    scale = width / PHONE_W
    if crop:
        y0, y1 = int(crop[0] * PHONE_H), int(crop[1] * PHONE_H)
        band = src.crop((BEZEL, y0, PHONE_W - BEZEL, y1))
        scale = width / band.width
        im = band.resize((width, int(band.height * scale)), Image.BILINEAR)
        im.putalpha(rounded_mask(im.size, 36))
        fr.paste(im, ((W - width) // 2, int(top + max(0, (room - im.height) / 2))), im)
        return
    visible = min(PHONE_H, int((H - top) / scale) + 2)
    band = src.crop((0, 0, PHONE_W, visible))
    im = band.resize((width, int(visible * scale)), Image.BILINEAR)
    fr.paste(im, ((W - width) // 2, int(top)), im)


# ---------- a hand holding the phone (tools/make_hand_asset.py) ----------
HAND_SCREEN = (216, 190, 700, 1255)  # the screen's box in hand-phone.png
HAND_NOTCH = 40    # keeps a capture's content below the photo's notch
HAND_TOP = 160     # the top of the phone in hand-phone.png
HAND_PIVOT = (560, 1500)  # the wrist end, so the phone turns the way a hand would

def hand_view(S, view, w, h):
    kind = view[0]
    if kind == 'static':
        return S.hand(view[1], w, h)
    if kind == 'poster':
        return S.hand(view[1], w, h, at=view[2])
    if kind == 'card':
        _, base, card, dx, rot = view
        shot = S.raw(base).copy()
        c = S.card(card)
        r = c.rotate(-rot, resample=Image.BILINEAR, expand=True)
        shot.paste(r, ((SHOT_W - r.width) // 2 + int(dx * SHOT_W), CARD_TOP - (r.height - c.height) // 2), r)
        return S.hand(base, w, h, frame=shot)
    if kind == 'page':
        a, b, q = view[1:4]
        at = view[4] if len(view) > 4 else None
        if q <= 0: return _page_side(S, a, at, w, h)
        if q >= 1: return S.hand(b, w, h)
        off = int(q * w)
        im = Image.new('RGB', (w, h))
        im.paste(_page_side(S, a, at, w, h), (-off, 0))
        im.paste(S.hand(b, w, h), (w - off, 0))
        return im
    _, key, t, owner = view
    return S.hand(key, w, h, frame=S.recording(key, owner).frame(t))

def hand_photo(S, soft):
    """hand-phone.png. Soft: the arm fades out towards the photo's bottom and right edges, where it
    leaves the photo, so a hand small enough to sit above the captions doesn't end in a hard line."""
    k = ('hand-phone', soft)
    if k not in S.cache:
        hand = Image.open(os.path.join(ASSETS, 'hand-phone.png')).convert('RGBA')
        if soft:
            w, h = hand.size
            down = Image.new('L', (1, h)); down.putdata([int(255 * smooth((h - 1 - y) / 300)) for y in range(h)])
            side = Image.new('L', (w, 1)); side.putdata([int(255 * smooth((w - 1 - x) / 70)) for x in range(w)])
            fade = ImageChops.multiply(down.resize((w, h)), side.resize((w, h)))
            hand.putalpha(ImageChops.multiply(hand.getchannel('A'), fade))
        S.cache[k] = hand
    return S.cache[k]

def hand_comp(S, view, frame=True, soft=False):
    """The hand photo with the screen behind the thumb. Without its frame (tests only), just the
    screen where the photo's screen is."""
    k = view_id(view)
    k = ('handcomp', k, frame, soft) if k else None
    if k and k in S.cache: return S.cache[k]
    hand = hand_photo(S, soft)
    x0, y0, x1, y1 = HAND_SCREEN
    w, h = x1 - x0 + 16, y1 - y0 + 16
    im = Image.new('RGBA', hand.size, (0, 0, 0, 0))
    if frame:
        im.paste(hand_view(S, view, w, h), (x0 - 8, y0 - 8))
        im.alpha_composite(hand)
    else:
        scr = hand_view(S, view, w, h).crop((8, 8, w - 8, h - 8)).convert('RGBA')
        scr.putalpha(rounded_mask(scr.size, 40))
        im.alpha_composite(scr, (x0, y0))
    if k: S.cache[k] = im
    return im

def draw_hand(fr, S, view, top, scale=1.0, dx=0, rot=0):
    """The original look's hand (legacy.py): draws it with the phone's top edge at `top`."""
    im = hand_comp(S, view)
    if rot: im = im.rotate(-rot, resample=Image.BILINEAR, center=HAND_PIVOT)
    im = im.resize((int(im.width * scale), int(im.height * scale)), Image.BILINEAR)
    fr.paste(im, (int((W - im.width) / 2 + dx), int(top - HAND_TOP * scale)), im)


# ---------- the phone, placed ----------
# For each kind of device: the screen's box in its image, and the image row of the device's top edge
GEOM = {'phone': ((BEZEL, BEZEL, BEZEL + SCREEN_W, BEZEL + SCREEN_H), 0),
        'hand': (HAND_SCREEN, HAND_TOP)}


class Placed:
    """Where device() put the screen: its whole box (screen) and the part left inside the clip
    (visible), in frame pixels."""
    def __init__(self, kind, screen, visible, scale):
        self.kind, self.screen, self.visible, self.scale = kind, screen, visible, scale

    def point(self, fx, fy):
        x0, y0, x1, y1 = self.screen
        return x0 + fx * (x1 - x0), y0 + fy * (y1 - y0)

    def shows(self, x, y):
        v = self.visible
        return bool(v) and v[0] <= x <= v[2] and v[1] <= y <= v[3]


def fit_scale(kind, top, bottom):
    """The scale that puts the device's top edge at top and the bottom of its screen at bottom."""
    (_, _, _, sy1), edge = GEOM[kind]
    return (bottom - top) / (sy1 - edge)

def _turn(x, y, deg, c):
    """(x, y) turned the way Image.rotate(deg) turns the image, about c."""
    a = math.radians(deg)
    dx, dy = x - c[0], y - c[1]
    return c[0] + dx * math.cos(a) + dy * math.sin(a), c[1] - dx * math.sin(a) + dy * math.cos(a)

def device(fr, S, view, kind, top, sc0, cx=W / 2, z=1.0, focus=(.5, .5), clip=(0, H), rot=0.0, dy=0.0,
           frame=True, fade=36, alpha=1.0):
    """Draws the phone (kind 'phone') or the hand holding it ('hand') showing `view`, with the
    device's top edge at `top` at scale sc0. z > 1 zooms in on `focus` (shares of the screen) and
    moves it towards the middle of the screen's space, phone and frame together; rows outside
    `clip` are cut off, fading out over `fade` pixels where the device is cut. Returns a Placed."""
    src = shell(S, view, frame) if kind == 'phone' else hand_comp(S, view, frame, soft=True)
    (sx0, sy0, sx1, sy1), edge = GEOM[kind]
    pivot = HAND_PIVOT if kind == 'hand' else (src.width / 2, src.height)
    if rot:
        src = src.rotate(-rot, resample=Image.BILINEAR, center=pivot)
    fpx, fpy = sx0 + focus[0] * (sx1 - sx0), sy0 + focus[1] * (sy1 - sy0)
    p1x, p1y = cx - src.width * sc0 / 2 + fpx * sc0, top + (fpy - edge) * sc0
    sc = sc0 * z
    k = clamp((z - 1) / .4)
    mid_y = top + ((sy0 + sy1) / 2 - edge) * sc0
    ox = p1x + (cx - p1x) * k - fpx * sc
    oy = p1y + (mid_y - p1y) * k - fpy * sc + dy
    corners = [(sx0, sy0), (sx1, sy0), (sx0, sy1), (sx1, sy1)]
    if rot:
        corners = [_turn(x, y, -rot, pivot) for x, y in corners]
    xs, ys = [ox + x * sc for x, _ in corners], [oy + y * sc for _, y in corners]
    screen = (min(xs), min(ys), max(xs), max(ys))
    fx0, fx1 = max(0.0, ox), min(float(W), ox + src.width * sc)
    fy0, fy1 = max(float(clip[0]), oy), min(float(clip[1]), oy + src.height * sc)
    if fx1 - fx0 >= 1 and fy1 - fy0 >= 1:
        size = (max(1, round(fx1 - fx0)), max(1, round(fy1 - fy0)))
        im = src.resize(size, Image.BILINEAR, box=((fx0 - ox) / sc, (fy0 - oy) / sc, (fx1 - ox) / sc, (fy1 - oy) / sc))
        cut_top, cut_bottom = fy0 > oy + .5, fy1 < oy + src.height * sc - .5
        if (fade and (cut_top or cut_bottom)) or alpha < 1:
            col = Image.new('L', (1, size[1]), 255)
            px = col.load()
            for y in range(size[1]):
                v = 1.0
                if cut_top and fade: v = min(v, y / fade)
                if cut_bottom and fade: v = min(v, (size[1] - 1 - y) / fade)
                px[0, y] = int(255 * clamp(v) * alpha)
            im.putalpha(ImageChops.multiply(im.getchannel('A'), col.resize(size)))
        fr.paste(im, (round(fx0), round(fy0)), im)
    v = (max(screen[0], 0), max(screen[1], clip[0]), min(screen[2], W), min(screen[3], clip[1]))
    return Placed(kind, screen, v if v[2] > v[0] and v[3] > v[1] else None, sc)


# ---------- an ad ----------
def background(theme):
    """The original background: the theme colour with a glow across the top."""
    bg = Image.new('RGB', (W, H), theme['bg'])
    g = Image.new('L', (W, H), 0)
    ImageDraw.Draw(g).ellipse((-260, -760, W + 260, 760), fill=255)
    bg.paste(Image.new('RGB', (W, H), theme['glow']), (0, 0), g.filter(ImageFilter.GaussianBlur(190)))
    return bg

def estimate_words(text, speed=1.0):
    """Word timings for a review strip, before any voice exists."""
    t, out = .1, []
    for w in text.split():
        d = (.16 + .052 * len(w)) / speed
        out.append({'w': w, 's': round(t, 3), 'e': round(t + d, 3)})
        t += d + .03 / speed
        if w[-1] in '.?!': t += .32 / speed
        elif w[-1] in ',;:': t += .16 / speed
    return out


def Ad(job, hook, words, S):
    """The ad for one hook, drawn by the job's template."""
    from . import legacy, templates
    if getattr(job, 'template', 'showcase') == 'original':
        return legacy.Ad(job, hook, words, S)
    return Cut(job, hook, words, S)


class Cut:
    """One ad: the hook, the body scenes and the end card on the voice's timeline. The template
    draws them; this keeps the timeline and draws what every template shares (the phone, captions,
    headings, taps), recording each frame's contents in self.trace when it's a list."""
    def __init__(self, job, hook, words, S):
        from . import templates
        self.job, self.hook, self.S, self.words = job, hook, S, words
        self.theme, self.display = job.theme, job.display
        self.fx = getattr(job, 'effects', {'sfx': False, 'type': False, 'camera': False})
        self.trace, self.debug, self._t = None, {}, None
        self.opening = job.opening
        self.end = words[-1]['e'] + 1.2  # the end card holds a moment after the last word, no longer
        scenes = [dict(kind='hook', say=hook['say'], screen=job.hook_screen(hook))]
        scenes += [dict(s, kind='body', index=n) for n, s in enumerate(job.body)]
        for s in scenes:
            if s.get('motion') == 'zoom' and not S.is_video(s['screen']):
                z = s.get('zoom') or [0, .3, 1, .7]
                a, b = (z[1], z[3]) if len(z) == 4 else (z[0], z[1])
                if S.busy_band(s['screen'], a, b) != (a, b):
                    s['zoom'] = list(S.busy_band(s['screen'], a, b))
        scenes.append(dict(kind='outro', say=job.cta['say']))
        i = 0
        for s in scenes:
            n = len(s['say'].split())
            s['a'], s['b'] = i, i + n
            i += n
        if i != len(words):
            raise ValueError(f'the voice has {len(words)} words but the script has {i}')
        self.scenes = scenes
        self.tpl = templates.make(getattr(job, 'template', 'showcase'), self)
        for j, s in enumerate(scenes):
            s['xf_in'] = self.tpl.xf(j) if j else 0
            if j == 0:
                s['t0'] = 0
            else:
                # The cut leads the scene's first word by the length of the transition, so the
                # scene has settled when the word lands, but never before the last word is out
                start, prev_end = words[s['a']]['s'], words[s['a'] - 1]['e']
                s['t0'] = min(start, max(prev_end + .04, start - s['xf_in'] * self.tpl.lead))
        for j, s in enumerate(scenes):
            s['t1'] = scenes[j + 1]['t0'] if j + 1 < len(scenes) else self.end + 1
            s['lines'] = self.caption_lines(s)
            self._clip(s)
            self._tap(s)
        first = scenes[1]
        if S.is_video(first['screen']):
            S.posters[first['screen']] = first['clip'][0]  # the opening ends on the frame the scene starts from
        self.tpl.ready()

    # ----- the timeline -----
    def _clip(self, s):
        """A recording's stretch for the scene (clip: [from, to] seconds), played fast or slow,
        within limits, to fill the scene."""
        if s['kind'] != 'body' or not self.S.is_video(s['screen']):
            return
        c = s.get('clip')
        if c and len(c) == 2 and c[1] > c[0]:
            s['rate'] = max(.5, min(2.0, (c[1] - c[0]) / max(.3, s['t1'] - s['t0'])))
            s['clip'] = [float(c[0]), float(c[1])]
        else:
            s['clip'], s['rate'] = [0.0, None], 1.0

    def rec_time(self, s, t):
        """Where scene s's recording is at time t."""
        c0, c1 = s.get('clip') or (0.0, None)
        at = c0 + max(0.0, t - s['t0']) * s.get('rate', 1.0)
        return min(at, c1) if c1 else at

    def _tap(self, s):
        """The tap a scene shows: on the word its line names something being tapped (the director's,
        or the first word like "tap" or "tick"), at the point on the screen it names."""
        if s['kind'] != 'body':
            return
        t = s.get('tap')
        n = s['b'] - s['a']
        if isinstance(t, dict) and 0 <= int(t.get('word', -1)) < n:
            word = int(t['word'])
        else:
            word = next((i for i in range(n) if TAP_WORD.match(self.words[s['a'] + i]['w'])), None)
            t = {} if word is not None else None
        at = (t or {}).get('at') or s.get('focus')
        if word is None or not at or len(at) != 2:
            s['tap'] = None
            return
        s['tap'] = {'word': word, 'at': (clamp(float(at[0])), clamp(float(at[1]))), 'press': bool((t or {}).get('press', True)),
                    't': self.words[s['a'] + word]['s']}

    def scene_at(self, t):
        for i, s in enumerate(self.scenes):
            if s['t0'] <= t < s['t1']:
                return i
        return None

    def view(self, s, t):
        key = s['screen']
        if self.S.is_video(key):
            return ('video', key, self.rec_time(s, t), id(s))
        return ('static', key)

    def poster(self, key, s=None):
        """A screen as a still; a recording at the moment scene s starts playing it."""
        if self.S.is_video(key):
            return ('poster', key, (s.get('clip') or [0])[0] if s else 0.0)
        return ('static', key)

    # ----- what every template draws -----
    def rec(self, kind, value):
        if self._t is not None:
            self._t.setdefault(kind, []).append(value)

    def device(self, fr, view, kind, top, sc0, **kw):
        p = device(fr, self.S, view, kind, top, sc0, frame=not self.debug.get('no_frame'), **kw)
        self.rec('device', {'kind': kind, 'screen': p.screen, 'visible': p.visible, 'keys': view_keys(view)})
        return p

    def caption_lines(self, s, size=None, width=None):
        """The scene's words grouped into caption lines, as (first, end) word indexes."""
        if s['kind'] != 'body': return []
        size, width = size or self.tpl.cap_size, width or self.tpl.cap_width
        f = F(size, self.tpl.cap_weight, self.tpl.body_font)
        lines = []; cur = s['a']; used = 0
        for i in range(s['a'], s['b']):
            w = shown(self.words[i]['w'], self.display)
            used += f.getlength(w + ' ')
            nxt = shown(self.words[i + 1]['w'], self.display) if i + 1 < s['b'] else ''
            if i == s['b'] - 1 or w[-1] in '.,?' or used + f.getlength(nxt) > width:
                lines.append((cur, i + 1)); cur = i + 1; used = 0
        # Never leave one word alone on a line: the line before gives it a companion
        for k in range(1, len(lines)):
            (a, b), (c, d) = lines[k - 1], lines[k]
            if d - c == 1 and b - a >= 3 and shown(self.words[b - 1]['w'], self.display)[-1] not in '.,?':
                lines[k - 1], lines[k] = (a, b - 1), (b - 1, d)
        return lines

    def line_at(self, s, t):
        """The caption line on screen at t, as (first, end), or None."""
        for a, b in s['lines']:
            end = self.words[b]['s'] if b < len(self.words) else 1e9
            if self.words[a]['s'] - .05 <= t < end:
                return a, b
        return None

    def word_on(self, i, t):
        return self.words[i]['s'] - .03 <= t < (self.words[i + 1]['s'] if i + 1 < len(self.words) else 1e9)

    def caption(self, fr, t, s, y=CAP_TOP, style=None):
        """The scene's spoken line, word by word, in the lower third. Not while the scene before is
        still on screen, so it never lands on the outgoing phone."""
        if self.debug.get('no_captions') or t < s['t0'] + s['xf_in']:
            return
        ln = self.line_at(s, t)
        if not ln:
            return
        rect = self.tpl.draw_caption(fr, t, s, ln, y, style or self.tpl.caption)
        if rect:
            self.rec('caption', rect)

    def head_span(self, s):
        """When a scene's heading appears: (start, duration, typed). Typing speeds up with a short
        scene so the whole heading is on screen at least half a second before the cut; when that
        would be faster than reads as typing, it fades in instead, and in a scene too short even
        for that it's there from the scene's first frame."""
        n = len(s.get('head') or '')
        a = s['t0'] + .1 + s['xf_in'] * .5
        last = s['t1'] - .5
        d = .05 + .032 * n
        if a + d > last:
            d = last - a
        if not self.fx['type'] or d < .3 or n / max(d, 1e-3) > 55:
            a = max(s['t0'], min(a, last - .25))
            return a, max(.001, min(.25, last - a)), False
        return a, d, True

    def heading(self, fr, s, t, x, y, size, color, family=None, weight=800, center=False, caret=None):
        """The scene's heading at (x, y), typed out or faded in (head_span)."""
        head = s.get('head') or ''
        if not head:
            return
        family = family or self.tpl.head_font
        size = fit_size(head, size, W - 2 * SAFE_X, weight, family=family)
        a, d, typed = self.head_span(s)
        if center:
            x = (W - F(size, weight, family).getlength(head)) / 2
        if typed:
            k = int(round(clamp((t - a) / d) * len(head)))
            if k:
                put(fr, sprite(head[:k], size, color, weight, family), x, y)
            if caret and a <= t < a + d + .7 and (t < a + d or (t * 2.2) % 1 < .55):
                cursor(fr, x + F(size, weight, family).getlength(head[:k]) + (6 if k else 0), y, size, caret)
            self.rec('head', (head[:k], 1.0 if k else 0.0, head))
        else:
            o = clamp((t - a) / d)
            put(fr, sprite(head, size, color, weight, family), x, y + (1 - ease(o)) * 18, o)
            self.rec('head', (head if o > 0 else '', o, head))

    def zoom_for(self, s, t, amount=1.22, snap=False):
        """How far a scene zooms in at t, and on what: a zoom scene's band, the point a tap lands on,
        or the point the line names. Eases in (or snaps, for fast cuts) and holds. (z, focus)."""
        if s.get('motion') == 'zoom' and s.get('zoom') and not self.S.is_video(s['screen']):
            z = s['zoom']
            a, b = (z[1], z[3]) if len(z) == 4 else (z[0], z[1])
            target = max(1.3, min(1.85, .75 / max(.12, b - a)))
            q = smooth((t - s['t0'] - .05) / .6) if not snap else (1.0 if t - s['t0'] > .5 else 0.0)
            return 1 + (target - 1) * q, (.5, (a + b) / 2)
        tap = s.get('tap')
        if tap:
            ts = tap['t']
            q = smooth((t - (ts - .45)) / .4) if not snap else (1.0 if t >= ts - .1 else 0.0)
            return 1 + (amount - 1) * q, tap['at']
        f = s.get('focus')
        if f and len(f) == 2:
            q = smooth((t - s['t0'] - .4) / .6) if not snap else (1.0 if t - s['t0'] > .6 else 0.0)
            return 1 + (amount - 1) * q, (clamp(f[0]), clamp(f[1]))
        return 1.0, (.5, .5)

    def tap_fx(self, fr, s, t, placed, color=None):
        """A finger tapping where the line says: the fingertip comes in and presses on the word, a
        ripple spreads, and a ring pulses round the spot. Works over screenshots and recordings."""
        tap = s.get('tap')
        if not tap or not placed or self.debug.get('no_taps'):
            return
        ts = tap['t']
        if not ts - .45 <= t <= ts + 1.1:
            return
        px, py = placed.point(*tap['at'])
        if not placed.shows(px, py):
            return
        r = max(20.0, (placed.screen[2] - placed.screen[0]) * .07)
        size = int(r * 8)
        layer = Image.new('RGBA', (size, size), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        c = size / 2
        accent = tuple(color or self.theme['accent'])
        # The ring pulses twice round the spot
        for start in (ts, ts + .45):
            q = (t - start) / .6
            if 0 <= q <= 1:
                rr = r * (1.1 + 2.2 * ease(q))
                d.ellipse((c - rr, c - rr, c + rr, c + rr), outline=accent + (int(230 * (1 - q)),), width=max(3, int(r * .18)))
        # The fingertip, where the line describes pressing: in from below and to the right, presses, then lifts away
        if tap['press'] and t < ts + .5:
            come = ease((t - (ts - .45)) / .4)
            lift = clamp((t - (ts + .15)) / .35)
            ox, oy = (1 - come) * r * 2.4 + lift * r * 1.2, (1 - come) * r * 3.2 + lift * r * 1.6
            press = .82 if ts - .04 <= t <= ts + .14 else 1.0
            fr_ = r * .92 * press
            o = int(205 * min(come, 1 - lift))
            if o > 0:
                sh = Image.new('RGBA', (size, size), (0, 0, 0, 0))
                ImageDraw.Draw(sh).ellipse((c + ox - fr_ + 4, c + oy - fr_ + 8, c + ox + fr_ + 4, c + oy + fr_ + 8), fill=(0, 0, 0, o // 2))
                layer.alpha_composite(sh.filter(ImageFilter.GaussianBlur(r * .3)))
                d = ImageDraw.Draw(layer)
                d.ellipse((c + ox - fr_, c + oy - fr_, c + ox + fr_, c + oy + fr_), fill=(255, 255, 255, o),
                          outline=(255, 255, 255, min(255, o + 40)), width=2)
        fr.paste(layer, (int(px - c), int(py - c)), layer)
        self.rec('tap', (px, py))

    # ----- frames -----
    def draw(self, s, t, fr, text=True):
        self.tpl.draw(s, t, fr, text)

    def frame(self, t):
        i = self.scene_at(t)
        if i is None:
            return self.frame(self.end - .05)
        if self.trace is not None:
            self._t = {'t': t, 'scene': i}
        try:
            return self.tpl.frame(i, t)
        finally:
            if self._t is not None:
                self.trace.append(self._t)
                self._t = None

    def sound_cues(self):
        """(time, sound, level) for this ad's few sound effects: see sfx.py. A body scene's `sfx`
        (from the director: [{sound}] on the scene's move, [{sound, word}] on a word counted from
        0 within the scene's line) replaces its defaults: a whoosh on a swipe or a change of
        screen, a tap where the scene shows one. The end card always lands on a hit. Nothing clicks
        under the voice."""
        cues, prev = [], None
        for s in self.scenes:
            if s['kind'] == 'body':
                move = s['t0'] + s['xf_in'] * .5 + {'swipe': .5, 'page': .45}.get(s['motion'], .1)
                if 'sfx' in s:
                    for c in s['sfx']:
                        if 'word' not in c:
                            cues.append((move, c['sound'], LEVELS[c['sound']]))
                        elif 0 <= c['word'] < s['b'] - s['a']:
                            at = self.words[s['a'] + c['word']]['s'] + (.05 if c['sound'] == 'tap' else 0)
                            cues.append((at, c['sound'], LEVELS[c['sound']]))
                else:
                    if s['motion'] in ('swipe', 'page') or s['screen'] != prev:
                        cues.append((move, 'whoosh', LEVELS['whoosh']))
                    if s.get('tap') and s['tap']['press']:
                        cues.append((s['tap']['t'] + .02, 'tap', LEVELS['tap']))
            if s['kind'] == 'outro':
                cues.append((s['t0'] + .25, 'hit', LEVELS['hit']))
            prev = s.get('screen') or prev
        return [c for c in cues if 0 <= c[0] < self.end]

    def review_times(self):
        """One moment per scene that shows it settled."""
        return [s['t1'] - .12 if s['kind'] == 'hook' else min(s['t1'] - .1, s['t0'] + max(1.2, (s['t1'] - s['t0']) * .8))
                for s in self.scenes]

    def strip(self, scale=.25):
        """A review strip: one frame from each scene, side by side."""
        tw, th = int(W * scale), int(H * scale)
        frames = [self.frame(t).resize((tw, th), Image.LANCZOS) for t in self.review_times()]
        gap = 10
        sh = Image.new('RGB', (len(frames) * (tw + gap) + gap, th + 2 * gap), (24, 18, 16))
        for i, im in enumerate(frames):
            sh.paste(im, (gap + i * (tw + gap), gap))
        return sh

    def encode(self, out, audio=None, music=None):
        """The video, with the voice levelled, the effects under it and the music bed (music.bed(),
        already ducked under the voice) under both, then a limiter for the peaks."""
        n = int(self.end * FPS)
        cmd = [FFMPEG, '-y', '-hide_banner', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
               '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-']
        from . import sfx
        fx_wav = sfx.track(self.sound_cues(), self.end, out + '.sfx.wav') if audio and self.fx['sfx'] and sfx.available() else None
        if audio:
            cmd += ['-i', audio]
            chain, mix = ['[1:a]loudnorm=I=-16:TP=-1.5:LRA=11,apad[v]'], ['[v]']
            k = 2
            if fx_wav:
                cmd += ['-i', fx_wav]; chain.append(f'[{k}:a]volume=0.35,apad[s]'); mix.append('[s]'); k += 1
            if music:
                cmd += ['-i', music]; chain.append(f'[{k}:a]apad[m]'); mix.append('[m]'); k += 1
            if len(mix) > 1:
                chain.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0,alimiter=limit=0.84:level=disabled[a]")
            else:
                chain[-1] = '[1:a]loudnorm=I=-16:TP=-1.5:LRA=11,apad[a]'
            cmd += ['-filter_complex', ';'.join(chain), '-map', '0:v', '-map', '[a]']
        cmd += ['-t', f'{n / FPS:.3f}', '-c:v', 'libx264', '-preset', 'medium', '-crf', '18', '-pix_fmt', 'yuv420p']
        if audio:
            cmd += ['-c:a', 'aac', '-b:a', '192k', '-ar', '44100']
        cmd += ['-movflags', '+faststart', out]
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        try:
            for i in range(n):
                p.stdin.write(self.frame(i / FPS).tobytes())
        finally:
            p.stdin.close()
            try:
                p.wait(timeout=300)
            except subprocess.TimeoutExpired:
                p.kill(); p.wait()
            if fx_wav and os.path.exists(fx_wav): os.remove(fx_wav)
        if p.returncode:
            raise RuntimeError(f'ffmpeg failed with code {p.returncode} for {out}')
        return round(n / FPS, 2)


# ---------- stills ----------
def _button(fr, theme, label, cx, y, bw, bh, size, family='inter'):
    btn = Image.new('RGBA', (bw, bh), (0, 0, 0, 0))
    ImageDraw.Draw(btn).rounded_rectangle((0, 0, bw - 1, bh - 1), int(bh * .3), fill=theme['accent'] + (255,))
    put(fr, btn, cx - bw / 2, y)
    lab = sprite(label, fit_size(label, size, bw - 60, family=family), theme['on'], 700, family)
    put(fr, lab, cx - lab.width / 2, y + (bh - lab.height) / 2)

def still(job, hook, S, size='9x16'):
    """An image ad: the hook, one benefit line, the phone with the real screen, the button."""
    th = job.theme
    fam = getattr(job, 'font', 'inter')
    width, height = (W, H) if size == '9x16' else (W, 1350)
    fr = Image.new('RGB', (width, height), th['bg'])
    g = Image.new('L', (width, height), 0)
    ImageDraw.Draw(g).ellipse((-260, -760, width + 260, int(height * .4)), fill=255)
    fr.paste(Image.new('RGB', (width, height), th['glow']), (0, 0), g.filter(ImageFilter.GaussianBlur(190)))
    words = hook['say'].split()
    top, fs = (SAFE_T, 92) if size == '9x16' else (78, 84)
    lines = wrap(words, fs, width - 2 * SAFE_X, display=job.display, family=fam)
    while len(lines) > 3:
        fs -= 6; lines = wrap(words, fs, width - 2 * SAFE_X, display=job.display, family=fam)
    n_q = hook.get('accent_from', next((n for n, w in enumerate(words) if w[-1] in '.?'), len(words) - 1) + 1) - 1
    y = top; i = 0; f = F(fs, 700, fam)
    for line in lines:
        x = SAFE_X
        for w in line:
            word = shown(w, job.display)
            put(fr, sprite(word, fs, th['accent'] if i > n_q else th['text'], 700, fam), x, y)
            x += f.getlength(word + ' '); i += 1
        y += int(fs * 1.14)
    y += 14
    benefit = job.benefit(hook)
    if benefit:
        for line in wrap(benefit.split(), 42, width - 2 * SAFE_X, 500, family=fam)[:2]:
            put(fr, sprite(' '.join(line), 42, th['accent'], 500, fam), SAFE_X, y)
            y += 54
    if job.disclaimer:
        put(fr, sprite(job.disclaimer, fit_size(job.disclaimer, 30, width - 2 * SAFE_X, 500, family=fam), th['text'], 500, fam), SAFE_X, y + 4)
        y += 40
    key = job.still_screen(hook)
    if size == '9x16':
        draw_phone(fr, S, ('static', key), y + 26, 640)
        _button(fr, th, job.cta['button'], width / 2, SAFE_B - 112, 800, 112, 46, fam)
    else:
        # The phone runs off the bottom edge; the button sits over its lower half
        layer = Image.new('RGBA', (W, H), (0, 0, 0, 0))
        draw_phone(layer, S, ('static', key), 0, 560)
        ph = layer.crop((0, 0, W, height - y - 36))
        fr.paste(ph, (0, y + 36), ph)
        _button(fr, th, job.cta['button'], width / 2, height - 60 - 100, 740, 100, 42, fam)
    return fr
