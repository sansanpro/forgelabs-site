"""What suits each kind of app: the font, the music, the voices and the templates a set gets when
the customer leaves them on auto. Different apps, and different sets for one app, shouldn't look or
sound alike, so the defaults vary with the app's category and its name.
"""
import re
import zlib

# The ElevenLabs voices the Studio offers (assets/studio.js VOICES, engine/worker.py VOICES)
VOICES = {
    'JBFqnCBsd6RMkjVDRZzb': ('George', 'UK', 'male', 'calm'),
    'Xb7hH8MSUJpSbSDYk0k2': ('Alice', 'UK', 'female', 'calm'),
    'nPczCjzI2devNBz1zQrb': ('Brian', 'US', 'male', 'calm'),
    'EXAVITQu4vr4xnSDxMaL': ('Sarah', 'US', 'female', 'calm'),
    'TX3LPaxmHKxFdv7VOQHJ': ('Liam', 'US', 'male', 'upbeat'),
    'cgSgspJ2msm6clMCkdW9': ('Jessica', 'US', 'female', 'upbeat'),
    'IKne3meq5aSn9XLyUdCD': ('Charlie', 'AU', 'male', 'upbeat'),
    'SAz9YHcvj6GT2YYXdXww': ('River', 'US', 'neutral', 'calm'),
}

# How the voice reads: polished (steady, brisk) or conversational (looser, like someone talking)
DELIVERY = {
    'polished': {'stability': .5, 'similarity': .75, 'style': 0.0, 'speed': 1.12},
    'conversational': {'stability': .32, 'similarity': .8, 'style': .35, 'speed': 1.04},
}

TEMPLATES = ['demo', 'problem', 'compare', 'features', 'showcase', 'ugc']  # templates.TEMPLATES, in the Studio's order

STYLE = {  # font for headings, font for the rest, music mood, voice mood, templates that suit it, best first
    'fitness': ('outfit', 'outfit', 'upbeat', 'upbeat', ['demo', 'problem']),
    'health': ('outfit', 'outfit', 'upbeat', 'calm', ['problem', 'features']),
    'habits': ('outfit', 'outfit', 'upbeat', 'upbeat', ['demo', 'problem']),
    'finance': ('manrope', 'manrope', 'calm', 'calm', ['features', 'compare']),
    'productivity': ('dmsans', 'dmsans', 'calm', 'calm', ['compare', 'features']),
    'education': ('nunito', 'nunito', 'warm', 'upbeat', ['features', 'problem']),
    'kids': ('nunito', 'nunito', 'playful', 'upbeat', ['demo', 'features']),
    'games': ('bricolage', 'spacegrotesk', 'energetic', 'upbeat', ['demo', 'features']),
    'social': ('sora', 'sora', 'upbeat', 'upbeat', ['demo', 'compare']),
    'dating': ('sora', 'sora', 'warm', 'calm', ['problem', 'demo']),
    'lifestyle': ('fraunces', 'dmsans', 'warm', 'calm', ['features', 'compare']),
    'food': ('fraunces', 'dmsans', 'warm', 'upbeat', ['demo', 'features']),
    'travel': ('fraunces', 'dmsans', 'warm', 'calm', ['features', 'demo']),
    'shopping': ('jakarta', 'jakarta', 'upbeat', 'upbeat', ['demo', 'compare']),
    'general': ('jakarta', 'jakarta', 'warm', 'calm', ['features', 'demo']),
}

# The words that put an app in a category, from its store genre and its one-line description. First match wins.
WORDS = [
    ('habits', r'\bhabits?\b|\bstreaks?\b|\broutines?\b'),
    ('fitness', r'\b(fitness|workouts?|gym|running|runs?|exercis\w*|yoga|steps|training)\b'),
    ('health', r'\b(health\w*|medical|meditat\w*|sleep|therapy|mental|diet\w*|nutrition|calories|weight)\b'),
    ('finance', r'\b(financ\w*|budget\w*|money|banking|invest\w*|stocks?|savings?|expenses?|spending|tax(es)?|crypto\w*|loans?|credit)\b'),
    ('productivity', r'\b(productiv\w*|tasks?|to-?dos?|notes?|calendar|planner|focus|projects?|business|utilities|work)\b'),
    ('education', r'\b(educat\w*|learn\w*|language|lessons?|study|studying|courses?|quiz\w*|school|reference|books?)\b'),
    ('kids', r'\b(kids?|children|child|toddlers?|preschool\w*)\b'),
    ('games', r'\b(games?|gaming|puzzles?|arcade|casual|trivia)\b'),
    ('dating', r'\b(dating|singles|matchmaking)\b'),
    ('social', r'\b(social|friends|chat|messag\w*|community|photo\w*|video|entertainment|music)\b'),
    ('food', r'\b(food|drink|recipes?|cook\w*|meals?|restaurants?)\b'),
    ('travel', r'\b(travel|trips?|flights?|hotels?|navigation|maps?)\b'),
    ('shopping', r'\b(shop\w*|deals?|coupons?|store|fashion)\b'),
    ('lifestyle', r'\b(lifestyle|home|weather|astrology|journal\w*|beauty)\b'),
]

ANGLE_TEMPLATE = {'pain': 'problem', 'problem': 'problem', 'comparison': 'compare', 'watch': 'demo',
                  'result': 'features', 'outcome': 'features', 'proof': 'features'}


def category(*texts):
    """The kind of app, from its store genre, its ad-policy category and its description."""
    text = ' '.join(t for t in texts if t).lower()
    for key, pattern in WORDS:
        if re.search(pattern, text):
            return key
    return 'general'


def style(cat):
    return STYLE.get(cat, STYLE['general'])


def pick(options, name, salt=''):
    """One of the options, the same every time for the same app, different between apps."""
    return options[zlib.crc32(f'{salt}:{name}'.lower().encode()) % len(options)]


def voice_for(cat, name):
    """A voice that suits the category, varied by app, so not every ad has the same voice."""
    mood = style(cat)[3]
    options = [v for v, (_, _, _, m) in VOICES.items() if m == mood] or list(VOICES)
    return pick(options, name, 'voice')


def template_for(cat, angles=(), selfie=False):
    """The template for a set: the category's favourite, swayed by the hooks' angles."""
    if selfie and 'ugc' in TEMPLATES:
        return 'ugc'
    votes = {t: 0.0 for t in TEMPLATES}
    for rank, t in enumerate(style(cat)[4]):
        if t in votes:
            votes[t] += 3 - rank
    for a in angles:
        t = ANGLE_TEMPLATE.get(a)
        if t in votes:
            votes[t] += 1
    return max(TEMPLATES, key=lambda t: (votes[t], -TEMPLATES.index(t)))
