"""Draws a made-up budgeting app ("Ledgerling") as a second fixture from a different category than
Habitly: finance, with its own colours, screens, a screen recording and an icon. The templates,
fonts, music and voices that suit finance apps are tried on it.

    .venv/bin/python -m tests.make_fixture_finance       writes tests/fixture-finance/
"""
import math
import os
import subprocess
import sys

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from forge_engine.render import FFMPEG, F  # noqa: E402

OUT = os.path.join(HERE, 'fixture-finance')
W, H = 1179, 2556
GREEN, DEEP, INK, MUTED, BG, CARD = (16, 185, 129), (6, 78, 59), (15, 23, 42), (100, 116, 139), (241, 245, 243), (255, 255, 255)
RED, AMBER, BLUE, VIOLET = (239, 68, 68), (245, 158, 11), (59, 130, 246), (139, 92, 246)
SPEND = [('Groceries', 412, GREEN), ('Rent', 1200, BLUE), ('Eating out', 236, AMBER), ('Transport', 98, VIOLET)]
TRANSACTIONS = [('Corner Market', 'Groceries', -38.20), ('Metro card', 'Transport', -25.00), ('Salary', 'Income', 2850.00),
                ('Thai Garden', 'Eating out', -41.60), ('Bookshop', 'Fun', -18.99), ('Corner Market', 'Groceries', -22.75),
                ('Electric bill', 'Bills', -64.10), ('Coffee Lab', 'Eating out', -4.80), ('Gym', 'Health', -35.00),
                ('Bakery', 'Groceries', -7.40), ('Cinema', 'Fun', -24.00), ('Pharmacy', 'Health', -12.30)]


def status_bar(d, ink=INK):
    d.text((128, 52), '9:41', font=F(52, 600), fill=ink)
    for i, h in enumerate((18, 26, 34, 42)):
        d.rounded_rectangle((W - 250 + i * 18, 104 - h, W - 238 + i * 18, 104), 3, fill=ink)
    d.rounded_rectangle((W - 150, 70, W - 76, 106), 10, outline=ink, width=4)
    d.rounded_rectangle((W - 144, 76, W - 96, 100), 6, fill=ink)


def tab_bar(d, on):
    d.rectangle((0, H - 230, W, H), fill=CARD)
    for i, t in enumerate(['Home', 'Activity', 'Budgets', 'Goals']):
        d.text((90 + i * 270, H - 160), t, font=F(42, 700 if i == on else 500), fill=GREEN if i == on else MUTED)


def screen(title, sub):
    im = Image.new('RGB', (W, H), BG)
    d = ImageDraw.Draw(im)
    status_bar(d)
    d.text((72, 200), title, font=F(92, 800), fill=INK)
    d.text((72, 318), sub, font=F(44, 500), fill=MUTED)
    return im, d


def home():
    im, d = screen('October', 'Left to spend this month')
    d.rounded_rectangle((60, 420, W - 60, 760), 52, fill=DEEP)
    d.text((112, 470), 'Left to spend', font=F(46, 600), fill=(167, 243, 208))
    d.text((112, 548), '$1,254.30', font=F(120, 800), fill=(255, 255, 255))
    d.text((112, 690), '12 days to go  ·  on track', font=F(40, 500), fill=(167, 243, 208))
    # Where it went: a ring chart and its legend
    d.rounded_rectangle((60, 810, W - 60, 1760), 52, fill=CARD)
    d.text((112, 860), 'Where it went', font=F(56, 800), fill=INK)
    cx, cy, r = 360, 1330, 230
    total = sum(v for _, v, _ in SPEND)
    a = -90
    for name, v, c in SPEND:
        b = a + 360 * v / total
        d.pieslice((cx - r, cy - r, cx + r, cy + r), a, b, fill=c)
        a = b
    d.ellipse((cx - 140, cy - 140, cx + 140, cy + 140), fill=CARD)
    d.text((cx - 110, cy - 40), '$1,946', font=F(64, 800), fill=INK)
    for i, (name, v, c) in enumerate(SPEND):
        y = 1080 + i * 130
        d.rounded_rectangle((680, y, 720, y + 40), 10, fill=c)
        d.text((745, y - 6), name, font=F(42, 600), fill=INK)
        d.text((745, y + 44), f'${v:,}', font=F(38, 500), fill=MUTED)
    tab_bar(d, 0)
    return im


def activity(offset=0, highlight=None):
    im, d = screen('Activity', 'This week')
    y = 430 - offset
    for i, (name, cat, amt) in enumerate(TRANSACTIONS):
        if 380 < y < H - 330:
            fill = (220, 252, 231) if highlight == i else CARD
            d.rounded_rectangle((60, y, W - 60, y + 170), 40, fill=fill)
            d.ellipse((100, y + 35, 200, y + 135), fill=(209, 250, 229) if amt > 0 else (226, 232, 240))
            d.text((132, y + 52), name[0], font=F(52, 800), fill=DEEP if amt > 0 else INK)
            d.text((235, y + 36), name, font=F(50, 700), fill=INK)
            d.text((235, y + 100), cat, font=F(38, 500), fill=MUTED)
            s = f'+${amt:,.2f}' if amt > 0 else f'-${-amt:,.2f}'
            d.text((W - 100 - F(50, 700).getlength(s), y + 55), s, font=F(50, 700), fill=GREEN if amt > 0 else INK)
        y += 195
    tab_bar(d, 1)
    return im


def budgets():
    im, d = screen('Budgets', 'October, 19 days in')
    rows = [('Groceries', 412, 550), ('Eating out', 236, 220), ('Transport', 98, 160), ('Fun', 131, 200), ('Health', 47, 120)]
    y = 430
    for name, spent, cap in rows:
        over = spent > cap
        d.rounded_rectangle((60, y, W - 60, y + 250), 44, fill=CARD)
        d.text((110, y + 40), name, font=F(54, 700), fill=INK)
        t = f'${spent} of ${cap}'
        d.text((W - 110 - F(42, 600).getlength(t), y + 50), t, font=F(42, 600), fill=RED if over else MUTED)
        d.rounded_rectangle((110, y + 150, W - 110, y + 194), 22, fill=(226, 232, 240))
        d.rounded_rectangle((110, y + 150, 110 + (W - 220) * min(1, spent / cap), y + 194), 22, fill=RED if over else GREEN)
        y += 290
    tab_bar(d, 2)
    return im


def goal(progress=.62):
    im, d = screen('Goals', 'Saving for')
    d.rounded_rectangle((60, 420, W - 60, 1500), 52, fill=CARD)
    d.text((112, 480), 'Trip to Lisbon', font=F(70, 800), fill=INK)
    cx, cy, r = W // 2, 1000, 300
    d.arc((cx - r, cy - r, cx + r, cy + r), 0, 360, fill=(226, 232, 240), width=56)
    d.arc((cx - r, cy - r, cx + r, cy + r), -90, -90 + 360 * progress, fill=GREEN, width=56)
    d.text((cx - 130, cy - 80), f'{int(progress * 100)}%', font=F(130, 800), fill=INK)
    d.text((cx - 175, cy + 70), f'${int(1500 * progress):,} of $1,500', font=F(44, 600), fill=MUTED)
    d.rounded_rectangle((112, 1560, W - 112, 1720), 50, fill=GREEN)
    d.text((W // 2 - 210, 1600), 'Add $50 now', font=F(64, 800), fill=(255, 255, 255))
    tab_bar(d, 3)
    return im


def icon():
    im = Image.new('RGB', (512, 512), GREEN)
    d = ImageDraw.Draw(im)
    d.ellipse((126, 126, 386, 386), outline=(255, 255, 255), width=34)
    d.line((256, 170, 256, 342), fill=(255, 255, 255), width=30)
    d.arc((196, 196, 316, 276), 200, 360, fill=(255, 255, 255), width=26)
    return im


def main():
    os.makedirs(OUT, exist_ok=True)
    home().save(f'{OUT}/home.png')
    activity().save(f'{OUT}/activity.png')
    budgets().save(f'{OUT}/budgets.png')
    goal().save(f'{OUT}/goal.png')
    icon().save(f'{OUT}/icon.png')
    # A screen recording: scrolling the week's spending, then the goal ring filling as $50 is added, 8 s, half size
    p = subprocess.Popen([FFMPEG, '-y', '-hide_banner', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                          '-s', '590x1278', '-r', '30', '-i', '-', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
                          f'{OUT}/walkthrough.mp4'], stdin=subprocess.PIPE)
    for i in range(240):
        if i < 120:
            frame = activity(offset=int(min(i, 100) * 7), highlight=3 if 70 < i < 120 else None)
        else:
            q = min(1, max(0, (i - 150) / 40))
            frame = goal(.62 + (1 - math.cos(q * math.pi)) / 2 * .033)
        p.stdin.write(frame.resize((590, 1278)).tobytes())
    p.stdin.close(); p.wait()
    print('wrote', sorted(os.listdir(OUT)))


if __name__ == '__main__':
    main()
