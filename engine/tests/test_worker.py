"""The worker's checks on a batch spec, without Supabase: a spec shaped like the one
assets/studio.js builds is turned into an engine job and previewed, and specs that reach into
another account or break the limits are refused, including a pack whose videos don't each have
their own hook. The look the customer chooses (template, font, music, voice and delivery, a selfie
clip) is checked too, and a "Watch me" hook needs real footage of the customer.

    .venv/bin/python -m tests.test_worker        from engine/ (needs tests/fixture/: run make_fixture first)
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import worker  # noqa: E402
from forge_engine import pack, render, styles  # noqa: E402

OWNER = '11111111-1111-1111-1111-111111111111'
FIX = os.path.join(HERE, 'fixture')


class FakeSupabase:
    """Serves uploads from tests/fixture/ by file name, as if they were in storage."""
    def download(self, bucket, path, dest):
        assert bucket == 'studio-uploads'
        name = path.rsplit('/', 1)[-1]
        shutil.copy(os.path.join(FIX, 'scroll.mp4' if name.startswith('selfie') else name), dest)


class JobSupabase(FakeSupabase):
    """For worker.run: serves one batch and records where each upload goes."""
    def __init__(self, s):
        self.spec, self.uploads = s, []

    def get(self, table, query):
        return [{'id': 'b1', 'spec': self.spec, 'owner': OWNER}]

    def rpc(self, name, args):
        return None

    def upload(self, bucket, path, src):
        assert os.path.getsize(src) > 0, path
        self.uploads.append((bucket, path))


def tiny_pack(job, out, log=print, workdir=None, **kw):
    """Stands in for pack.make_pack: a one-second video, its images and a zip, laid out the same way"""
    for d in ('videos', 'images'):
        os.makedirs(os.path.join(out, d), exist_ok=True)
    subprocess.run([render.FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=1080x1920:rate=30:duration=1',
                    '-pix_fmt', 'yuv420p', os.path.join(out, 'videos', 'h1-pain.mp4')], check=True)
    Image.new('RGB', (1080, 1920), (20, 30, 60)).save(os.path.join(out, 'images', 'h1-pain-9x16.png'))
    m = {'kind': 'pack', 'name': 'Habitly', 'zip': 'habitly-ad-pack.zip',
         'ads': [{'id': 'h1-pain', 'hook': 'Hi', 'files': {'video': 'h1-pain.mp4', 'stills': {'9x16': 'h1-pain-9x16.png'}}}]}
    with open(os.path.join(out, 'manifest.json'), 'w') as f:
        json.dump(m, f)
    with zipfile.ZipFile(os.path.join(out, m['zip']), 'w') as z:
        z.write(os.path.join(out, 'manifest.json'), 'manifest.json')
    return m


def spec(**over):
    p = f'{OWNER}/proj/'
    s = {
        'brand': {'name': 'Habitly', 'spoken_name': '', 'icon': 'a-icon', 'theme': {'style': 'light', 'accent': '#3B82F6'}},
        'screens': {
            'a-today': {'path': p + 'today.png', 'kind': 'image', 'status_bar': True},
            'a-done': {'path': p + 'done.png', 'kind': 'image', 'status_bar': True},
            'a-stats': {'path': p + 'stats.png', 'kind': 'image', 'status_bar': True},
            'a-rec': {'path': p + 'scroll.mp4', 'kind': 'video', 'status_bar': True},
            'a-icon': {'path': p + 'icon.png', 'kind': 'icon', 'status_bar': True},
        },
        'hooks': [{'id': 'h1-comparison', 'say': "It's like Duolingo, but for your habits.", 'benefit': 'Streaks that stick.', 'accent_from': 4}],
        'opening': {'style': 'hand', 'motion': 'page', 'screens': ['a-today', 'a-done', 'a-stats']},
        'body': [
            {'say': 'Tick off a habit and watch your day fill up.', 'head': 'Tap to tick it off', 'screen': 'a-rec', 'motion': 'play'},
            {'say': "Every streak shows how far you've come.", 'head': 'See your streaks', 'screen': 'a-stats', 'motion': 'page', 'auto': True},
            {'say': 'Your best week, in one chart.', 'head': 'Your best week', 'screen': 'a-stats', 'motion': 'zoom', 'zoom': [0.12, 0.5]},
        ],
        'cta': {'say': 'Download Habitly free on the App Store.', 'button': 'Download free on the App Store', 'lines': ['Build habits that stick.'], 'headline': ''},
        'voice': {'id': 'JBFqnCBsd6RMkjVDRZzb', 'speed': 1.15},
        'disclaimer': '',
        'sfx': True,
        'brief': {'one_liner': 'A habit tracker with streaks.', 'comparison': '', 'category': 'general', 'extra': 'dropped'},
    }
    s.update(over)
    return s


def refused(s, why, kind='preview'):
    d = tempfile.mkdtemp()
    try:
        worker.build_job(s, OWNER, d, FakeSupabase(), kind)
    except ValueError as e:
        print(f'refused as expected ({why}): {e}')
        return True
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print(f'FAILED: not refused ({why})')
    return False


def main():
    ok = True
    d = tempfile.mkdtemp()
    try:
        job = worker.build_job(spec(), OWNER, d, FakeSupabase())
        assert job.voice['id'] == 'JBFqnCBsd6RMkjVDRZzb' and job.icon
        assert job.effects == {'sfx': True, 'type': True, 'camera': True}
        assert [s.get('auto') for s in job.body] == [None, True, None]
        assert job.data['brief'] == {'one_liner': 'A habit tracker with streaks.', 'comparison': '', 'category': 'general', 'store_category': ''}
        assert job.category == 'habits' and job.font == 'outfit' and job.template in styles.TEMPLATES, (job.category, job.font, job.template)
        m = pack.make_preview(job, os.path.join(d, 'out'), log=lambda *_: None)
        assert m['strips'], m
        print('spec from the app: built and previewed', m['strips'])
    finally:
        shutil.rmtree(d, ignore_errors=True)

    s = spec(); s['screens']['a-today']['path'] = '22222222-2222-2222-2222-222222222222/proj/today.png'
    ok &= refused(s, "another account's file")
    s = spec(); s['screens']['a-today']['path'] = f'{OWNER}/../x/today.png'
    ok &= refused(s, 'path traversal')
    ok &= refused(spec(hooks=[]), 'no hooks')
    ok &= refused(spec(hooks=[{'id': f'h{i}', 'say': 'A hook that says something.'} for i in range(6)]), 'six hooks')
    ok &= refused(spec(body=[{'say': 'Words', 'screen': 'nope', 'motion': 'rise'}]), 'unknown screen')
    s = spec(); s['screens']['a-today']['path'] = f'{OWNER}/proj/today.gif'
    ok &= refused(s, 'unsupported file type')
    three = [{'id': 'h1-pain', 'say': 'Habits fall apart by Friday.'}, {'id': 'h2-result', 'say': 'A month of streaks, without the guilt.'},
             {'id': 'h3-comparison', 'say': "It's like Duolingo, but for your habits."}]
    ok &= refused(spec(), 'a pack with one hook', 'pack')
    ok &= refused(spec(hooks=three[:2]), 'a pack with two hooks', 'pack')
    ok &= refused(spec(hooks=three[:2] + [{'id': 'h3-x', 'say': 'habits FALL apart, by friday!'}]), 'the same hook twice', 'pack')
    d = tempfile.mkdtemp()
    try:
        job = worker.build_job(spec(hooks=three), OWNER, d, FakeSupabase(), 'pack')
        assert [h['id'] for h in job.hooks] == ['h1-pain', 'h2-result', 'h3-comparison']
        print('a pack with three different hooks: built')
    finally:
        shutil.rmtree(d, ignore_errors=True)

    d = tempfile.mkdtemp()
    try:
        job = worker.build_job(spec(voice={'id': 'someone-elses-cloned-voice', 'speed': 9}), OWNER, d, FakeSupabase())
        assert job.voice['id'] in styles.VOICES and styles.VOICES[job.voice['id']][3] == 'upbeat' and job.voice['speed'] == 1.2, job.voice
        print('an unknown voice falls back to one that suits a habit app, the speed to 1.2:', styles.VOICES[job.voice['id']][0])
        job = worker.build_job(spec(template='features', music='calm', voice={'id': 'auto', 'delivery': 'conversational'},
                                    brand=dict(spec()['brand'], font='fraunces', theme={'style': 'dark'}),
                                    compare={'before': 'Sticky notes'}), OWNER, d, FakeSupabase())
        assert job.template == 'features' and job.music == {'mood': 'calm'} and job.font == 'fraunces' and job.body_font == 'dmsans'
        assert job.voice['stability'] == .32 and job.voice['style'] == .35 and job.compare == {'before': 'Sticky notes'}
        assert job.theme['accent'] != (255, 122, 46), 'no colour picked: it comes from the icon'
        job = worker.build_job(spec(template='<script>', music='none', brand=dict(spec()['brand'], font='../../x.ttf')), OWNER, d, FakeSupabase())
        assert job.template in styles.TEMPLATES and job.music is False and job.font == 'outfit'
        print('the chosen look is kept; unknown templates and fonts fall back to the category\'s, "none" turns the music off')
        selfie = {'selfie': f'{OWNER}/proj/selfie.mp4', 'template': 'ugc'}
        watch = [{'id': 'h1-watch', 'say': 'Watch me tick off three habits before breakfast.'}]
        job = worker.build_job(spec(hooks=watch, **selfie), OWNER, d, FakeSupabase())
        assert job.template == 'ugc' and job.selfie and os.path.exists(job.selfie)
        print('a "Watch me" hook with a selfie clip: built as UGC')
    finally:
        shutil.rmtree(d, ignore_errors=True)
    ok &= refused(spec(hooks=watch), 'a "Watch me" hook without a selfie clip')
    ok &= refused(spec(hooks=watch, selfie=f'{OWNER}/proj/selfie.mp4', template='demo'), 'a "Watch me" hook in a template that never shows the selfie')
    ok &= refused(spec(selfie='22222222-2222-2222-2222-222222222222/proj/selfie.mp4', template='ugc'), "another account's selfie clip")
    ok &= refused(spec(selfie=f'{OWNER}/proj/selfie.gif', template='ugc'), 'a selfie clip that is not a video')

    # A sample's clean files go where the account can't read them; a subscriber's pack is uploaded as it is
    sb = JobSupabase(spec(hooks=three))
    real = pack.make_pack, worker.directed
    pack.make_pack, worker.directed = tiny_pack, lambda sb_, job, path, workdir, log: job
    try:
        r = worker.run(sb, {'id': 'j1', 'owner': OWNER, 'kind': 'pack', 'batch_id': 'b1', 'watermark': True}, 'w')
        clean = [p for b, p in sb.uploads if b == 'studio-clean']
        shown = [p for b, p in sb.uploads if b == 'studio-renders']
        assert r['manifest'].get('sample') and r['manifest']['zip'] == 'habitly-sample.zip', r['manifest']
        c = r['clean']
        assert (c['bucket'], c['base'], c['zip']) == ('studio-clean', f'{OWNER}/b1/j1', 'habitly-ad-pack.zip'), c
        assert {'videos/h1-pain.mp4', 'images/h1-pain-9x16.png', 'habitly-ad-pack.zip'} <= set(c['files']), c
        assert f'{OWNER}/b1/j1/habitly-ad-pack.zip' in clean and f'{OWNER}/b1/j1/videos/h1-pain.mp4' in clean, clean
        assert f'{OWNER}/b1/j1/habitly-sample.zip' in shown and not any(p.endswith('-ad-pack.zip') for p in shown), shown
        assert f'{OWNER}/b1/j1/SAMPLE.txt' in shown and r['files'] == [p.split('/j1/', 1)[1] for p in shown], shown
        print('a sample: watermarked files for the account, the clean ones kept apart')
        sb.uploads = []
        r = worker.run(sb, {'id': 'j2', 'owner': OWNER, 'kind': 'pack', 'batch_id': 'b1', 'watermark': False}, 'w')
        assert 'clean' not in r and not r['manifest'].get('sample'), r
        assert all(b == 'studio-renders' for b, _ in sb.uploads) and f'{OWNER}/b1/j2/habitly-ad-pack.zip' in [p for _, p in sb.uploads]
        print("a subscriber's pack: uploaded clean, as before")
    finally:
        pack.make_pack, worker.directed = real
    print('passed' if ok else 'FAILED')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
