"""How an ad looks: one class per template, each drawing the hook, the body scenes and the end card
on the timeline render.Cut keeps.

    showcase  the phone (or a hand holding it) swiping through the app under the hook, a heading
              typed over each scene, word-timed captions on a pill, zooms that go in and back out

Every template keeps the rules in render.py's docstring; tests/test_render_checks.py renders each
one and checks them frame by frame.
"""
import math

from PIL import Image, ImageDraw

from .render import (CAP_TOP, CAP_W, H, PHONE_W, SAFE_B, SAFE_T, SAFE_X, VIEW_B, W, F, background, clamp, cursor,
                     ease, fit_scale, fit_size, put, shown, smooth, sprite, typed_span, wrap, zoomed)


class Template:
    key = ''
    caption = 'pill'            # pill | word | tiktok | bar: see draw_caption
    cap_size, cap_width, cap_weight = 48, CAP_W, 700
    lead = 1.0                  # how much of the transition into a scene comes before its first word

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

    def end_card(self, fr, s, t, bg_colors=None):
        """The original end card: the icon, the name, a line or two, the button, any disclaimer."""
        ad, th, job = self.ad, self.th, self.job
        text_c, line_c = bg_colors or (th['text'], th['accent'])
        fam = self.head_font
        p = ease((t - s['t0']) / .45)
        icon = ad.S.icon(job.icon, 170)
        y = 372
        if icon:
            y = 282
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
        self.button(fr, s, t, max(760, y + 40))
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

TEMPLATES = {'showcase': Showcase}


def make(key, ad):
    return TEMPLATES.get(key, Showcase)(ad)
