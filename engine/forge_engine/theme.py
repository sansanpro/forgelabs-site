"""Turns a customer's brand colours into an ad theme that stays readable.

A theme is the background (two colours, for gradients), its glow, the text colour and a muted
version of it, the accent (hook emphasis, benefit line, button) and a second accent, the button
label colour, the caption panel and its text, and the caption highlight. Explicit colours in the job
win; anything missing is derived from the accent and the light or dark style, and the accent is
nudged until it meets 4.5:1 against the background.

palette() reads the brand colours out of the app icon and screenshots, so an ad takes the app's own
colours instead of the default orange on brown.
"""
import colorsys

from PIL import Image


def hex_rgb(v):
    if isinstance(v, (list, tuple)):
        return tuple(int(c) for c in v[:3])
    v = str(v).lstrip('#')
    if len(v) == 3:
        v = ''.join(c * 2 for c in v)
    return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))


def rgb_hex(c):
    return '#%02X%02X%02X' % tuple(c)


def mix(a, b, t):
    """t of a, the rest b."""
    return tuple(round(a[i] * t + b[i] * (1 - t)) for i in range(3))


def luminance(c):
    def ch(v):
        v /= 255
        return v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4
    r, g, b = (ch(x) for x in c)
    return .2126 * r + .7152 * g + .0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + .05) / (lb + .05)


def hsv(c):
    return colorsys.rgb_to_hsv(*(x / 255 for x in c))


def from_hsv(h, s, v):
    return tuple(round(x * 255) for x in colorsys.hsv_to_rgb(h % 1, max(0, min(1, s)), max(0, min(1, v))))


def _towards(c, target, against, need):
    """Moves c towards target until it reaches the contrast it needs against `against`."""
    for i in range(21):
        out = mix(target, c, i / 20)
        if contrast(out, against) >= need:
            return out
    return target


def palette(images):
    """The brand colours in a list of (image, weight): the icon counts most. Returns up to two
    colours, most characteristic first, or [] when everything is grey, white or black (a
    monochrome app keeps the default accent)."""
    share = {}
    for im, weight in images:
        small = im.convert('RGB')
        small.thumbnail((96, 96))
        q = small.quantize(colors=12, method=Image.Quantize.MEDIANCUT)
        pal, total = q.getpalette(), small.width * small.height
        for count, idx in q.getcolors() or []:
            c = tuple(pal[idx * 3: idx * 3 + 3])
            share[c] = share.get(c, 0) + weight * count / total
    scored = []
    for c, n in share.items():
        h, s, v = hsv(c)
        if s < .22 or v < .25 or (s < .35 and v > .9):
            continue  # greys, blacks, near-whites
        scored.append((n * (.35 + s) * (.5 + v), c))
    scored.sort(reverse=True)
    out = []
    for _, c in scored:
        if not out or min(abs(hsv(c)[0] - hsv(o)[0]) % 1 for o in out) > .08:
            out.append(c)
        if len(out) == 2:
            break
    return out


def build(spec=None):
    """spec: style (dark | light), accent, accent2, and optionally bg, bg2, glow, text, on, highlight."""
    spec = dict(spec or {})
    style = spec.get('style', 'dark')
    accent = hex_rgb(spec.get('accent', '#FF7A2E'))
    h, s, v = hsv(accent)
    a2 = hex_rgb(spec['accent2']) if spec.get('accent2') else from_hsv(h + .09, s * .9, v)
    exact = 'accent' in spec and 'bg' in spec
    if style == 'light':
        bg = hex_rgb(spec['bg']) if 'bg' in spec else from_hsv(h, min(.07, s), .985)
        bg2 = hex_rgb(spec['bg2']) if 'bg2' in spec else from_hsv(hsv(a2)[0], min(.16, hsv(a2)[1]), .95)
        text = hex_rgb(spec['text']) if 'text' in spec else from_hsv(h, min(.35, s), .12)
        accent = accent if exact else _towards(accent, (0, 0, 0), bg, 4.5)
        glow = hex_rgb(spec['glow']) if 'glow' in spec else mix(accent, bg, .16)
    else:
        if 'bg' in spec:
            bg = hex_rgb(spec['bg'])
        elif 'accent' in spec and spec.get('accent', '').upper() == '#FF7A2E' and 'accent2' not in spec:
            bg = mix(accent, (12, 8, 10), .08)  # the original look
        else:
            bg = from_hsv(h, min(.6, s * .8), .11)
        bg2 = hex_rgb(spec['bg2']) if 'bg2' in spec else from_hsv(hsv(a2)[0], min(.6, hsv(a2)[1] * .8), .2)
        text = hex_rgb(spec['text']) if 'text' in spec else (250, 247, 243)
        accent = accent if exact else _towards(accent, (255, 255, 255), bg, 4.5)
        glow = hex_rgb(spec['glow']) if 'glow' in spec else mix(accent, bg, .26)
    if 'on' in spec:
        on = hex_rgb(spec['on'])
    else:
        dark, white = (24, 16, 20), (255, 255, 255)
        on = dark if contrast(dark, accent) >= contrast(white, accent) else white
    # Captions sit on a dark panel on every theme, tinted with the brand, so the highlight is measured against it
    panel = from_hsv(h, min(.5, s * .6), .09) if s > .15 else (20, 10, 16)
    highlight = hex_rgb(spec['highlight']) if 'highlight' in spec else _towards(mix(accent, (255, 255, 255), .7), (255, 255, 255), panel, 7)
    muted = mix(text, bg, .62)
    return dict(style=style, bg=bg, bg2=bg2, glow=glow, text=text, muted=muted, accent=accent, accent2=a2,
                on=on, highlight=highlight, panel=panel, panel_text=(255, 255, 255))


def from_images(spec, images):
    """The theme with the accent read from the images, unless the customer picked one."""
    spec = dict(spec or {})
    if spec.get('accent') and spec.get('picked', True):
        return build(spec)
    found = palette(images)
    if found:
        spec['accent'] = rgb_hex(found[0])
        if len(found) > 1:
            spec['accent2'] = rgb_hex(found[1])
    return build(spec)
