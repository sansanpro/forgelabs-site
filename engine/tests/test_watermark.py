"""Samples: a pack's videos and images come out watermarked, with their sound and length, in a
zip of their own with SAMPLE.txt, and the clean pack is left untouched.

    .venv/bin/python -m tests.test_watermark        from engine/
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from forge_engine import watermark  # noqa: E402
from forge_engine.render import FFMPEG  # noqa: E402


def frame(path, t):
    """One frame of a video, as an array"""
    raw = subprocess.run([FFMPEG, '-v', 'error', '-ss', str(t), '-i', path, '-frames:v', '1', '-f', 'rawvideo',
                          '-pix_fmt', 'rgb24', '-'], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(1920, 1080, 3).astype(int)


def probe(path):
    """ffmpeg's description of a file's streams (imageio-ffmpeg has no ffprobe)"""
    return subprocess.run([FFMPEG, '-hide_banner', '-i', path], capture_output=True, text=True).stderr


def digest(folder):
    return {f: hashlib.sha256(open(os.path.join(r, f), 'rb').read()).hexdigest()
            for r, _, names in os.walk(folder) for f in names}


def main():
    tmp = tempfile.mkdtemp(prefix='wm-')
    try:
        out, dest = os.path.join(tmp, 'out'), os.path.join(tmp, 'sample')
        for d in ('videos', 'images', 'captions'):
            os.makedirs(os.path.join(out, d))
        # A two-second pack of one ad: a test pattern with a tone, its two images, captions
        subprocess.run([FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=1080x1920:rate=30:duration=2',
                        '-f', 'lavfi', '-i', 'sine=frequency=440:duration=2', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
                        '-c:a', 'aac', '-shortest', os.path.join(out, 'videos', 'h1-pain.mp4')], check=True)
        Image.new('RGB', (1080, 1920), (20, 30, 60)).save(os.path.join(out, 'images', 'h1-pain-9x16.png'))
        Image.new('RGB', (1080, 1350), (240, 240, 240)).save(os.path.join(out, 'images', 'h1-pain-4x5.png'))
        open(os.path.join(out, 'captions', 'h1-pain.srt'), 'w').write('1\n00:00:00,000 --> 00:00:01,000\nHello\n')
        manifest = {'kind': 'pack', 'name': 'Habitly', 'zip': 'habitly-ad-pack.zip', 'ads': [{'id': 'h1-pain', 'hook': 'Hello',
                    'files': {'video': 'h1-pain.mp4', 'stills': {'9x16': 'h1-pain-9x16.png', '4x5': 'h1-pain-4x5.png'}, 'srt': 'h1-pain.srt'}}]}
        json.dump(manifest, open(os.path.join(out, 'manifest.json'), 'w'))
        with zipfile.ZipFile(os.path.join(out, 'habitly-ad-pack.zip'), 'w') as z:
            z.writestr('manifest.json', '{}')
        before = digest(out)

        m = watermark.sample(out, dest, manifest, log=lambda s: None)
        assert digest(out) == before, 'the clean pack must be left as it was'
        assert m['sample'] is True and m['zip'] == 'habitly-sample.zip' and manifest.get('sample') is None, m
        assert json.load(open(os.path.join(dest, 'manifest.json')))['zip'] == 'habitly-sample.zip'

        clean, marked = os.path.join(out, 'videos', 'h1-pain.mp4'), os.path.join(dest, 'videos', 'h1-pain.mp4')
        info = probe(marked)
        assert 'Audio:' in info and '1080x1920' in info and 'Duration: 00:00:02' in info, info
        diff = np.abs(frame(clean, 1) - frame(marked, 1)).mean(axis=2)
        assert (diff > 12).mean() > 0.03, 'the watermark should cover a good part of the frame'
        assert (diff < 40).mean() > 0.6, 'most of the ad should still show through'
        print('the video is watermarked, with its sound and length')

        for name, size in (('h1-pain-9x16.png', (1080, 1920)), ('h1-pain-4x5.png', (1080, 1350))):
            a, b = Image.open(os.path.join(out, 'images', name)), Image.open(os.path.join(dest, 'images', name))
            assert b.size == size and np.abs(np.asarray(a, int) - np.asarray(b.convert('RGB'), int)).max() > 40, name
        print('both images are watermarked, on dark and light')

        names = zipfile.ZipFile(os.path.join(dest, 'habitly-sample.zip')).namelist()
        assert 'SAMPLE.txt' in names and 'videos/h1-pain.mp4' in names and 'captions/h1-pain.srt' in names, names
        assert 'habitly-ad-pack.zip' not in names and not os.path.exists(os.path.join(dest, 'habitly-ad-pack.zip')), names
        assert not any(n.startswith('.') for n in names), names
        print('the sample has its own zip with SAMPLE.txt, and not the clean one')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print('passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
