"""Loads and checks a job: everything the engine needs to make one test pack.

A job is JSON (see engine/README.md for the full format):

    brand    name, spoken_name, icon (a screen key), theme, font
    screens  key -> {path, kind: image | video | card | icon, status_bar}
    hooks    [{id, say, benefit, screen, accent_from, voice?}]  voice: prerecorded audio + words
    opening  {style: hand | phone | rise, motion: page | card, screens, cards}
    body     [{say, head, screen, motion: rise | page | zoom | play | swipe, tap, focus, clip, ...}]
    cta      {say, button, lines, headline}
    voice    {id, model, seed, speed, stability, similarity, style}
    template, music, selfie, compare, disclaimer, display, outputs, effects, hook_reveal: all | spoken

Left out (or "auto"), the template, the font, the colours and the voice suit the app: its
category picks the font, the music and the kind of voice (styles.py), its name varies the voice
between apps, and its icon and screenshots give the colours (theme.palette).

Paths are relative to the job file. Every hook in a job shares the body and the CTA, so a
test compares only the hooks.
"""
import json
import os
import re

from PIL import Image

from . import styles, theme as themes
from .render import FONT_FILES

MOTIONS = {'rise', 'page', 'zoom', 'play', 'swipe'}


class JobError(ValueError):
    pass


def clean(text):
    return re.sub(r'\s+', ' ', str(text or '')).strip()


class Job:
    def __init__(self, data, base='.'):
        self.data = data
        self.base = base
        brand = data.get('brand') or {}
        self.name = clean(brand.get('name')) or 'Your app'
        self.spoken_name = clean(brand.get('spoken_name')) or self.name
        self.icon = brand.get('icon')
        b = data.get('brief') or {}
        self.category = styles.category(b.get('store_category'), b.get('category'), b.get('one_liner'), self.name)
        look = styles.style(self.category)
        # A font from assets/fonts for headings, and one for captions and the rest: the brand's, or the category's
        if brand.get('font') in FONT_FILES:
            self.font = brand['font']
            self.body_font = 'dmsans' if self.font == 'fraunces' else self.font
        else:
            self.font, self.body_font = look[0], look[1]
        self.display = dict(data.get('display') or {})
        # The voice says spoken_name (the Studio writes it into the call to action), but captions
        # write the name. Only a one-word spoken name, since captions are written word by word.
        if self.spoken_name != self.name and ' ' not in self.spoken_name:
            self.display.setdefault(self.spoken_name, self.name)
        self.disclaimer = clean(data.get('disclaimer')) or None

        self.screens = {}
        for key, spec in (data.get('screens') or {}).items():
            spec = dict(spec)
            spec['path'] = os.path.join(base, spec['path'])
            spec.setdefault('kind', 'video' if spec['path'].lower().endswith(('.mp4', '.mov', '.m4v', '.webm')) else 'image')
            spec.setdefault('status_bar', True)
            self.screens[key] = spec
        self.theme = themes.from_images(brand.get('theme'), self._brand_images())

        self.hooks = []
        for h in data.get('hooks') or []:
            h = dict(h)
            h['say'] = clean(h.get('say'))
            if not h.get('id') or not h['say']:
                raise JobError('every hook needs an id and words to say')
            v = h.get('voice')
            if v:
                h['voice'] = {'audio': os.path.join(base, v['audio']), 'words': os.path.join(base, v['words'])}
            self.hooks.append(h)
        if not self.hooks:
            raise JobError('the job has no hooks')

        self.body = []
        prev = None
        for s in data.get('body') or []:
            s = dict(s)
            s['say'] = clean(s.get('say'))
            s.setdefault('motion', 'rise')
            if s['motion'] not in MOTIONS:
                raise JobError(f"unknown motion {s['motion']}")
            if s['motion'] == 'page':
                s.setdefault('from', prev)
                if not s['from']:
                    s['motion'] = 'rise'  # nothing to swipe from on the first scene
            if s['motion'] == 'play' and self.screens.get(s.get('screen'), {}).get('kind') != 'video':
                s['motion'] = 'rise'
            s.setdefault('head', '')
            self.body.append(s)
            prev = s.get('screen') or prev
        if not self.body:
            raise JobError('the job has no body scenes')

        # The defaults don't say "free": not every app is
        cta = dict(data.get('cta') or {})
        cta['say'] = clean(cta.get('say')) or f'Download {self.spoken_name} on the App Store.'
        cta.setdefault('button', 'Download on the App Store')
        cta['lines'] = [clean(l) for l in cta.get('lines') or [] if clean(l)][:2]
        cta.setdefault('headline', f'Download {self.name}')
        self.cta = cta

        # all: the whole hook is on screen from the first frame, for viewers who decide with the
        # sound off. spoken: each word appears as it's said, the original look the golden test uses.
        self.hook_reveal = data.get('hook_reveal') if data.get('hook_reveal') in ('all', 'spoken') else 'all'

        op = dict(data.get('opening') or {'style': 'rise'})
        op.setdefault('style', 'rise')
        if op['style'] in ('hand', 'phone'):
            op.setdefault('motion', 'page')
            if op['motion'] == 'card':
                if len(op.get('screens') or []) < 2 or len(op.get('cards') or []) < 2:
                    raise JobError('a card opening needs two deck screens and two cards')
            else:
                op['screens'] = self.opening_screens(op.get('screens') or [])
        else:
            op['screens'] = self.opening_screens(op.get('screens') or [])
        self.opening = op
        # The customer's own short selfie clip, the opener of a UGC-style ad
        self.selfie = os.path.join(base, data['selfie']) if data.get('selfie') else None
        t = data.get('template') or 'auto'
        if t == 'auto' or t not in styles.TEMPLATES + ['original']:
            t = styles.template_for(self.category, [h.get('angle') for h in self.hooks], bool(self.selfie))
        self.template = t
        if t != 'ugc':
            self.selfie = None
        self.compare = dict(data.get('compare') or {})  # {"before": the old way}, for the compare template
        # The music bed under the voice (music.py): a mood, or False for none
        m = data.get('music', True)
        self.music = False if m is False or (isinstance(m, dict) and m.get('mood') == 'none') else (m if isinstance(m, dict) else {})

        v = dict(data.get('voice') or {})
        if not v.get('id') or v.get('id') == 'auto':
            v['id'] = styles.voice_for(self.category, self.name)
        delivery = styles.DELIVERY.get(v.get('delivery'))
        for k, val in (delivery or {}).items():
            v.setdefault(k, val)
        v.setdefault('model', 'eleven_v4')
        v.setdefault('seed', 41)
        v.setdefault('speed', data.get('speed') or (1.15 if op['style'] != 'rise' else 1.0))
        v.setdefault('stability', .5)
        v.setdefault('similarity', .75)
        self.voice = v

        # sfx: whooshes, key clicks and pops under the voice (off unless asked for). type: the hook
        # and headings type out letter by letter. camera: push-ins, zooms in and out, zoom-through
        # transitions. true (the default) is type and camera; false is the original look, which the
        # golden test uses.
        fx = data.get('effects', True)
        fx = {} if fx is True else {'sfx': False, 'type': False, 'camera': False} if fx is False else dict(fx)
        self.effects = {k: bool(fx.get(k, k != 'sfx')) for k in ('sfx', 'type', 'camera')}

        out = dict(data.get('outputs') or {})
        out.setdefault('video', True)
        out.setdefault('stills', ['9x16', '4x5'])
        out.setdefault('srt', True)
        self.outputs = out
        self._check_refs()

    def _check_refs(self):
        refs = [h.get('screen') for h in self.hooks] + [s.get('screen') for s in self.body]
        refs += [s.get('card') for s in self.body if s['motion'] == 'swipe']
        refs += list(self.opening.get('screens') or []) + list(self.opening.get('cards') or [])
        for r in refs:
            if r and r not in self.screens:
                raise JobError(f'screen {r} is used but not provided')
        for s in self.body:
            if not s.get('screen'):
                raise JobError('every body scene needs a screen')

    def _brand_images(self):
        """The icon (counted three times) and up to six screenshots, for the brand colours."""
        out = []
        for key, spec in self.screens.items():
            if spec['kind'] in ('icon', 'image') and (spec['kind'] == 'icon' or len(out) < 7):
                try:
                    with Image.open(spec['path']) as im:
                        out.append((im.convert('RGB'), 3 if spec['kind'] == 'icon' or key == self.icon else 1))
                except OSError:
                    pass
        return out

    def opening_screens(self, picked):
        """The screens the opening swipes through: up to two the body doesn't show later, then the
        screen the first scene opens on, so the hook flows straight into it. A screen a later scene
        shows first never appears early, then disappears again while an earlier one plays."""
        first = self.body[0]['screen']
        later = {s['screen'] for s in self.body[1:]} - {first}
        shots = []
        for k in list(picked) + list(self.screens):
            spec = self.screens.get(k)
            if len(shots) >= 2:
                break
            if spec and spec['kind'] == 'image' and k not in later and k != first and k not in shots:
                shots.append(k)
        return shots + [first]

    def hook_screen(self, hook):
        """The screen behind a hook: its own, else the first scene's, which the hook leads into."""
        for k in (hook.get('screen'), hook.get('still_screen')):
            if k:
                return k
        return self.body[0]['screen']

    def still_screen(self, hook):
        k = hook.get('still_screen') or self.hook_screen(hook)
        if self.screens[k]['kind'] == 'image':
            return k
        return next((s['screen'] for s in self.body if self.screens[s['screen']]['kind'] == 'image'), k)

    def script(self, hook):
        return ' '.join([hook['say']] + [s['say'] for s in self.body] + [self.cta['say']])

    def benefit(self, hook):
        return clean(hook.get('benefit') or self.data.get('benefit') or '')


def load(path):
    with open(path) as f:
        data = json.load(f)
    return Job(data, os.path.dirname(os.path.abspath(path)))
