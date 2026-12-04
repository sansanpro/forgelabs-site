"""The music bed: ducked 12 to 18 dB under the voice, back up between phrases, faded at both ends,
looped to fill a long ad, and mixed into the video. Uses a made-up tone instead of a composed
track, so it needs no ElevenLabs key.

    .venv/bin/python -m tests.test_music     from engine/
"""
import os
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from forge_engine import music, render  # noqa: E402

WORDS = [{'w': 'One', 's': 1.0, 'e': 1.4}, {'w': 'two', 's': 1.45, 'e': 1.9}, {'w': 'three.', 's': 2.0, 'e': 2.6},
         {'w': 'Four', 's': 5.0, 'e': 5.5}, {'w': 'five.', 's': 5.6, 'e': 6.2}]


def tone(path, seconds):
    subprocess.run([render.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', f'sine=frequency=220:duration={seconds}',
                    '-ar', str(music.RATE), path], check=True)


def level(x, a, b):
    seg = x[int(a * music.RATE):int(b * music.RATE)]
    return 20 * np.log10(np.sqrt(np.mean(seg ** 2)) + 1e-12)


def test_ducking():
    with tempfile.TemporaryDirectory() as d:
        track = os.path.join(d, 'track.wav')
        tone(track, 4)  # shorter than the ad: it has to loop
        out = music.bed(track, WORDS, 9.0, os.path.join(d, 'bed.wav'))
        x = music.decode(out)
        assert abs(len(x) / music.RATE - 9.0) < .01, len(x)
        gap, under = level(x, 3.4, 4.4), level(x, 1.6, 2.4)
        assert abs(gap - music.BED_DB) < 1.5, f'between phrases the bed is at {gap:.1f} dB'
        assert 12 <= gap - under <= 18, f'under the voice it drops {gap - under:.1f} dB'
        assert level(x, 5.2, 6.0) < gap - 12, 'ducked under the second phrase too'
        assert level(x, 0, .05) < gap - 20 and level(x, 8.95, 9.0) < gap - 20, 'faded in and out'
    print(f'test_ducking passed ({gap - under:.1f} dB under the voice)')


def test_mixed_into_the_video():
    """encode() puts the bed under the voice: louder where the voice is quiet than with no bed."""
    with tempfile.TemporaryDirectory() as d:
        track, voice = os.path.join(d, 'track.wav'), os.path.join(d, 'voice.wav')
        tone(track, 9)
        subprocess.run([render.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=mono', '-t', '9', voice], check=True)
        bed = music.bed(track, WORDS, 9.0, os.path.join(d, 'bed.wav'))

        class Still:  # the smallest thing encode() can draw
            end, fx = 9.0, {'sfx': False}
            frame = staticmethod(lambda t: render.Image.new('RGB', (render.W, render.H)))
            sound_cues = staticmethod(lambda: [])
        out = os.path.join(d, 'ad.mp4')
        render.Cut.encode(Still, out, voice, music=bed)
        x = music.decode(out)
        assert level(x, 3.4, 4.4) > -40, f'the bed should be heard between phrases ({level(x, 3.4, 4.4):.1f} dB)'
    print('test_mixed_into_the_video passed')


if __name__ == '__main__':
    test_ducking()
    test_mixed_into_the_video()
    print('passed')
