"""Captions write the app's name, not how the voice was told to say it: the Studio puts the spoken
name ("Habit-lee") into the call to action, and the captions file once showed it.

    .venv/bin/python -m tests.test_captions        from engine/
"""
import json
import os
import sys
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from forge_engine import job as jobs, pack  # noqa: E402


def fixture(**brand):
    with open(os.path.join(HERE, 'fixture.job.json')) as f:
        d = json.load(f)
    d['brand'].update(brand)
    d['cta'].pop('say', None)
    return d


def main():
    j = jobs.Job(fixture(spoken_name='Habit-lee'), HERE)
    assert j.cta['say'] == 'Download Habit-lee on the App Store.', j.cta['say']
    said = j.cta['say'].split()
    ad = SimpleNamespace(display=j.display, scenes=[{'kind': 'cta', 'lines': [(0, len(said))]}],
                         words=[{'w': w, 's': i * .4, 'e': i * .4 + .3} for i, w in enumerate(said)])
    assert 'Download Habitly on the App Store.' in pack.srt(ad), pack.srt(ad)
    print('the captions file writes the name')

    d = fixture(spoken_name='Habit-lee')
    d['display'] = {'Habit-lee': 'HABITLY'}
    assert jobs.Job(d, HERE).display['Habit-lee'] == 'HABITLY'
    print("the job's own spelling wins")

    assert jobs.Job(fixture(spoken_name='Habit Lee'), HERE).display == {}
    assert jobs.Job(fixture(), HERE).display == {}
    print('a spoken name of several words, or none, leaves the spellings alone')
    print('passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
