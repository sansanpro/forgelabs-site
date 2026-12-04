"""How an ad looks: one class per template, each drawing the hook, the body scenes and the end card
on the timeline render.Cut keeps.

    showcase  the phone (or a hand holding it) swiping through the app under the hook, a heading
              typed over each scene, word-timed captions on a pill, zooms that go in and back out
    demo      a fast-cut demo: the hook flashes through the app's screens, hard cuts, punch-ins
              that snap to what each line names, words that pop in as they're said
    problem   problem, then the fix: the hook alone on a plain background, the brand colour wiping
              in with the app, a tick by each thing it does
    compare   before and after: the old way struck out beside the app under the hook, then the
              app's side takes over the frame
    features  top features, numbered: a big number and title for each beat, phones sliding in
              one after another
    ugc       made like a creator's video: a hand holding the phone over a recording, moving as
              hands do, outlined captions, the customer's own selfie clip as the opener if given

Every template keeps the rules in render.py's docstring; tests/test_render_checks.py renders each
one and checks them frame by frame.
"""
import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .render import (CAP_TOP, CAP_W, H, PHONE_W, SAFE_B, SAFE_T, SAFE_X, VIEW_B, W, F, Recording, background, clamp,
                     cursor, ease, fit_scale, fit_size, put, shown, smooth, sprite, typed_span, wrap, zoomed)


class Template:
    key = ''
    caption = 'pill'            # pill | word | tiktok | bar: see draw_caption
    cap_size, cap_width, cap_weight = 48, CAP_W, 700
    lead = 1.0                  # how much of the transition into a scene comes before its first word
    heads = True                # whether body scenes show their headings

    def __init__(self, ad):
        self.ad, self.job, self.th = ad, ad.job, ad.theme
        self.head_font = getattr(ad.job, 'font', 'inter')
        self.body_font = getattr(ad.job, 'body_font', 'inter')
        self._bg = {}

    def ready(self):
        """Called once the timeline is built."""

    def xf(self, j):
        """How long the change into scene j takes, in seconds."""
        return .25

    # ----- backgrounds -----
    def base(self, s):
        return self.bg('glow')

    def bg(self, name):
        if name not in self._bg:
            self._bg[name] = self.make_bg(name)
        return self._bg[name]

    def make_bg(self, name):
        return background(self.th)

    # ----- frames -----
    def frame(self, i, t):
        ad = self.ad
        s = ad.scenes[i]
        fr = self.base(s).copy()
        self.draw(s, t, fr)
        if i > 0 and s['xf_in'] and t < s['t0'] + s['xf_in']:
            # The scene going out leaves its words behind, so two sets of text never stack
            prev = ad.scenes[i - 1]
            o = self.base(prev).copy()
            self.draw(prev, t, o, text=False)
            fr = self.mix(o, fr, smooth((t - s['t0']) / s['xf_in']), i)
        return fr

    def mix(self, o, fr, k, i):
        return Image.blend(o, fr, k)

    def draw(self, s, t, fr, text=True):
        {'hook': self.hook, 'body': self.body, 'outro': self.outro}[s['kind']](fr, s, t, text)

    def hook(self, fr, s, t, text=True):
        raise NotImplementedError

    def body(self, fr, s, t, text=True):
        raise NotImplementedError

    def outro(self, fr, s, t, text=True):
        self.end_card(fr, s, t)

    # ----- shared pieces -----
    def hook_words(self, s, size, width, max_lines=3, family=None, weight=700):
        """The hook wrapped to at most max_lines, shrinking as needed: (lines, size)."""
        family = family or self.head_font
        words = s['say'].split()
        lines = wrap(words, size, width, weight, self.ad.display, family)
        while len(lines) > max_lines and size > 40:
            size -= 6
            lines = wrap(words, size, width, weight, self.ad.display, family)
        return lines, size

    def accent_from(self, s):
        """The index of the hook's last word in the text colour; the rest is in the accent."""
        words = s['say'].split()
        return self.ad.hook.get('accent_from', next((n for n, w in enumerate(words) if w[-1] in '.?'), len(words) - 1) + 1) - 1

    def hook_text(self, fr, s, t, x0, y0, size, lines, reveal=None, family=None, weight=700, center=False,
                  colors=None, lh=1.14):
        """Draws the hook: all at once (the default, for viewers with the sound off), typed as it's
        said, or each word rising in as it's said. Returns the bottom of the text."""
        ad, th = self.ad, self.th
        family = family or self.head_font
        f = F(size, weight, family)
        reveal = reveal or ('all' if ad.job.hook_reveal == 'all' else 'type' if ad.fx['type'] else 'rise')
        text_c, accent_c = colors or (th['text'], th['accent'])
        n_q = self.accent_from(s)
        y, i = y0, s['a']
        caret = (x0, y0, text_c)
        for line in lines:
            words = [shown(w, ad.display) for w in line]
            x = (W - f.getlength(' '.join(words))) / 2 if center else x0
            for word in words:
                st = ad.words[i]['s']
                col = accent_c if (i - s['a']) > n_q else text_c
                if reveal == 'all':
                    put(fr, sprite(word, size, col, weight, family), x, y)
                elif reveal == 'type':
                    a, d = typed_span(st, ad.words[i]['e'])
                    k = int(round(clamp((t - a) / d) * len(word)))
                    if k:
                        put(fr, sprite(word[:k], size, col, weight, family), x, y)
                        caret = (x + f.getlength(word[:k]) + 6, y, col)
                else:
                    q = ease((t - st + .06) / .24)
                    if q > 0:
                        put(fr, sprite(word, size, col, weight, family), x, y + (1 - q) * 26, min(1, q * 1.4))
                x += f.getlength(word + ' ')
                i += 1
            y += int(size * lh)
        if reveal == 'type':
            last = ad.words[s['b'] - 1]
            busy = ad.words[s['a']]['s'] - .04 <= t <= sum(typed_span(last['s'], last['e']))
            if busy or (t * 2.2) % 1 < .55:  # solid while typing, blinking while waiting
                cursor(fr, caret[0], caret[1], size, caret[2])
        return y

    def draw_caption(self, fr, t, s, ln, y, style):
        """The caption line ln = (first, end) at y. Returns the box it covers.

        pill    a dark pill, the word being said in the highlight colour
        word    big words that pop in one by one as they're said, the current one in the accent
        tiktok  white words with a black outline, the current one in the highlight colour
        bar     a full-width band, left-aligned"""
        ad, th = self.ad, self.th
        a, b = ln
        words = [shown(ad.words[i]['w'], ad.display) for i in range(a, b)]
        fam, wt, size = self.body_font, self.cap_weight, self.cap_size
        f = F(size, wt, fam)
        asc, desc = f.getmetrics()
        total = f.getlength(' '.join(words))
        if style == 'pill':
            ph = int(size * 1.84)
            x = (W - total) / 2
            pill = Image.new('RGBA', (int(total + 72), ph), (0, 0, 0, 0))
            ImageDraw.Draw(pill).rounded_rectangle((0, 0, pill.width - 1, ph - 1), int(ph * .39), fill=th['panel'] + (240,))
            put(fr, pill, x - 36, y)
            box = (x - 36, y, x - 36 + pill.width, y + ph)
            ty = y + (ph - asc - desc) / 2
            for i, w in zip(range(a, b), words):
                put(fr, sprite(w, size, th['highlight'] if ad.word_on(i, t) else th['panel_text'], wt, fam), x, ty)
                x += f.getlength(w + ' ')
            return box
        if style == 'bar':
            ph = int(size * 1.9)
            band = Image.new('RGBA', (W, ph), th['panel'] + (228,))
            put(fr, band, 0, y)
            x, ty = SAFE_X + 8, y + (ph - asc - desc) / 2
            for i, w in zip(range(a, b), words):
                put(fr, sprite(w, size, th['highlight'] if ad.word_on(i, t) else th['panel_text'], wt, fam), x, ty)
                x += f.getlength(w + ' ')
            return (0, y, W, y + ph)
        if style == 'tiktok':
            stroke = max(4, size // 9)
            x = (W - total) / 2
            for i, w in zip(range(a, b), words):
                col = th['highlight'] if ad.word_on(i, t) else (255, 255, 255)
                put(fr, sprite(w, size, col, wt, fam, stroke=stroke), x - stroke, y - stroke)
                x += f.getlength(w + ' ')
            return ((W - total) / 2 - stroke, y - stroke, (W + total) / 2 + stroke, y + asc + desc + stroke)
        # word: each word pops in as it's said
        x = (W - total) / 2
        for i, w in zip(range(a, b), words):
            q = clamp((t - (ad.words[i]['s'] - .05)) / .12)
            if q > 0:
                col = th['accent'] if ad.word_on(i, t) else th['text']
                put(fr, sprite(w, size, (0, 0, 0), wt, fam), x + 3, y + 5 + (1 - q) * 16, .35 * q)
                put(fr, sprite(w, size, col, wt, fam), x, y + (1 - q) * 16, q)
            x += f.getlength(w + ' ')
        return ((W - total) / 2, y, (W + total) / 2, y + asc + desc + 8)

    def end_card(self, fr, s, t, bg_colors=None, button=None):
        """The original end card: the icon, the name, a line or two, the button, any disclaimer."""
        ad, th, job = self.ad, self.th, self.job
        text_c, line_c = bg_colors or (th['text'], th['accent'])
        fam = self.head_font
        p = ease((t - s['t0']) / .45)
        icon = ad.S.icon(job.icon, 170)
        y = 372
        if icon:
            y = 282
            if bg_colors:  # on a coloured card the icon could vanish into it: a light tile behind it
                tile = Image.new('RGBA', (194, 194), (0, 0, 0, 0))
                ImageDraw.Draw(tile).rounded_rectangle((0, 0, 193, 193), 46, fill=(255, 255, 255, 235))
                put(fr, tile, (W - 194) / 2, y - 12 + (1 - p) * 26, p)
            put(fr, icon, (W - icon.width) / 2, y + (1 - p) * 26, p)
            y += icon.height + 30
        title = fit_size(job.name, 108 if not icon else 96, W - 2 * SAFE_X, 800, family=fam)
        rows = [(job.name, title, text_c, 800)]
        for l in job.cta['lines']:
            rows.append((l, fit_size(l, 50, W - 2 * SAFE_X, 600, family=fam), line_c, 600))
        for txt, size, col, wg in rows:
            im = sprite(txt, size, col, wg, fam)
            put(fr, im, (W - im.width) / 2, y + (1 - p) * 26, p)
            y += int(size * 1.34)
        self.button(fr, s, t, max(760, y + 40), *(button or ()))
        if job.disclaimer:
            q = ease((t - s['t0'] - .25) / .4)
            d = sprite(job.disclaimer, fit_size(job.disclaimer, 34, W - 2 * SAFE_X, 500, family=self.body_font), text_c, 500, self.body_font)
            put(fr, d, (W - d.width) / 2, SAFE_B - 60, q)

    def button(self, fr, s, t, by, fill=None, label_c=None, bw=860, bh=148):
        th = self.th
        q = ease((t - s['t0'] - .25) / .4)
        btn = Image.new('RGBA', (bw, bh), (0, 0, 0, 0))
        ImageDraw.Draw(btn).rounded_rectangle((0, 0, bw - 1, bh - 1), 40, fill=tuple(fill or th['accent']) + (255,))
        put(fr, btn, (W - bw) / 2, by + (1 - q) * 30, q)
        label = self.job.cta['button']
        lab = sprite(label, fit_size(label, 50, bw - 70, family=self.body_font), label_c or th['on'], 700, self.body_font)
        put(fr, lab, (W - lab.width) / 2, by + (bh - lab.height) / 2 + (1 - q) * 30, q)


class Showcase(Template):
    """The original look with its problems fixed: the hand (or the drawn phone) already swiping on
    frame one under the hook, then each scene with its heading typed at the top, the phone in the
    middle and the captions below it."""
    key = 'showcase'

    def __init__(self, ad):
        super().__init__(ad)
        self.kind = 'hand' if ad.job.opening['style'] == 'hand' else 'phone'

    def xf(self, j):
        s = self.ad.scenes[j]
        if s.get('motion') in ('swipe', 'page'):
            return 0  # the swipe is the transition
        return .3 if self.ad.fx['camera'] else .2

    def mix(self, o, fr, k, i):
        if self.ad.fx['camera']:  # zoom through: the old scene rushes past the viewer, the new one settles in
            bg = self.bg('glow')
            o, fr = zoomed(o, 1 + .12 * k, bg), zoomed(fr, .93 + .07 * k, bg)
        return Image.blend(o, fr, k)

    # ----- the hook -----
    def cold_open(self, fr, s, t, top):
        """Already moving on frame one: up to two swipes while the hook is spoken, the first under
        way at t=0, ending on the first scene's screen. Card swipes use cutouts (StockMatcherAI);
        page swipes work with any screens."""
        ad = self.ad
        op = ad.opening
        sway = math.sin(t * 2.3) * .5
        q1, q2 = smooth((t + .15) / .5), smooth((t - 1.0) / .45)
        shots = op['screens']
        if op['motion'] == 'card':
            (b, c), (c1, c2) = shots[:2], op['cards'][:2]
            second = q1 >= 1 and t >= 1.0
            view = ('card', c, c2, 1.25 * q2, 16 * q2) if second else ('card', b, c1, 1.25 * q1, 16 * q1)
            if q2 >= 1: view = ('static', c)
            nudge = q1 * (1 - q1) + q2 * (1 - q2)
        else:
            first = next(x for x in ad.scenes if x['kind'] == 'body')
            stills = [ad.poster(k, first) if k == first['screen'] else ad.poster(k) for k in shots]
            if len(stills) >= 3:
                a, b, c = stills[-3:]
                view = page(b, c, q2) if q1 >= 1 and t >= 1.0 else page(a, b, q1)
                nudge = q1 * (1 - q1) + q2 * (1 - q2)
            elif len(stills) == 2:
                view, nudge = page(stills[0], stills[1], q1), q1 * (1 - q1)
            else:
                view, nudge = stills[0], 0
        if self.kind == 'hand':
            return ad.device(fr, view, 'hand', top, .95, cx=W / 2 + nudge * 40 + sway * 5, rot=nudge * 5 + sway)
        return ad.device(fr, view, 'phone', top, 640 / PHONE_W)

    def hook(self, fr, s, t, text=True):
        ad = self.ad
        lines, size = self.hook_words(s, 96, W - 2 * SAFE_X)
        lh = int(size * 1.14)
        ptop = SAFE_T + len(lines) * lh + 46
        if ad.opening['style'] in ('hand', 'phone'):
            self.cold_open(fr, s, t, ptop)
        else:
            p = ease((t - .02) / .5)
            ad.device(fr, ad.poster(s['screen'], self.first_body()), 'phone', ptop + (1 - p) * 120, 640 / PHONE_W)
        if text:
            self.hook_text(fr, s, t, SAFE_X, SAFE_T, size, lines)

    def first_body(self):
        return next(x for x in self.ad.scenes if x['kind'] == 'body')

    # ----- a body scene -----
    def body(self, fr, s, t, text=True):
        ad, th = self.ad, self.th
        t0, cam = s['t0'], ad.fx['camera']
        head = s.get('head') or ''
        if text and head:
            ad.heading(fr, s, t, SAFE_X, SAFE_T, 74 if len(head) < 27 else 62, th['text'], caret=th['accent'])
        top = SAFE_T + 104
        sc0 = fit_scale(self.kind, top, VIEW_B)
        clip = (top - 14 if head else 0, VIEW_B)  # a zoomed phone is cut off above the captions
        motion = s['motion']
        if motion in ('swipe', 'page'):
            if motion == 'swipe':
                sign = 1 if s.get('dir', 'right') == 'right' else -1
                q = smooth((t - t0 - .15) / .7)
                view = ('card', s['screen'], s['card'], sign * 1.25 * q, sign * 16 * q)
            else:
                sign = 1
                q = smooth((t - t0 - .15) / .6)
                prev = ad.scenes[s['index']] if s['index'] > 0 else None  # scenes[0] is the hook
                frm = s['from']
                at = ad.rec_time(prev, prev['t1']) if prev and prev.get('screen') == frm and ad.S.is_video(frm) else None
                view = ('page', frm, s['screen'], q) + ((at,) if at is not None else ())
            wob = q * (1 - q)
            p = ad.device(fr, view, self.kind, top, sc0, cx=W / 2 + sign * wob * 40, rot=sign * wob * 5 if self.kind == 'hand' else 0)
        else:
            z, focus = ad.zoom_for(s, t, 1.18) if cam or motion == 'zoom' else (1.0, (.5, .5))
            if motion == 'zoom' and cam:
                # In, hold, then back out before the next scene
                z = 1 + (z - 1) * (1 - smooth((t - (s['t1'] - .55)) / .5))
            rise = ease((t - t0) / max(.2, s['xf_in'] or .3))
            rot = math.sin(t * 2.3) * .5 if self.kind == 'hand' and z == 1 else 0
            p = ad.device(fr, ad.view(s, t), self.kind, top + (1 - rise) * 60, sc0, z=z, focus=focus,
                          clip=clip if z > 1.001 else (0, H), rot=rot)
        ad.tap_fx(fr, s, t, p)
        if text:
            ad.caption(fr, t, s)

    def outro(self, fr, s, t, text=True):
        self.end_card(fr, s, t)


def page(a, b, q):
    """A swipe from still view a to still view b."""
    if q <= 0: return a
    if q >= 1: return b
    if a[0] == 'poster':
        return ('page', a[1], b[1], q, a[2])
    return ('page', a[1], b[1], q)

# ---------- shared drawing for the templates below ----------
def gradient(size, c1, c2, glow=None):
    """A diagonal two-colour background, with a soft glow of `glow` towards the top right."""
    w, h = size
    g = np.clip(.35 * np.linspace(0, 1, w)[None, :] + .65 * np.linspace(0, 1, h)[:, None], 0, 1)[..., None]
    im = Image.fromarray((np.array(c1, float) * (1 - g) + np.array(c2, float) * g).astype(np.uint8), 'RGB')
    if glow:
        m = Image.new('L', size, 0)
        ImageDraw.Draw(m).ellipse((w * .35, -h * .25, w * 1.35, h * .45), fill=150)
        im.paste(Image.new('RGB', size, glow), (0, 0), m.filter(ImageFilter.GaussianBlur(160)))
    return im


def check_mark(fr, cx, cy, r, fill, ink):
    d = ImageDraw.Draw(fr)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=fill)
    w = max(3, int(r * .28))
    d.line((cx - r * .45, cy + r * .02, cx - r * .12, cy + r * .36, cx + r * .48, cy - r * .32), fill=ink, width=w, joint='curve')


def cross_mark(fr, cx, cy, r, fill, ink):
    d = ImageDraw.Draw(fr)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=fill)
    w, k = max(3, int(r * .26)), r * .38
    d.line((cx - k, cy - k, cx + k, cy + k), fill=ink, width=w)
    d.line((cx - k, cy + k, cx + k, cy - k), fill=ink, width=w)


def label(fr, text, x, y, size, color, family, bg=None, o=1.0, center=False):
    """A short label in capitals, on a pill when bg is given. Returns its width."""
    im = sprite(text.upper(), size, color, 800, family)
    pad = int(size * .7) if bg else 0
    w = im.width + 2 * pad
    if center:
        x = (W - w) / 2
    if bg:
        pill = Image.new('RGBA', (int(w), int(size * 1.9)), (0, 0, 0, 0))
        ImageDraw.Draw(pill).rounded_rectangle((0, 0, pill.width - 1, pill.height - 1), pill.height // 2, fill=tuple(bg) + (255,))
        put(fr, pill, x, y, o)
    put(fr, im, x + pad, y + (size * 1.9 - im.height) / 2 + 2 if bg else y, o)
    return w


def wobble(t, seed=0.0):
    """Smooth, irregular movement in -1..1, like a hand that isn't quite still."""
    return (math.sin(t * 1.7 + seed) * .6 + math.sin(t * 3.1 + seed * 2.3) * .3 + math.sin(t * 5.3 + seed * .7) * .1)


class Demo(Template):
    """A fast-cut demo: hard cuts on every line, punch-ins that snap to what the line names, words
    that pop in as they're said, no slow zooms. The hook flashes through the app's screens."""
    key = 'demo'
    caption, cap_size, cap_weight, cap_width = 'word', 64, 800, 900
    lead = 0.0
    heads = False  # the words on screen are the line itself
    TOP = 196

    def xf(self, j):
        return 0  # hard cuts

    def make_bg(self, name):
        th = self.th
        if name == 'end':
            return gradient((W, H), th['accent'], th['accent2'])
        return gradient((W, H), th['bg'], th['bg2'], th['glow'])

    def base(self, s):
        return self.bg('end' if s['kind'] == 'outro' else 'main')

    def hook(self, fr, s, t, text=True):
        ad = self.ad
        first = self.first_body()
        shots = [ad.poster(k, first) if k == first['screen'] else ad.poster(k) for k in ad.opening['screens']]
        # Cuts every 0.4 s through the screens, landing on the first scene's screen as the hook ends
        n = len(shots)
        step = max(.35, min(.6, s['t1'] / max(1, n)))
        i = min(n - 1, int(t / step))
        cut = t - i * step
        z = 1.0 + .07 * (1 - clamp(cut / .14))  # each cut lands with a small punch
        sc0 = fit_scale('phone', self.TOP, VIEW_B)
        ad.device(fr, shots[i], 'phone', self.TOP, sc0, z=z, clip=(0, VIEW_B))
        if text:
            lines, size = self.hook_words(s, 76, W - 2 * SAFE_X, 3, weight=800)
            self.hook_text(fr, s, t, SAFE_X, CAP_TOP, size, lines, reveal='rise', weight=800, center=True, lh=1.08)

    def body(self, fr, s, t, text=True):
        ad = self.ad
        t0 = s['t0']
        z, focus = ad.zoom_for(s, t, 1.38, snap=True)
        z *= 1.0 + .06 * (1 - clamp((t - t0) / .13))  # the cut lands with a punch
        sc0 = fit_scale('phone', self.TOP, VIEW_B)
        p = ad.device(fr, ad.view(s, t), 'phone', self.TOP, sc0, z=z, focus=focus, clip=(0, VIEW_B))
        ad.tap_fx(fr, s, t, p)
        if text:
            ad.caption(fr, t, s)

    def outro(self, fr, s, t, text=True):
        th = self.th
        self.end_card(fr, s, t, bg_colors=(th['on'], th['on']), button=(th['on'], th['accent']))

    def first_body(self):
        return next(x for x in self.ad.scenes if x['kind'] == 'body')


class Problem(Template):
    """Problem, then the fix: the hook on a plain background with nothing else on screen, then the
    brand colour wipes in with the app solving it, a tick by each thing it does."""
    key = 'problem'
    caption, cap_size, cap_weight = 'bar', 46, 700
    TOP = SAFE_T + 112

    def xf(self, j):
        return .5 if j == 1 else .25

    def make_bg(self, name):
        th = self.th
        if name == 'plain':
            return Image.new('RGB', (W, H), (246, 244, 240) if th['style'] == 'dark' else (24, 24, 27))
        return gradient((W, H), th['bg'], th['bg2'], th['glow'])

    def base(self, s):
        return self.bg('plain' if s['kind'] == 'hook' else 'main')

    def mix(self, o, fr, k, i):
        if i != 1:
            return Image.blend(o, fr, k)
        # The fix arrives: a circle in the brand colour grows from the middle of the screen
        r = 1150 * ease(k)
        m = Image.new('L', (W, H), 0)
        ImageDraw.Draw(m).ellipse((W / 2 - r, H * .45 - r, W / 2 + r, H * .45 + r), fill=255)
        out = o.copy()
        out.paste(fr, (0, 0), m)
        if 0 < k < 1:
            ring = Image.new('RGBA', (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(ring).ellipse((W / 2 - r, H * .45 - r, W / 2 + r, H * .45 + r), outline=self.th['accent'] + (255,), width=14)
            out.paste(ring, (0, 0), ring)
        return out

    def hook(self, fr, s, t, text=True):
        th = self.th
        ink = (28, 26, 30) if th['style'] == 'dark' else (240, 238, 234)
        soft = (120, 116, 112) if th['style'] == 'dark' else (150, 146, 142)
        if not text:
            return
        label(fr, 'Sound familiar?', SAFE_X, SAFE_T, 34, soft, self.body_font)
        lines, size = self.hook_words(s, 92, W - 2 * SAFE_X, 5, weight=800)
        top = SAFE_T + (SAFE_B - SAFE_T - len(lines) * size * 1.12) / 2
        bottom = self.hook_text(fr, s, t, SAFE_X, top, size, lines, reveal='rise', weight=800, colors=(ink, ink), lh=1.12)
        # A scribble under the hook once it's all been said
        last = self.ad.words[s['b'] - 1]
        q = ease((t - last['e']) / .35)
        if q > 0:
            d = ImageDraw.Draw(fr)
            x1 = SAFE_X + (W - 2 * SAFE_X) * .55 * q
            d.line((SAFE_X, bottom + 6, x1, bottom - 2), fill=(214, 64, 52), width=10)

    def body(self, fr, s, t, text=True):
        ad, th = self.ad, self.th
        head = s.get('head') or ''
        if text and head:
            pop = ease((t - s['t0'] - s['xf_in'] * .6) / .3)
            if pop > 0:
                check_mark(fr, SAFE_X + 30, SAFE_T + 40, 30 * (.6 + .4 * pop), th['accent'], th['on'])
            ad.heading(fr, s, t, SAFE_X + 80, SAFE_T + 2, 64 if len(head) < 24 else 54, th['text'], caret=th['accent'])
        sc0 = fit_scale('phone', self.TOP, VIEW_B)
        z, focus = ad.zoom_for(s, t, 1.22)
        rise = ease((t - s['t0']) / max(.25, s['xf_in']))
        p = ad.device(fr, ad.view(s, t), 'phone', self.TOP + (1 - rise) * 50, sc0, z=z, focus=focus,
                      clip=(self.TOP - 16, VIEW_B) if z > 1.001 else (0, H))
        ad.tap_fx(fr, s, t, p)
        if text:
            ad.caption(fr, t, s)

    def outro(self, fr, s, t, text=True):
        th = self.th
        q = ease((t - s['t0']) / .4)
        label(fr, 'Fixed', 0, 196, 34, th['on'], self.body_font, bg=th['accent'], o=q, center=True)
        self.end_card(fr, s, t)


class Compare(Template):
    """Before and after: the hook over a split screen, the old way struck out on one side and the
    app on the other; then the app's side takes over the frame for the rest of the ad."""
    key = 'compare'
    caption, cap_size, cap_weight = 'pill', 46, 700
    heads = False
    TOP = SAFE_T + 96

    def xf(self, j):
        return .5 if j == 1 else .25

    def make_bg(self, name):
        th = self.th
        main = gradient((W, H), th['bg'], th['bg2'], th['glow'])
        if name == 'split':
            grey = Image.new('RGB', (W // 2, H), tuple(int(v * .5 + 40) for v in (sum(th['bg']) // 3,) * 3))
            main.paste(grey, (0, 0))
        return main

    def base(self, s):
        return self.bg('split' if s['kind'] == 'hook' else 'main')

    def mix(self, o, fr, k, i):
        if i != 1:
            return Image.blend(o, fr, k)
        # The app's half takes over: the line between them slides to the left edge
        x = int(W / 2 * (1 - ease(k)))
        out = fr.copy()
        out.paste(o.crop((0, 0, x, H)), (0, 0))
        if x > 0:
            ImageDraw.Draw(out).rectangle((x - 3, 0, x + 3, H), fill=self.th['accent'])
        return out

    def before_line(self):
        return (self.job.compare or {}).get('before') or 'Doing it the hard way'

    def hook(self, fr, s, t, text=True):
        ad, th = self.ad, self.th
        first = next(x for x in ad.scenes if x['kind'] == 'body')
        sc0 = fit_scale('phone', self.TOP + 40, VIEW_B) * .86
        rise = ease((t - .05) / .5)
        ad.device(fr, ad.poster(first['screen'], first), 'phone', self.TOP + 40 + (1 - rise) * 80, sc0, cx=W * .75)
        ImageDraw.Draw(fr).rectangle((W / 2 - 3, 0, W / 2 + 3, H), fill=th['accent'])
        if not text:
            return
        grey_ink = (232, 230, 228)
        label(fr, 'Before', SAFE_X, SAFE_T, 34, grey_ink, self.body_font)
        label(fr, 'After', W / 2 + 40, SAFE_T, 34, th['on'], self.body_font, bg=th['accent'])
        words = self.before_line().split()
        lines = wrap(words, 54, W / 2 - SAFE_X - 30, 700, None, self.head_font)[:5]
        y = SAFE_T + 140
        for line in lines:
            put(fr, sprite(' '.join(line), 54, grey_ink, 700, self.head_font), SAFE_X, y)
            y += 66
        cross_mark(fr, SAFE_X + 34, y + 50, 34, (214, 64, 52), (255, 255, 255))
        # The old way gets struck out as the hook is said
        q = ease((t - .3) / 1.2)
        d = ImageDraw.Draw(fr)
        yy = SAFE_T + 140 + 33
        for line in lines:
            lw = F(54, 700, self.head_font).getlength(' '.join(line))
            d.line((SAFE_X - 6, yy, SAFE_X - 6 + (lw + 12) * q, yy), fill=(214, 64, 52), width=7)
            yy += 66
        hl, size = self.hook_words(s, 64, W - 2 * SAFE_X, 3, weight=800)
        self.hook_text(fr, s, t, SAFE_X, CAP_TOP, size, hl, reveal='rise', weight=800, center=True, lh=1.1)

    def body(self, fr, s, t, text=True):
        ad, th = self.ad, self.th
        if text:
            label(fr, f'With {self.job.name}', 0, SAFE_T, 32, th['on'], self.body_font, bg=th['accent'], center=True)
        sc0 = fit_scale('phone', self.TOP, VIEW_B)
        z, focus = ad.zoom_for(s, t, 1.25)
        p = ad.device(fr, ad.view(s, t), 'phone', self.TOP, sc0, z=z, focus=focus, clip=(self.TOP - 12, VIEW_B) if z > 1.001 else (0, H))
        ad.tap_fx(fr, s, t, p)
        if text:
            ad.caption(fr, t, s)

    def outro(self, fr, s, t, text=True):
        th, job = self.th, self.job
        q = ease((t - s['t0']) / .45)
        y, pw, ph = 300, 450, 250
        for x, fill in ((SAFE_X, (70, 70, 76)), (W - SAFE_X - pw, th['accent'])):
            panel = Image.new('RGBA', (pw, ph), (0, 0, 0, 0))
            ImageDraw.Draw(panel).rounded_rectangle((0, 0, pw - 1, ph - 1), 36, fill=tuple(fill) + (255,))
            put(fr, panel, x, y, q)
        if q > .5:
            cross_mark(fr, SAFE_X + 56, y + 56, 26, (214, 64, 52), (255, 255, 255))
            check_mark(fr, W - SAFE_X - pw + 56, y + 56, 26, th['on'], th['accent'])
            yy = y + 104
            for line in wrap(self.before_line().split(), 32, pw - 48, 600, None, self.body_font)[:3]:
                put(fr, sprite(' '.join(line), 32, (225, 225, 228), 600, self.body_font), SAFE_X + 24, yy)
                yy += 40
            put(fr, sprite(job.name, fit_size(job.name, 48, pw - 48, 800, family=self.head_font), th['on'], 800, self.head_font),
                W - SAFE_X - pw + 24, y + 110)
        title = fit_size(job.name, 96, W - 2 * SAFE_X, 800, family=self.head_font)
        im = sprite(job.name, title, th['text'], 800, self.head_font)
        put(fr, im, (W - im.width) / 2, 580 + (1 - q) * 20, q)
        self.button(fr, s, t, 760)


class Features(Template):
    """Top features, numbered: each scene is one beat with a big number and its title, the phones
    sliding in one after another like a carousel."""
    key = 'features'
    caption, cap_size, cap_weight = 'pill', 44, 700
    TOP = 214

    def xf(self, j):
        s = self.ad.scenes[j]
        return .4 if s['kind'] == 'body' and s['index'] > 0 else .3

    def make_bg(self, name):
        th = self.th
        return gradient((W, H), th['bg'], th['bg2'], th['glow'])

    def base(self, s):
        return self.bg('main')

    def mix(self, o, fr, k, i):
        s = self.ad.scenes[i]
        if s['kind'] == 'body' and s['index'] > 0:  # the next feature pushes the last one off to the left
            out = Image.new('RGB', (W, H))
            out.paste(o, (int(-W * k), 0))
            out.paste(fr, (int(W * (1 - k)), 0))
            return out
        return Image.blend(o, fr, k)

    def hook(self, fr, s, t, text=True):
        ad, th = self.ad, self.th
        lines, size = self.hook_words(s, 88, W - 2 * SAFE_X, 3)
        top = SAFE_T + len(lines) * int(size * 1.14) + 50
        first = next(x for x in ad.scenes if x['kind'] == 'body')
        rise = ease((t - .05) / .55)
        ad.device(fr, ad.poster(first['screen'], first), 'phone', top + (1 - rise) * 140, 600 / PHONE_W)
        if text:
            self.hook_text(fr, s, t, SAFE_X, SAFE_T, size, lines)

    def body(self, fr, s, t, text=True):
        ad, th = self.ad, self.th
        n = s['index'] + 1
        sc0 = fit_scale('phone', self.TOP, VIEW_B)
        z, focus = ad.zoom_for(s, t, 1.22)
        p = ad.device(fr, ad.view(s, t), 'phone', self.TOP, sc0, z=z, focus=focus, clip=(0, VIEW_B))
        ad.tap_fx(fr, s, t, p)
        if not text:
            return
        # The beat's number and title, in the lower third, then the spoken line under them
        num = sprite(str(n), 132, th['accent'], 800, self.head_font)
        put(fr, num, SAFE_X - 6, CAP_TOP - 40)
        head = s.get('head') or ''
        if head:
            ad.heading(fr, s, t, SAFE_X + num.width + 10, CAP_TOP - 4, 52 if len(head) < 22 else 44, th['text'])
        ad.caption(fr, t, s, y=CAP_TOP + 92)
        # One dot per feature, the current one filled
        total = len([x for x in ad.scenes if x['kind'] == 'body'])
        d = ImageDraw.Draw(fr)
        x0 = W - SAFE_X - total * 30
        for k in range(total):
            c = th['accent'] if k == s['index'] else th['muted']
            d.ellipse((x0 + k * 30, CAP_TOP + 30, x0 + k * 30 + 16, CAP_TOP + 46), fill=c)

    def outro(self, fr, s, t, text=True):
        ad, th, job = self.ad, self.th, self.job
        q = ease((t - s['t0']) / .45)
        heads = [x.get('head') for x in ad.scenes if x['kind'] == 'body' and x.get('head')][:4]
        y = 300
        for k, h in enumerate(heads, 1):
            put(fr, sprite(str(k), 52, th['accent'], 800, self.head_font), SAFE_X + 20, y + (1 - q) * 20, q)
            put(fr, sprite(h, fit_size(h, 44, W - 2 * SAFE_X - 100, 600, family=self.body_font), th['text'], 600, self.body_font),
                SAFE_X + 90, y + 8 + (1 - q) * 20, q)
            y += 76
        title = fit_size(job.name, 92, W - 2 * SAFE_X, 800, family=self.head_font)
        im = sprite(job.name, title, th['text'], 800, self.head_font)
        put(fr, im, (W - im.width) / 2, y + 40, q)
        self.button(fr, s, t, max(760, y + 190))


class UGC(Template):
    """Made like a creator's video: a hand holding the phone over a real screen recording, moving
    slightly as hands do, plain captions with an outline, hard cuts, and the customer's own selfie
    clip as the opener when there is one. No AI people: real screens, a real hand photo."""
    key = 'ugc'
    caption, cap_size, cap_weight = 'tiktok', 58, 800
    lead = 0.0
    heads = False
    TOP = 150

    def xf(self, j):
        return 0

    def make_bg(self, name):
        th = self.th
        return gradient((W, H), th['bg'], th['bg2'], th['glow'])

    def base(self, s):
        return self.bg('main')

    def selfie_frame(self, t):
        """The customer's selfie clip at t, filling the frame (its sound isn't used)."""
        S = self.ad.S
        if 'selfie' not in S.readers:
            S.readers['selfie'] = Recording(self.job.selfie, W, H)  # closed with the screens
        return S.readers['selfie'].frame(t)

    def held(self, fr, view, t, s=None):
        ad = self.ad
        sc0 = fit_scale('hand', self.TOP, VIEW_B - 14)
        z, focus = ad.zoom_for(s, t, 1.2) if s else (1.0, (.5, .5))
        return ad.device(fr, view, 'hand', self.TOP + wobble(t, 1) * 7, sc0, cx=W / 2 + wobble(t, 2) * 8, rot=wobble(t, 3) * 1.4,
                         z=z, focus=focus, clip=(0, VIEW_B) if z > 1.001 else (0, H))

    def hook(self, fr, s, t, text=True):
        ad = self.ad
        if self.job.selfie:
            fr.paste(self.selfie_frame(t), (0, 0))
        else:
            first = next(x for x in ad.scenes if x['kind'] == 'body')
            self.held(fr, ad.poster(first['screen'], first), t)
        if text:
            lines, size = self.hook_words(s, 62, W - 2 * SAFE_X, 3, family=self.body_font, weight=800)
            ln = None
            for a, b in self.hook_lines(s, lines):
                if ad.words[a]['s'] - .05 <= t:
                    ln = (a, b)
            if ln:
                self.draw_caption(fr, t, s, ln, CAP_TOP, 'tiktok')

    def hook_lines(self, s, lines):
        out, i = [], s['a']
        for line in lines:
            out.append((i, i + len(line)))
            i += len(line)
        return out

    def body(self, fr, s, t, text=True):
        ad = self.ad
        p = self.held(fr, ad.view(s, t), t, s)
        ad.tap_fx(fr, s, t, p)
        if text:
            ad.caption(fr, t, s)

    def outro(self, fr, s, t, text=True):
        th, job = self.th, self.job
        q = ease((t - s['t0']) / .4)
        icon = self.ad.S.icon(job.icon, 200)
        y = 420
        if icon:
            put(fr, icon, (W - icon.width) / 2, y + (1 - q) * 20, q)
            y += 240
        line = f'Get {job.name}'
        im = sprite(line, fit_size(line, 96, W - 2 * SAFE_X, 800, family=self.body_font), (255, 255, 255), 800, self.body_font,
                    stroke=6)
        put(fr, im, (W - im.width) / 2, y + (1 - q) * 20, q)
        self.button(fr, s, t, y + 190, fill=(255, 255, 255), label_c=(20, 20, 24))


TEMPLATES = {'showcase': Showcase, 'demo': Demo, 'problem': Problem, 'compare': Compare, 'features': Features, 'ugc': UGC}



def make(key, ad):
    return TEMPLATES.get(key, Showcase)(ad)
