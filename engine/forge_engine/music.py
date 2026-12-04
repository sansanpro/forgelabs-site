"""The music bed under the voice: a short instrumental composed for each set with ElevenLabs Music,
in a mood that suits the app, then ducked under the voice.

    make(mood, seconds, out)          composes the set's track (spends ElevenLabs credits: about
                                      $0.15 a minute, so about 8 cents a set)
    bed(track, words, length, out)    the track levelled, looped or cut to one ad, faded in and out,
                                      and ducked by DUCK_DB wherever the voice speaks

Every ad in a set shares the track, so a hook test still compares only the hooks. The ducking
follows the voice's word timings, so it dips exactly where the words are, a little before each
phrase and back up after it.

Licence: ElevenLabs' music terms (elevenlabs.io/music-terms) allow all online and offline commercial
use on every paid plan, without attribution, except film, TV, radio and studio games, and through the
API from the Starter plan up. They forbid building and distributing a music library, which is why
each set gets a track of its own instead of the Studio keeping a library of tracks.
"""
import os
import subprocess
import wave

import numpy as np

from .render import FFMPEG
from .voice import API, VoiceError, post

RATE = 44100
BED_DB = -24.0    # the music's level (RMS, dBFS) where nobody speaks; the voice is levelled to -16 LUFS
DUCK_DB = -14.0   # how far the music drops while the voice speaks
MODEL = os.environ.get('FORGE_MUSIC_MODEL', 'music_v1')

MOODS = {
    'upbeat': 'Upbeat bright modern pop instrumental for a mobile app ad: punchy drums, plucky synths, claps, '
              'optimistic and energetic, steady 118 bpm groove, clean mix, no vocals',
    'calm': 'Calm minimal ambient electronic instrumental for a finance or productivity app ad: soft piano, warm '
            'pads, light percussion, focused and reassuring, 90 bpm, clean mix, no vocals',
    'warm': 'Warm acoustic indie instrumental for an app ad: fingerpicked guitar, soft kick, handclaps, friendly '
            'and hopeful, 100 bpm, clean mix, no vocals',
    'playful': 'Playful light instrumental for a family app ad: ukulele, glockenspiel, bouncy bass, cheerful, '
               '110 bpm, clean mix, no vocals',
    'energetic': 'Energetic electronic instrumental for a mobile game ad: driving synth bass, big drums, rising '
                 'arpeggios, exciting, 128 bpm, clean mix, no vocals',
}


def make(mood, seconds, out, key=None, log=print):
    """Composes an instrumental of `seconds` (10 to 60) in the mood into out (MP3). Keeps an existing
    file, so a re-run spends nothing."""
    if os.path.exists(out):
        return out
    key = key or os.environ.get('ELEVENLABS_API_KEY')
    if not key:
        raise VoiceError('ELEVENLABS_API_KEY is not set')
    log(f'Composing the music ({mood})')
    r = post(f'{API}/music', params={'output_format': 'mp3_44100_128'},
             headers={'xi-api-key': key, 'Content-Type': 'application/json'},
             json={'prompt': MOODS.get(mood, MOODS['warm']), 'music_length_ms': int(min(60, max(10, seconds)) * 1000),
                   'force_instrumental': True, 'model_id': MODEL}, timeout=240)
    if r.status_code != 200:
        raise VoiceError(f'ElevenLabs music failed ({r.status_code}): {r.text[:300]}')
    with open(out, 'wb') as f:
        f.write(r.content)
    return out


def decode(path):
    """The audio as mono samples in -1..1 at RATE."""
    r = subprocess.run([FFMPEG, '-v', 'error', '-i', path, '-f', 's16le', '-ac', '1', '-ar', str(RATE), '-'],
                       capture_output=True, check=True, timeout=120)
    return np.frombuffer(r.stdout, '<i2').astype(np.float64) / 32768


def speaking(words, gap=.35):
    """When the voice speaks: the word timings joined across pauses shorter than gap, as [[start, end]]."""
    spans = []
    for w in words:
        if spans and w['s'] - spans[-1][1] <= gap:
            spans[-1][1] = max(spans[-1][1], w['e'])
        else:
            spans.append([w['s'], w['e']])
    return spans


def envelope(words, n, attack=.12, release=.35):
    """The music's gain in dB for each of n samples: 0 where nobody speaks, DUCK_DB under the voice,
    sliding down over `attack` before each phrase and back up over `release` after it."""
    t = np.arange(n) / RATE
    duck = np.zeros(n)
    for s, e in speaking(words):
        down = np.clip((t - (s - attack)) / attack, 0, 1)
        up = np.clip(((e + release) - t) / release, 0, 1)
        duck = np.maximum(duck, np.minimum(down, up))
    return duck * DUCK_DB


def fit_length(x, n, xfade=.5):
    """x looped (with a short crossfade at each join) or cut to n samples."""
    if len(x) >= n:
        return x[:n].copy()
    k = int(xfade * RATE)
    out = x.copy()
    while len(out) < n:
        ramp = np.linspace(0, 1, k)
        out[-k:] = out[-k:] * (1 - ramp) + x[:k] * ramp
        out = np.concatenate([out, x[k:]])
    return out[:n]


def bed(track, words, length, out, fade_in=.4, fade_out=1.2):
    """Writes the bed for one ad (mono 16-bit WAV of `length` seconds) and returns out."""
    n = int(length * RATE)
    x = fit_length(decode(track), n)
    loud = x[np.abs(x) > 1e-4]
    rms = float(np.sqrt(np.mean(loud ** 2))) if len(loud) else 0.0
    if rms > 0:
        x *= 10 ** ((BED_DB - 20 * np.log10(rms)) / 20)
    x *= 10 ** (envelope(words, n) / 20)
    t = np.arange(n) / RATE
    x *= np.clip(t / fade_in, 0, 1) * np.clip((length - t) / fade_out, 0, 1)
    top = np.abs(x).max() if n else 0
    if top > .98:
        x *= .98 / top
    with wave.open(out, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((x * 32767).astype('<i2').tobytes())
    return out
