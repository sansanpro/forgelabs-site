"""Downloads the ad fonts (all under the SIL Open Font License) from the google/fonts repository
into assets/fonts/, with each family's licence in assets/fonts/licenses/.

    .venv/bin/python tools/get_fonts.py

forge_engine/fonts.py lists what each font is for. Inter.ttf was there before and stays as it is.
"""
import os
import sys

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), 'assets', 'fonts')
BASE = 'https://raw.githubusercontent.com/google/fonts/main/ofl'
FAMILIES = {  # key: (folder in google/fonts, variable font file)
    'manrope': ('manrope', 'Manrope[wght].ttf'),
    'dmsans': ('dmsans', 'DMSans[opsz,wght].ttf'),
    'sora': ('sora', 'Sora[wght].ttf'),
    'outfit': ('outfit', 'Outfit[wght].ttf'),
    'nunito': ('nunito', 'Nunito[wght].ttf'),
    'fraunces': ('fraunces', 'Fraunces[SOFT,WONK,opsz,wght].ttf'),
    'spacegrotesk': ('spacegrotesk', 'SpaceGrotesk[wght].ttf'),
    'jakarta': ('plusjakartasans', 'PlusJakartaSans[wght].ttf'),
    'bricolage': ('bricolagegrotesque', 'BricolageGrotesque[opsz,wdth,wght].ttf'),
}


def main():
    os.makedirs(os.path.join(OUT, 'licenses'), exist_ok=True)
    for key, (folder, name) in FAMILIES.items():
        for src, dst in ((name, f'{key}.ttf'), ('OFL.txt', os.path.join('licenses', f'{key}-OFL.txt'))):
            r = requests.get(f'{BASE}/{folder}/{requests.utils.quote(src)}', timeout=60)
            if r.status_code != 200:
                sys.exit(f'{folder}/{src}: {r.status_code}')
            with open(os.path.join(OUT, dst), 'wb') as f:
                f.write(r.content)
        print(f'{key}: {name}')


if __name__ == '__main__':
    main()
