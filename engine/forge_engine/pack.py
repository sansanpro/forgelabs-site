"""Builds a test pack (videos, stills, captions, ad copy, test plan, zip) or a review preview.

    preview: one review strip per hook, from estimated timings. No voice, no credits, seconds.
    pack:    the voice for each hook, then its video, 9:16 and 4:5 stills and .srt captions,
             plus ad-copy.txt, test-plan.txt, manifest.json and one zip of everything.

With ANTHROPIC_API_KEY set, direct() lets Claude choose the moves, zooms, headings and sounds
the customer left on auto, and make_pack() has Claude check frames of every ad before encoding,
fixing zooms and headings and retaking voiceovers that miss words (quality-check.txt).

Every video gets a music bed (music.py): one track composed for the set in a mood that suits the
app, ducked under the voice. If it can't be composed the videos go out without music, and the
manifest says so.
"""
import json
import os
import re
import zipfile

from . import agents, music, render, styles, voice
from .render import Ad, Screens


def slug(s):
    return re.sub(r'[^a-z0-9]+', '-', s.lower()).strip('-')[:40] or 'ad'


def srt_time(t):
    ms = int(round(t * 1000))
    return f'{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}'


def srt(ad):
    """Captions for the whole ad, one cue per spoken line, the hook included."""
    cues, words = [], ad.words
    for s in ad.scenes:
        lines = s['lines'] if s['kind'] != 'hook' else [(s['a'], s['b'])]
        for a, b in lines:
            start = words[a]['s']
            end = words[b]['s'] - .05 if b < len(words) else words[-1]['e'] + .4
            text = ' '.join(render.shown(words[i]['w'], ad.display) for i in range(a, b))
            cues.append((start, max(end, start + .3), text))
    return '\n'.join(f'{i}\n{srt_time(s)} --> {srt_time(e)}\n{t}\n' for i, (s, e, t) in enumerate(cues, 1))


def ad_copy(job, items):
    out = [f'{job.name}: ad copy', '=' * (len(job.name) + 10), '',
           'Paste these into your ad platform. Every ad uses the same headline and button, so',
           'the hooks are the only thing your test compares.', '']
    for it in items:
        h = it['hook']
        out += [f"--- {h['id']} ---",
                f"Primary text: {' '.join(x for x in [h['say'], job.benefit(h)] if x)}",
                f"Headline: {job.cta['headline']}",
                "Button: Download (or Install now / Learn more, whichever your objective offers)",
                f"Video: videos/{it['files']['video']}" if it['files'].get('video') else '',
                *[f"Image {k}: images/{v}" for k, v in it['files'].get('stills', {}).items()],
                '']
    return '\n'.join(l for l in out if l is not None) + '\n'


TEST_PLAN = """How to test this pack
=====================

These ads share one body and one call to action. Only the first line, the hook, changes, so
whichever ad wins tells you which hook works for {name}.

1. Put all {n} videos in ONE ad set (or campaign) with the same audience, budget and
   placements. Use broad targeting and let the platform find the audience.
2. Use the primary text and headline from ad-copy.txt. Upload the 9:16 still as each video's
   cover image if your platform asks for one.
3. Don't edit anything while the test runs. Edits reset the platform's learning.
4. Give each ad about 1,000 impressions before judging. The platform will favour some ads
   early; an ad with almost no impressions hasn't lost, it hasn't been tested.
5. Compare link click-through rate (link clicks / impressions) and cost per link click.
   Then check installs or sign-ups in App Store Connect, Google Play Console or your
   analytics: that's the real goal.
6. Keep the winner. Replace the weakest ads with new hooks in the same category as the
   winner, and run the next round the same way.

Specs: 1080x1920 (9:16) H.264 video with burned-in captions; 4:5 (1080x1350) and 9:16 images.
Text stays inside the 9:16 safe zone, so platform buttons and captions won't cover it.
Before you run: read every ad once with sound on and once with sound off, check every claim
is true today, and check your platform's policies for your app's category.
"""

# A pack with one hook has nothing to compare inside it, so its plan sets a baseline instead
ONE_AD_PLAN = """How to run this ad
==================

This pack has one hook, so it can't tell you which hook works best on its own. It gives you a
baseline for {name}: the number every later hook has to beat.

1. Run the video in one ad set (or campaign) with broad targeting and a budget you can keep
   steady for a week.
2. Use the primary text and headline from ad-copy.txt. Upload the 9:16 still as the video's
   cover image if your platform asks for one.
3. Don't edit anything while it runs. Edits reset the platform's learning.
4. After about 1,000 impressions, note the link click-through rate (link clicks /
   impressions) and cost per link click. Then check installs or sign-ups in App Store
   Connect, Google Play Console or your analytics: that's the real goal.
5. Next time, make a pack with three to five hooks. They share this ad's body, so the test
   compares only the hooks, and this ad's numbers are the bar to clear.

Specs: 1080x1920 (9:16) H.264 video with burned-in captions; 4:5 (1080x1350) and 9:16 images.
Text stays inside the 9:16 safe zone, so platform buttons and captions won't cover it.
Before you run: watch the ad once with sound on and once with sound off, check every claim
is true today, and check your platform's policies for your app's category.
"""


def voice_for(job, hook, workdir, log=print):
    if hook.get('voice'):
        return voice.load_prerecorded(hook['voice']['audio'], hook['voice']['words'])
    base = os.path.join(workdir, 'vo', slug(hook['id']))
    return voice.make(job.script(hook), job.voice, base, job.spoken_name, job.name, tries=job.voice.get('tries', 1), log=log)


def music_for(job, timings, workdir, log=print):
    """The set's music track and what to say about it: (path or None, {mood, ok, reason?})."""
    if job.music is False or not job.outputs['video']:
        return None, None
    mood = job.music.get('mood') or styles.style(job.category)[2]
    longest = max((w[-1]['e'] for w in timings if w), default=20) + 2.5
    try:
        return music.make(mood, longest, os.path.join(workdir, 'music.mp3'), log=log), {'mood': mood, 'ok': True}
    except Exception as e:
        log(f'the music failed ({type(e).__name__}: {str(e)[:120]}); the videos go out without it')
        return None, {'mood': mood, 'ok': False, 'reason': type(e).__name__}


def direct(job, log=print):
    """The director's choices for the body (agents.py), or the job unchanged when Claude isn't
    available or fails. Returns (job, the director's answer or None)."""
    if not agents.available():
        return job, None
    S = Screens(job.screens)
    try:
        log('Directing the scenes')
        return agents.direct(job, S, log=log)
    except Exception as e:
        log(f'the director failed ({type(e).__name__}: {str(e)[:120]}); using the defaults')
        return job, None
    finally:
        S.close()


def check_quality(job, voices, S, workdir, log=print):
    """Claude reviews frames of every ad (agents.review), the fixes are applied, voiceovers that
    miss words are recorded again, and the fixed scenes are checked once more. Returns (job,
    voices, report). When the check couldn't run, report is {'ran': False, 'reason': ...}, so
    the pack says so instead of going out looking checked."""
    c = agents.client()
    if not c:
        log('the quality check did not run: no ANTHROPIC_API_KEY')
        return job, voices, {'ran': False, 'reason': 'the AI reviewer is not switched on for this renderer'}
    key = os.environ.get('ELEVENLABS_API_KEY')
    try:
        heard = {hid: voice.transcribe(v[0], key) for hid, v in voices.items()} if key else {}
        ads = [Ad(job, h, voices[h['id']][1], S) for h in job.hooks if h['id'] in voices]
        log('Checking the ads')
        first = agents.review(job, ads, heard, c)
        if not first:
            log('the quality check did not run: the reviewer gave no answer')
            return job, voices, {'ran': False, 'reason': 'the AI reviewer gave no answer'}
        job, changed = agents.apply_fixes(job, first['fixes'])
        retaken = []
        for h in job.hooks:
            if h['id'] in first['retake'] and h['id'] in voices and not h.get('voice'):
                log(f'Recording {h["id"]} again')
                cfg = dict(job.voice, seed=job.voice['seed'] + 100)
                base = os.path.join(workdir, 'vo', slug(h['id']) + '-retake')
                voices[h['id']] = voice.make(job.script(h), cfg, base, job.spoken_name, job.name, log=log)
                if key:
                    heard[h['id']] = voice.transcribe(voices[h['id']][0], key)
                retaken.append(h['id'])
        recheck = None
        if changed:
            ads = [Ad(job, h, voices[h['id']][1], S) for h in job.hooks if h['id'] in voices]
            recheck = agents.review(job, ads, heard, c, scenes=changed)
        return job, voices, {'ran': True, 'summary': first['summary'], 'issues': first['issues'],
                             'fixed_scenes': [i + 1 for i in changed], 'retaken': retaken, 'recheck': recheck}
    except Exception as e:
        log(f'the quality check failed ({type(e).__name__}: {str(e)[:120]}); rendering without it')
        return job, voices, {'ran': False, 'reason': f'the AI reviewer failed ({type(e).__name__})'}


def quality_text(q):
    if not q.get('ran', True):
        return ('Quality check\n=============\n\n'
                f"The quality check didn't run on this pack: {q['reason']}.\n\n"
                'Nothing was reviewed for zooms, headings, misread words or claims. Watch every video\n'
                'once with sound on and once with it off, and check every claim yourself, before you\n'
                'run the ads.\n')
    def issues(items):
        return [f"- {i['where']} ({i['check']}): {i['problem']}" for i in items]
    out = ['Quality check', '=============', '',
           'Claude looked at frames from every ad, the script and what was heard in each voiceover.', '',
           q['summary'], '']
    if q['issues']:
        out += ['What it found:', *issues(q['issues']), '']
    if q['fixed_scenes']:
        out.append(f"Fixed before rendering: scene {', '.join(map(str, q['fixed_scenes']))} (zoom or heading).")
    if q['retaken']:
        out.append(f"Voiceover recorded again: {', '.join(q['retaken'])}.")
    if q['recheck']:
        out += ['', 'Checked again after the fixes:', q['recheck']['summary'], *issues(q['recheck']['issues'])]
    out += ['', 'Claims are flagged, never changed: check anything listed under claims before you run the ads.']
    return '\n'.join(out) + '\n'


def make_preview(job, out, hooks=None, log=print):
    """One review strip per hook, from estimated timings."""
    os.makedirs(out, exist_ok=True)
    S = Screens(job.screens)
    files = {}
    try:
        for h in job.hooks:
            if hooks and h['id'] not in hooks: continue
            words = render.estimate_words(job.script(h), job.voice.get('speed', 1.0))
            ad = Ad(job, h, words, S)
            name = f"{slug(h['id'])}-preview.jpg"
            ad.strip().save(os.path.join(out, name), quality=88)
            files[h['id']] = name
            log(f'preview {h["id"]}: {len(ad.scenes)} scenes, about {ad.end:.0f}s')
    finally:
        S.close()
    manifest = {'kind': 'preview', 'strips': files}
    with open(os.path.join(out, 'manifest.json'), 'w') as f:
        json.dump(manifest, f, indent=2)
    return manifest


def make_pack(job, out, hooks=None, log=print, workdir=None, ai=True):
    """ai: run the quality check (agents.review) when Claude is available."""
    workdir = workdir or out
    for d in ('videos', 'images', 'captions'):
        os.makedirs(os.path.join(out, d), exist_ok=True)
    S = Screens(job.screens)
    items = []
    try:
        todo = [h for h in job.hooks if not hooks or h['id'] in hooks]
        voices = {}
        for i, h in enumerate(todo, 1):
            log(f'Recording voiceover {i} of {len(todo)}')  # the app's progress bar reads these lines
            voices[h['id']] = voice_for(job, h, workdir, log)
        job, voices, quality = check_quality(job, voices, S, workdir, log) if ai else (job, voices, None)
        done = [h for h in job.hooks if h['id'] in voices]
        track, sound = music_for(job, [voices[h['id']][1] for h in done], workdir, log)
        for i, h in enumerate(done, 1):
            log(f'Rendering video {i} of {len(done)}')
            mp3, words, check = voices[h['id']]
            ad = Ad(job, h, words, S)
            name = slug(h['id'])
            files = {'stills': {}}
            if job.outputs['video']:
                files['video'] = f'{name}.mp4'
                dest = os.path.join(out, 'videos', files['video'])
                bed = music.bed(track, words, ad.end, dest + '.music.wav') if track and mp3 else None
                try:
                    files['duration'] = ad.encode(dest, mp3, music=bed)
                finally:
                    if bed and os.path.exists(bed):
                        os.remove(bed)
                log(f'video {h["id"]}: {files["duration"]}s')
            for size in job.outputs['stills']:
                fn = f'{name}-{size}.png'
                render.still(job, h, S, size).save(os.path.join(out, 'images', fn))
                files['stills'][size] = fn
            if job.outputs['srt']:
                files['srt'] = f'{name}.srt'
                with open(os.path.join(out, 'captions', files['srt']), 'w') as f:
                    f.write(srt(ad))
            items.append({'hook': h, 'files': files, 'name_check': check})
    finally:
        S.close()
    with open(os.path.join(out, 'ad-copy.txt'), 'w') as f:
        f.write(ad_copy(job, items))
    with open(os.path.join(out, 'test-plan.txt'), 'w') as f:
        f.write((TEST_PLAN if len(items) > 1 else ONE_AD_PLAN).format(name=job.name, n=len(items)))
    if quality:
        with open(os.path.join(out, 'quality-check.txt'), 'w') as f:
            f.write(quality_text(quality))
    manifest = {'kind': 'pack', 'name': job.name,
                'ads': [{'id': it['hook']['id'], 'hook': it['hook']['say'], 'files': it['files'],
                         'name_check': it['name_check']} for it in items]}
    if quality:
        manifest['quality'] = quality
    if sound:
        manifest['music'] = sound
    with open(os.path.join(out, 'manifest.json'), 'w') as f:
        json.dump(manifest, f, indent=2)
    zname = f'{slug(job.name)}-ad-pack.zip'
    with zipfile.ZipFile(os.path.join(out, zname), 'w', zipfile.ZIP_DEFLATED) as z:
        for root, _, names in os.walk(out):
            for n in names:
                p = os.path.join(root, n)
                rel = os.path.relpath(p, out)
                if rel == zname or rel.startswith('vo' + os.sep) or n.endswith('-name.mp3'): continue
                z.write(p, rel)
    manifest['zip'] = zname
    with open(os.path.join(out, 'manifest.json'), 'w') as f:
        json.dump(manifest, f, indent=2)
    return manifest
