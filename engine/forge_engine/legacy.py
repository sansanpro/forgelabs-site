"""The original look: StockMatcherAI's renderer as it shipped, kept unchanged so tests/test_golden.py
can check the shared drawing code (screens, the hand, the phone, fonts) still reproduces the approved
x2 ad. Only a job with "template": "original" uses it; the Studio never offers it, because it has the
problems the templates fix (captions over the phone, a zoom that drops the phone's frame).
"""
import math
import os
import subprocess

from PIL import Image, ImageDraw, ImageFilter

from .render import (FFMPEG, FPS, H, LEVELS, SAFE_B, SAFE_T, SAFE_X, TAP_WORD, W, F, clamp, cursor, draw_hand,
                     draw_phone, ease, fit_size, put, shown, smooth, sprite, typed_span, wrap, zoomed)

def background(theme):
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


class Ad:
    def __init__(self, job, hook, words, S):
        self.job, self.hook, self.S = job, hook, S
        self.theme = job.theme
        self.display = job.display
        self.bg = background(self.theme)
        self.words = words
        self.end = words[-1]['e'] + 1.2  # the end card holds a moment after the last word, no longer
        scenes = [dict(kind='hook', say=hook['say'], screen=job.hook_screen(hook))]
        scenes += [dict(s, kind='body') for s in job.body]
        for s in scenes:
            if s.get('motion') == 'zoom' and S.spec(s['screen']).get('kind') != 'video':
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
        for j, s in enumerate(scenes):
            s['t0'] = 0 if j == 0 else words[s['a']]['s']
        for j, s in enumerate(scenes):
            s['t1'] = scenes[j + 1]['t0'] if j + 1 < len(scenes) else self.end + 1
            s['lines'] = self.caption_lines(s)
        self.scenes = scenes
        self.opening = job.opening
        self.hand = self.opening['style'] == 'hand'
        self.fx = getattr(job, 'effects', {'sfx': False, 'type': False, 'camera': False})

    def caption_lines(self, s):
        """The scene's words grouped into caption lines, as (first, end) word indexes."""
        if s['kind'] == 'hook': return []
        f = F(48, 700)
        lines = []; cur = s['a']; width = 0
        for i in range(s['a'], s['b']):
            w = shown(self.words[i]['w'], self.display)
            width += f.getlength(w + ' ')
            nxt = shown(self.words[i + 1]['w'], self.display) if i + 1 < s['b'] else ''
            if i == s['b'] - 1 or w[-1] in '.,?' or width + f.getlength(nxt) > 860:
                lines.append((cur, i + 1)); cur = i + 1; width = 0
        # Never leave one word alone on a line: the line before gives it a companion
        for k in range(1, len(lines)):
            (a, b), (c, d) = lines[k - 1], lines[k]
            if d - c == 1 and b - a >= 3 and shown(self.words[b - 1]['w'], self.display)[-1] not in '.,?':
                lines[k - 1], lines[k] = (a, b - 1), (b - 1, d)
        return lines

    def caption(self, fr, t, s):
        # Word-timed, in the safe zone, over the phone
        size = 48; f = F(size, 700)
        for a, b in s['lines']:
            end = self.words[b]['s'] if b < len(self.words) else 1e9
            if self.words[a]['s'] - .05 <= t < end:
                words = [shown(self.words[i]['w'], self.display) for i in range(a, b)]
                total = f.getlength(' '.join(words))
                x = (W - total) / 2; y = SAFE_B - 92
                pill = Image.new('RGBA', (int(total + 72), 88), (0, 0, 0, 0))
                ImageDraw.Draw(pill).rounded_rectangle((0, 0, pill.width - 1, 87), 34, fill=(20, 10, 16, 240))
                put(fr, pill, x - 36, y - 13)
                for i, w in zip(range(a, b), words):
                    on = self.words[i]['s'] - .03 <= t < (self.words[i + 1]['s'] if i + 1 < len(self.words) else 1e9)
                    put(fr, sprite(w, size, self.theme['highlight'] if on else (255, 255, 255)), x, y)
                    x += f.getlength(w + ' ')
                return

    def cold_open(self, fr, s, t, top):
        """Already moving on frame one: two swipes while the hook is spoken, the first under way
        at t=0. Card swipes use cutouts (StockMatcherAI); page swipes work with any screens."""
        op = self.opening
        sway = math.sin(t * 2.3) * .5
        q1, q2 = smooth((t + .15) / .5), smooth((t - 1.0) / .45)
        second = q1 >= 1 and t >= 1.0
        if op['motion'] == 'card':
            (b, c), (c1, c2) = op['screens'][:2], op['cards'][:2]
            view = ('card', c, c2, 1.25 * q2, 16 * q2) if second else ('card', b, c1, 1.25 * q1, 16 * q1)
            if q2 >= 1: view = ('static', c)
        else:
            a, b, c = op['screens'][:3]
            view = ('page', b, c, q2) if second else ('page', a, b, q1)
        nudge = q1 * (1 - q1) + q2 * (1 - q2)  # the hand moves with each swipe
        if self.hand:
            draw_hand(fr, self.S, view, top, .95, dx=nudge * 40 + sway * 5, rot=nudge * 5 + sway)
        else:
            draw_phone(fr, self.S, view, top, 640)

    def hook_frame(self, fr, s, t, text=True):
        th = self.theme
        words = s['say'].split()
        size = 96
        lines = wrap(words, size, W - 2 * SAFE_X, display=self.display)
        while len(lines) > 3:
            size -= 6; lines = wrap(words, size, W - 2 * SAFE_X, display=self.display)
        lh = int(size * 1.14)
        ptop = SAFE_T + len(lines) * lh + 46
        if self.opening['style'] in ('hand', 'phone'):
            self.cold_open(fr, s, t, ptop)
        else:
            p = ease((t - .02) / .5)
            draw_phone(fr, self.S, self.view(s, t), ptop + (1 - p) * 120, 640)
        if not text: return
        y = SAFE_T; i = s['a']; f = F(size)
        n_q = self.hook.get('accent_from', next((n for n, w in enumerate(words) if w[-1] in '.?'), len(words) - 1) + 1) - 1
        whole = self.job.hook_reveal == 'all'
        typing = self.fx['type'] and not whole
        caret = (SAFE_X, SAFE_T, th['text'])  # where the caret sits: after the last letter typed
        for line in lines:
            x = SAFE_X
            for w in line:
                st = self.words[i]['s']
                col = th['accent'] if (i - s['a']) > n_q else th['text']
                word = shown(w, self.display)
                if whole:
                    put(fr, sprite(word, size, col), x, y)
                elif typing:
                    a, d = typed_span(st, self.words[i]['e'])
                    k = int(round(clamp((t - a) / d) * len(word)))
                    if k:
                        part = word[:k]
                        put(fr, sprite(part, size, col), x, y)
                        caret = (x + f.getlength(part) + 6, y, col)
                else:
                    q = ease((t - st + .06) / .24)
                    if q > 0: put(fr, sprite(word, size, col), x, y + (1 - q) * 26, min(1, q * 1.4))
                x += f.getlength(word + ' '); i += 1
            y += lh
        if typing:
            last = self.words[s['b'] - 1]
            busy = self.words[s['a']]['s'] - .04 <= t <= sum(typed_span(last['s'], last['e']))
            if busy or (t * 2.2) % 1 < .55:  # solid while typing, blinking while waiting
                cursor(fr, caret[0], caret[1], size, caret[2])

    def view(self, s, t):
        key = s['screen']
        if self.S.spec(key).get('kind') == 'video':
            return ('video', key, max(0, t - s['t0']), id(s))
        return ('static', key)

    def body_frame(self, fr, s, t, text=True):
        th = self.theme; t0 = s['t0']
        p = ease((t - t0) / .35)
        head = (s.get('head') or '') if text else ''
        if head:
            size = fit_size(head, 74 if len(head) < 27 else 62, W - 2 * SAFE_X)
            if self.fx['type']:
                a, d = self.head_span(s)
                k = int(round(clamp((t - a) / d) * len(head)))
                if k: put(fr, sprite(head[:k], size, th['text']), SAFE_X, SAFE_T)
                if a <= t < a + d + .7 and (t < a + d or (t * 2.2) % 1 < .55):
                    cursor(fr, SAFE_X + F(size).getlength(head[:k]) + (6 if k else 0), SAFE_T, size, th['accent'])
            else:
                put(fr, sprite(head, size, th['text']), SAFE_X, SAFE_T + (1 - p) * 20, p)
        motion = s['motion']
        top = SAFE_T + 118
        # A slow push-in across the scene, so nothing ever sits perfectly still
        push = smooth((t - t0) / max(.5, s['t1'] - t0)) * .07 if self.fx['camera'] else 0
        if motion in ('swipe', 'page'):
            if motion == 'swipe':
                sign = 1 if s.get('dir', 'right') == 'right' else -1
                q = smooth((t - t0 - .15) / .7)
                view = ('card', s['screen'], s['card'], sign * 1.25 * q, sign * 16 * q)
            else:
                sign = 1
                q = smooth((t - t0 - .15) / .6)
                view = ('page', s['from'], s['screen'], q)
            if self.hand:
                draw_hand(fr, self.S, view, top, 1.15, dx=sign * q * (1 - q) * 40, rot=sign * q * (1 - q) * 5)
            else:
                draw_phone(fr, self.S, view, top, 680)
        elif motion == 'zoom':
            z = s.get('zoom') or [0, .3, 1, .7]
            a, b = (z[1], z[3]) if len(z) == 4 else (z[0], z[1])
            top = SAFE_T + 110
            view = ('static', s['screen']) if self.S.spec(s['screen']).get('kind') != 'video' else self.view(s, t)
            if self.fx['camera']:
                # Zoom in from the whole screen to the band, hold, then pull back out before the next scene
                q = smooth((t - t0 - .05) / .6) * (1 - smooth((t - (s['t1'] - .55)) / .5))
                zw = s.get('zoom_w', 948)
                draw_phone(fr, self.S, view, top, int(640 + (zw - 640) * q), crop=(a * q, 1 - (1 - b) * q), room=SAFE_B - 110 - top)
            else:
                q = smooth((t - t0 - .05) / .5)
                w = int(s.get('zoom_w', 948) * (.86 + .14 * q))
                draw_phone(fr, self.S, view, top, w, crop=(a, b), room=SAFE_B - 110 - top)
        else:
            p2 = ease((t - t0) / .45)
            if self.hand:
                draw_hand(fr, self.S, self.view(s, t), top + (1 - p2) * 90 - push * 260, 1.15 * (1 + push), rot=math.sin(t * 2.3) * .5)
            else:
                draw_phone(fr, self.S, self.view(s, t), top + (1 - p2) * 90 - push * 120, int(680 * (1 + push)))
        if text: self.caption(fr, t, s)

    def outro_frame(self, fr, s, t, text=True):
        th = self.theme; t0 = s['t0']; job = self.job
        p = ease((t - t0) / .45)
        icon = self.S.icon(job.icon, 170)
        y = 372
        if icon:
            y = 282
            put(fr, icon, (W - icon.width) / 2, y + (1 - p) * 26, p)
            y += icon.height + 30
        title_size = fit_size(job.name, 108 if not icon else 96, W - 2 * SAFE_X, 800)
        rows = [(job.name, title_size, th['text'], 800)]
        for l in job.cta['lines']:
            rows.append((l, fit_size(l, 50, W - 2 * SAFE_X, 600), th['accent'], 600))
        for txt, size, col, wg in rows:
            im = sprite(txt, size, col, wg)
            put(fr, im, (W - im.width) / 2, y + (1 - p) * 26, p)
            y += int(size * 1.34)
        q = ease((t - t0 - .25) / .4)
        bw, bh = 860, 148
        by = max(760, y + 40)
        btn = Image.new('RGBA', (bw, bh), (0, 0, 0, 0))
        ImageDraw.Draw(btn).rounded_rectangle((0, 0, bw - 1, bh - 1), 40, fill=th['accent'] + (255,))
        put(fr, btn, (W - bw) / 2, by + (1 - q) * 30, q)
        label = job.cta['button']
        lab = sprite(label, fit_size(label, 50, bw - 70), th['on'], 700)
        put(fr, lab, (W - lab.width) / 2, by + (bh - lab.height) / 2 + (1 - q) * 30, q)
        if job.disclaimer:
            d = sprite(job.disclaimer, fit_size(job.disclaimer, 34, W - 2 * SAFE_X, 500), th['text'], 500)
            put(fr, d, (W - d.width) / 2, SAFE_B - 60, q)

    def draw(self, s, t, fr, text=True):
        {'hook': self.hook_frame, 'body': self.body_frame, 'outro': self.outro_frame}[s['kind']](fr, s, t, text)

    def head_span(self, s):
        """When a scene's heading types out: (start, duration)."""
        return s['t0'] + .1, .05 + .032 * len(s.get('head') or '')

    def frame(self, t, xf=None):
        cam = self.fx['camera']
        xf = xf or (.3 if cam else .2)
        for i, s in enumerate(self.scenes):
            if s['t0'] <= t < s['t1']:
                fr = self.bg.copy(); self.draw(s, t, fr)
                if i > 0 and t < s['t0'] + xf and s.get('motion') not in ('swipe', 'page'):
                    # The scene going out leaves its words behind, so two sets of text never stack
                    o = self.bg.copy(); self.draw(self.scenes[i - 1], t, o, text=False)
                    k = smooth((t - s['t0']) / xf)
                    if cam:  # zoom through: the old scene rushes past the viewer, the new one settles in
                        o, fr = zoomed(o, 1 + .12 * k, self.bg), zoomed(fr, .93 + .07 * k, self.bg)
                    fr = Image.blend(o, fr, k)
                return fr
        return self.frame(self.end - .05)

    def sound_cues(self):
        """(time, sound, level) for this ad's few sound effects: see sfx.py. A body scene's `sfx`
        (from the director: [{sound}] on the scene's move, [{sound, word}] on a word counted from
        0 within the scene's line) replaces its defaults: a whoosh on a swipe or a change of
        screen, a tap on a word like "tap". The end card always lands on a hit. Nothing clicks
        under the voice."""
        cues, prev = [], None
        for s in self.scenes:
            if s['kind'] == 'body':
                # The middle of the swipe on screen, or of the transition into the scene
                move = s['t0'] + {'swipe': .5, 'page': .45}.get(s['motion'], .1)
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
                    for i in range(s['a'], s['b']):
                        if TAP_WORD.match(self.words[i]['w']):
                            cues.append((self.words[i]['s'] + .05, 'tap', LEVELS['tap']))
                            break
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

    def encode(self, out, audio=None):
        n = int(self.end * FPS)
        cmd = [FFMPEG, '-y', '-hide_banner', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
               '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-']
        fx_wav = None
        from . import sfx
        if audio and self.fx['sfx'] and sfx.available():
            fx_wav = sfx.track(self.sound_cues(), self.end, out + '.sfx.wav')
            # The voice is levelled first; the effects sit under it, then a limiter catches peaks
            cmd += ['-i', audio, '-i', fx_wav, '-filter_complex',
                    '[1:a]loudnorm=I=-16:TP=-1.5:LRA=11,apad[v];[2:a]volume=0.35,apad[s];'
                    '[v][s]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.84:level=disabled[a]',
                    '-map', '0:v', '-map', '[a]']
        elif audio:
            cmd += ['-i', audio, '-af', 'loudnorm=I=-16:TP=-1.5:LRA=11,apad']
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
