"""The four things renders used to get wrong, checked frame by frame on a short Habitly fixture, in
every template and both phone styles. No voice and no credits: the timings are estimated.

1. No frame shows a screen before the scene that first shows it (the opening once swiped to
   "Your streaks", scene 2's screen, then cut back to Today for scene 1).
2. No caption pixel lands inside the phone's screen (the caption pill sat over the app).
3. The app is never shown without its phone frame, and every scene from the first body scene to
   the end card shows the phone (a zoom once dropped the frame and floated a bare screenshot).
4. A heading that types out is complete at least half a second before its scene cuts away (the
   last heading was cut off at "Friends and th"), in the templates that show headings.

Checks 2 and 3 compare pixels: each frame is drawn again without its captions, or without the
phone's frame, and the difference shows exactly where those pixels are.

    .venv/bin/python -m tests.test_render_checks     from engine/ (about a minute)
"""
import json
import os
import sys

from PIL import Image, ImageChops

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from forge_engine import job as jobs, render, templates  # noqa: E402

FPS = render.FPS


def habitly(template='showcase', opening='hand'):
    """The live Habitly set's shape: the opening's picks include the stats screen, which scene 2
    shows; scene 1 is a recording; the last scene zooms, with a long heading, after a short one."""
    with open(os.path.join(HERE, 'fixture.job.json')) as f:
        data = json.load(f)
    data['template'] = template
    data['opening'] = {'style': opening, 'motion': 'page', 'screens': ['today', 'done', 'stats']}
    data['brand']['theme'] = {'style': 'dark', 'accent': '#FF7A2E'}
    data['body'] = [
        {'say': 'Tick off a habit and watch your day fill up.', 'head': 'Tick it off', 'screen': 'scroll', 'motion': 'play',
         'tap': {'word': 0, 'at': [.12, .3]}},
        {'say': "Every streak shows how far you've come.", 'head': 'See your streaks', 'screen': 'stats', 'motion': 'page'},
        {'say': 'Friends keep you honest.', 'head': 'Friends keep you honest', 'screen': 'friends', 'motion': 'page'},
        {'say': "A Friends tab lists your friends' streaks, so you can see how they're doing.",
         'head': 'Friends and their streaks', 'screen': 'friends', 'motion': 'zoom', 'zoom': [.16, .58]},
    ]
    data['hooks'] = data['hooks'][:1]
    return jobs.Job(data, HERE)


def draw(ad, t, **debug):
    """The frame at t and what it drew, with debug switches (no_captions, no_frame)."""
    ad.debug, ad.trace = debug, []
    im = ad.frame(t)
    tr = ad.trace[0]
    ad.debug, ad.trace = {}, None
    return im, tr


def changed(a, b, box=None, threshold=24):
    """Where a and b differ by more than threshold in any channel, as a box, or None."""
    d = ImageChops.difference(a.convert('RGB'), b.convert('RGB'))
    if box:
        box = tuple(int(round(v)) for v in box)
        d = d.crop(box)
    mask = d.convert('L').point(lambda v: 255 if v > threshold else 0)
    bb = mask.getbbox()
    if bb and box:
        bb = (bb[0] + box[0], bb[1] + box[1], bb[2] + box[0], bb[3] + box[1])
    return bb


def overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def times(ad):
    """Every third frame, and every frame within a third of a second of a cut."""
    n = int(ad.end * FPS)
    cuts = [s['t0'] for s in ad.scenes[1:]]
    return [i / FPS for i in range(n) if i % 3 == 0 or any(abs(i / FPS - c) < .34 for c in cuts)]


def check(template, opening):
    job = habitly(template, opening)
    S = render.Screens(job.screens)
    h = job.hooks[0]
    ad = render.Ad(job, h, render.estimate_words(job.script(h), 1.15), S)
    name = f'{template}/{opening}'
    errors = []
    body = [s for s in ad.scenes if s['kind'] == 'body']

    # 1. The opening's screens: none that a later scene shows first
    first_use = {}
    for n, s in enumerate(body):
        first_use.setdefault(s['screen'], n)
    for k in job.opening.get('screens') or []:
        if first_use.get(k, 0) > 0:
            errors.append(f'{name}: the opening swipes to {k}, which scene {first_use[k] + 1} shows first')
    allowed, seen = [], set(job.opening.get('screens') or []) | {ad.scenes[0]['screen']}
    for s in ad.scenes:
        seen |= {s.get('screen'), s.get('from'), s.get('card')} - {None}
        allowed.append(set(seen))

    framed_from, end_card = body[0]['t0'], ad.scenes[-1]['t0']
    for t in times(ad):
        im, tr = draw(ad, t)
        i = tr['scene']
        s = ad.scenes[i]
        settled = t >= s['t0'] + s['xf_in']
        # 1. Only screens their scene (or one before it) shows
        for d in tr.get('device', []):
            for k in d['keys']:
                if k not in allowed[i]:
                    errors.append(f'{name} t={t:.2f}: scene {i} shows {k} before the scene that first shows it')
        # 2. Caption pixels stay out of every screen on the frame
        if tr.get('caption'):
            bare, _ = draw(ad, t, no_captions=True)
            box = changed(im, bare)
            for d in tr.get('device', []):
                if box and d['visible'] and overlap(box, d['visible']):
                    errors.append(f'{name} t={t:.2f}: caption pixels {box} inside the screen {tuple(round(v) for v in d["visible"])}')
        # 3. The phone is there from the first body scene to the end card, and keeps its frame
        if framed_from <= t < end_card and not tr.get('device'):
            errors.append(f'{name} t={t:.2f}: no phone in scene {i}')
        if tr.get('device') and settled and int(round(t * FPS)) % 6 == 0:
            plain, _ = draw(ad, t, no_frame=True)
            for d in tr['device']:
                v = d['visible']
                if not v or v[3] - v[1] < 80:
                    continue
                mid = ((v[1] + v[3]) / 2 - (v[3] - v[1]) / 4, (v[1] + v[3]) / 2 + (v[3] - v[1]) / 4)
                # Just outside the screen: the bezel and the phone's outline, which a dark background can hide
                sides = [(max(0, v[0] - 24), mid[0], max(1, v[0] + 2), mid[1]), (min(render.W - 1, v[2] - 2), mid[0], min(render.W, v[2] + 24), mid[1])]
                if v[0] > 26 and v[2] < render.W - 26 and not all(changed(im, plain, box, 10) for box in sides):
                    errors.append(f'{name} t={t:.2f}: the screen in scene {i} has no phone frame at its sides')
        if len(errors) > 12:
            break

    # 4. Typed headings are complete half a second before their cut
    for s in body:
        if not ad.tpl.heads or not s.get('head') or s['t1'] - .5 < s['t0']:
            continue
        t = s['t1'] - .5
        _, tr = draw(ad, t)
        drawn = [x for x in tr.get('head', []) if x[2] == s['head']]
        if not drawn or drawn[0][0] != s['head'] or drawn[0][1] < .999:
            errors.append(f'{name}: heading {s["head"]!r} reads {drawn[0][0] if drawn else ""!r} half a second before its cut')
    S.close()
    return errors


def test_short_scene_heading_fades_in():
    """A scene too short to type its heading in time shows it whole instead, in time."""
    job = habitly()
    job.body[2]['say'] = 'Friends.'
    job.body[2]['head'] = 'Friends keep you honest every single day'
    S = render.Screens(job.screens)
    h = job.hooks[0]
    words = render.estimate_words(job.script(h), 1.15)
    ad = render.Ad(job, h, words, S)
    s = ad.scenes[3]
    assert s['t1'] - s['t0'] > .5, 'the fixture scene should be long enough to check'
    a, d, typed = ad.head_span(s)
    assert a + d <= s['t1'] - .5 + 1e-6, (a, d, s['t1'])
    _, tr = draw(ad, s['t1'] - .5)
    assert [x for x in tr['head'] if x[1] >= .999 and x[0] == x[2]], tr.get('head')
    S.close()
    print('test_short_scene_heading_fades_in passed')


def test_opening_screens():
    """The opening never borrows a screen a later scene shows first, and ends on scene 1's screen."""
    job = habitly()
    assert job.opening['screens'] == ['today', 'done', 'scroll'], job.opening['screens']
    with open(os.path.join(HERE, 'fixture.job.json')) as f:
        data = json.load(f)
    data['opening'] = {'style': 'phone', 'screens': ['stats', 'friends']}
    data['body'] = [{'say': 'One.', 'screen': 'stats'}, {'say': 'Two.', 'screen': 'friends'}]
    j = jobs.Job(data, HERE)
    assert j.opening['screens'][-1] == 'stats' and 'friends' not in j.opening['screens'], j.opening['screens']
    print('test_opening_screens passed')


def main():
    test_opening_screens()
    test_short_scene_heading_fades_in()
    errors = []
    for key in templates.TEMPLATES:
        for opening in ('hand', 'phone') if key == 'showcase' else ('hand',):  # only showcase draws the opening style
            e = check(key, opening)
            print(f'{key}/{opening}: {"ok" if not e else f"{len(e)} problems"}')
            errors += e
    for e in errors[:40]:
        print(' ', e)
    if errors:
        print(f'FAILED: {len(errors)} problems')
        return 1
    print('passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
