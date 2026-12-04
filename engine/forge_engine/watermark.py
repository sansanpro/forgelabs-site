"""Turns a finished pack into a sample: every video and image gets a watermark and the zip is
rebuilt from them, so an account without a subscription can watch and share its ads but not run
them. The clean pack is left as it was: engine/worker.py keeps it where the account can't read it,
and the studio-files function hands it over once the account subscribes."""
import json
import os
import shutil
import subprocess
import zipfile

from PIL import Image, ImageDraw

from .render import F, FFMPEG, H, W

WORD = 'SAMPLE'
FOOT = 'Sample from forgelaboratory.net. Get the clean file there.'
NOTE = """These are sample ads: their videos and images are watermarked.

Watch them, share them with your team and check every claim, but don't run them.
Get the clean files in the Studio: buy this set, or subscribe:
https://forgelaboratory.net/app/
"""


def overlay(w, h):
    """The watermark for a w x h frame: SAMPLE tiled diagonally across all of it, so it can't be
    cropped out but the ad can still be judged through it, and a line at the bottom saying where
    the clean file comes from."""
    big = int(max(w, h) * 1.5)
    tile = Image.new('RGBA', (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(tile)
    size = max(40, w // 9)
    f = F(size, 800)
    step_x, step_y = int(f.getlength(WORD) + size * 1.2), int(size * 2.6)
    for row, y in enumerate(range(0, big, step_y)):
        for x in range(-step_x + (row % 2) * step_x // 2, big, step_x):
            d.text((x, y), WORD, font=f, fill=(255, 255, 255, 64), stroke_width=max(1, size // 30), stroke_fill=(0, 0, 0, 48))
    tile = tile.rotate(30, resample=Image.BICUBIC)
    x0, y0 = (big - w) // 2, (big - h) // 2
    out = tile.crop((x0, y0, x0 + w, y0 + h))
    d = ImageDraw.Draw(out)
    fs = max(18, w // 36)
    ff = F(fs, 600)
    pad, tw = fs // 2, ff.getlength(FOOT)
    bx, by = (w - tw) / 2 - pad, h - fs * 3.2
    d.rounded_rectangle((bx, by, bx + tw + 2 * pad, by + fs + 2 * pad), radius=fs, fill=(0, 0, 0, 150))
    d.text((bx + pad, by + pad * 0.8), FOOT, font=ff, fill=(255, 255, 255, 235))
    return out


def mark_video(src, dst, png):
    """Burns png over every frame of src; the sound is copied as it is."""
    subprocess.run([FFMPEG, '-y', '-hide_banner', '-loglevel', 'error', '-i', src, '-i', png,
                    '-filter_complex', '[0:v][1:v]overlay=0:0,format=yuv420p[v]', '-map', '[v]', '-map', '0:a?',
                    '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-c:a', 'copy', '-movflags', '+faststart', dst],
                   check=True, timeout=300)


def mark_image(src, dst):
    im = Image.open(src).convert('RGBA')
    im.alpha_composite(overlay(*im.size))
    im.convert('RGB').save(dst)


def sample(out, dest, manifest, log=print):
    """Copies the pack in out to dest with every video and image watermarked, a SAMPLE.txt and a
    zip of its own. Returns the sample's manifest: the pack's, with sample set and the new zip."""
    if os.path.exists(dest):
        shutil.rmtree(dest)
    clean_zip = manifest.get('zip') or ''
    shutil.copytree(out, dest, ignore=lambda d, names: [n for n in names if os.path.samefile(d, out) and n == clean_zip])
    png = os.path.join(dest, '.watermark.png')
    overlay(W, H).save(png)
    try:
        for ad in manifest.get('ads', []):
            f = ad['files']
            if f.get('video'):
                log(f'Marking the sample: {f["video"]}')
                mark_video(os.path.join(out, 'videos', f['video']), os.path.join(dest, 'videos', f['video']), png)
            for name in (f.get('stills') or {}).values():
                mark_image(os.path.join(out, 'images', name), os.path.join(dest, 'images', name))
    finally:
        os.remove(png)
    with open(os.path.join(dest, 'SAMPLE.txt'), 'w') as fh:
        fh.write(NOTE)
    m = dict(manifest, sample=True, zip=(clean_zip.replace('-ad-pack.zip', '-sample.zip').replace('-ads.zip', '-sample.zip')
                                        if clean_zip else 'sample.zip'))
    with open(os.path.join(dest, 'manifest.json'), 'w') as fh:
        json.dump(m, fh, indent=2)
    with zipfile.ZipFile(os.path.join(dest, m['zip']), 'w', zipfile.ZIP_DEFLATED) as z:
        for root, _, names in os.walk(dest):
            for n in sorted(names):
                p = os.path.join(root, n)
                rel = os.path.relpath(p, dest)
                if rel == m['zip'] or rel.startswith('vo' + os.sep) or n.endswith('-name.mp3'):
                    continue
                z.write(p, rel)
    return m
