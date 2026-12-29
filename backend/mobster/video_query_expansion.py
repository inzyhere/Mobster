"""Small auditable multilingual lexical expansion, not an embedding model.

Do not translate names, episode numbers, or arbitrary user text. Every
alternative is explicit; exact query words always have higher priority.
"""
import unicodedata

# Only conservative, unambiguous topic aliases. No external translation API.
_GROUPS = (
    ("guitar", "गिटार", "گٹار"),
    ("piano", "पियानो", "پیانو"),
    ("violin", "वायलिन", "وائلن", "वायोलिन"),
    ("drums", "ड्रम", "ڈرم", "drum"),
    ("jazz", "जैज़", "جاز", "जैज"),
    ("lesson", "पाठ", "سبق", "lessons", "learn", "सीखें", "सीखिए", "سیکھیں", "seekhen", "sikhe", "seekhe", "शिका"),
    ("music", "संगीत", "موسیقی"),
    ("cricket", "क्रिकेट", "کرکٹ"),
    ("football", "फुटबॉल", "فٹبال"),
    ("science", "विज्ञान", "سائنس"),
    ("mathematics", "गणित", "ریاضی"),
    ("astronomy", "खगोलशास्त्र", "فلکیات"),
    ("documentary", "डॉक्यूमेंट्री", "دستاویزی", "documentaries", "वृत्तचित्र", "माहितीपट"),
    ("animation", "एनिमेशन", "اینیمیشن"),
    ("story", "कहानी", "کہانی", "kahani", "kahaani"),
    ("shayari", "शायरी", "شاعری", "shairi"),
    ("comedy", "कॉमेडी", "کامیڈی"),
    ("song", "गाना", "گانا", "gaana", "gana"),
    ("recipe", "रेसिपी", "ریسپی", "recipie", "pakvidhi", "पाककृती", "पाकविधि"),
    ("tutorial", "ट्यूटोरियल", "ٹیوٹوریل", "tutoral", "tutorials", "ट्युटोरियल"),
    ("interview", "साक्षात्कार", "انٹرویو", "interviews", "इंटरव्यू"),
    ("highlights", "हाइलाइट्स", "جھلکیاں", "highlight"),
    ("hindi", "हिंदी", "ہندی", "हिन्दी"),
    ("marathi", "मराठी", "مراٹھی"),
    ("telugu", "तेलुगु", "تیلگو", "తెలుగు"),
    ("tamil", "तमिल", "تمل", "தமிழ்"),
    ("travel", "यात्रा", "سفر", "safar", "yatra", "प्रवास"),
    ("tourism", "पर्यटन", "سیاحت", "paryatan"),
    ("historical", "ऐतिहासिक", "تاریخی", "aitihasik", "aithihasik"),
    ("programming", "प्रोग्रामिंग", "پروگرامنگ"),
    ("computer", "कंप्यूटर", "کمپیوٹر", "संगणक"),
    ("cooking", "पाककला", "پکانا"),
    ("urdu", "उर्दू", "اردو"),
    ("dance", "नृत्य", "رقص", "nritya", "raqs"),
    ("glacier", "ग्लेशियर", "گلیشیئر", "glaciers", "हिमनद", "ग्लेशियर्स", "گلیشیر"),
    ("river", "नदी", "دریا", "rivers", "नदियाँ", "नदियां"),
    ("valley", "घाटी", "وادی", "valleys", "घाटियाँ", "घाटियां", "وادیاں"),
    ("canyon", "कैन्यन", "کینین", "canyons", "कैनियन"),
    ("mountain", "पहाड़", "پہاڑ", "mountains", "पर्वत"),
    ("history", "इतिहास", "تاریخ", "itihaas", "itihas"),
)
_ALIASES = {word: group for group in _GROUPS for word in group}
MAX_VARIANTS = 8


def variants(words):
    """Original first, then bounded single-token and full-language variants."""
    original = tuple(words)
    output = [original]
    if not original or len(original)>24:
        return output
    def add(candidate):
        candidate=tuple(candidate)
        if candidate not in output and len(output)<MAX_VARIANTS:
            output.append(candidate)
    # Whole-language alternatives first; mixed-script queries still retain
    # unrecognized tokens unchanged (including names and numeric intent).
    for language in range(3):
        add(_ALIASES[word][language] if word in _ALIASES else word for word in original)
    # Prefer one complete romanized form for known topics before single-word
    # alternatives; never generate a phonetic rewrite of unknown names.
    add(_ALIASES[word][3] if word in _ALIASES and len(_ALIASES[word])>3
        else word for word in original)
    for i,word in enumerate(original):
        for alternative in _ALIASES.get(word,()):
            add(original[:i]+(alternative,)+original[i+1:])
    return output


# "Form" or "shape" in isolation is ambiguous. Restrict this verb
# group to physical geography and require every other query term.
_LANDFORM_VERBS = ('shape', 'shapes', 'carve', 'carves', 'carved',
                   'form', 'forms', 'formed', 'बनाते', 'बनाती', 'بناتے', 'بناتی')


def landform_context(words):
    concepts = {topic_concept(w) for w in words}
    return (bool(concepts & {'river', 'glacier'})
            and bool(concepts & {'valley', 'canyon', 'mountain'}))


def landform_relation(words):
    return (bool(set(words).intersection(_LANDFORM_VERBS))
            and landform_context(words))


# Only in media production instructions with an explicitly counted tool.
# A verb such as "light" cannot stand in for the equipment itself.
_TOOLS = (('light','lamp'), ('lights','lamps'), ('microphone','mic'),
          ('microphones','mics'), ('camera','cam'), ('cameras','cams'))
_TOOL_FORMS = {word:group for group in _TOOLS for word in group}
_PRODUCTION_ACTIONS = frozenset({'film','shoot','record','light','photograph'})
_TOOL_CONNECTORS = ('with', 'using')
_LIGHTING_ACTIONS = ('light', 'lighting')
_COUNTS = frozenset('one two three four five six seven eight nine ten'.split())


def counted_tool(words):
    if (5 <= len(words) <= 24 and words[0] in _PRODUCTION_ACTIONS
            and words[-3] in _TOOL_CONNECTORS and words[-2] in _COUNTS):
        return _TOOL_FORMS.get(words[-1], ())
    return ()


def tool_evidence(terms, tools, fields):
    """Require separate action and counted noun evidence in public metadata."""
    counted = False
    action = False
    for words in fields:
        for i, word in enumerate(words):
            # Permit a modifier such as "two wireless microphones" while
            # keeping "two cameras with one mic" distinct from "two mics".
            adjacent = i > 0 and words[i-1] == terms[-2]
            modified = (i > 1 and words[i-2] == terms[-2] and
                        words[i-1] not in _TOOL_FORMS and words[i-1] not in _COUNTS)
            if (adjacent or modified) and word in tools:
                counted = True
            elif (word == terms[0] or (terms[0] in tools and word in _PRODUCTION_ACTIONS)
                  or (terms[0] == 'light' and word in _LIGHTING_ACTIONS)):
                action = True
    return counted and action


def concept_groups(words):
    """One bounded synonym group per token, preserving names and numbers."""
    if not words or len(words)>24:
        return ()
    verbs = _LANDFORM_VERBS if landform_relation(words) else ()
    tools = counted_tool(words)
    groups = []
    for i, word in enumerate(words):
        aliases = verbs if word in verbs else _ALIASES.get(word, ())
        if tools:
            # Only the connector of a counted tool is interchangeable.
            # Keep "interview with <name>" and other subjects literal.
            if i == len(words)-1:
                aliases = tools
            elif i == len(words)-3:
                aliases = _TOOL_CONNECTORS
            elif i == 0 and word == 'light':
                aliases = _LIGHTING_ACTIONS
        groups.append(tuple(dict.fromkeys((word, *aliases))))
    return tuple(groups)


# Explicit lesson nouns. The broader "lesson" aliases also include verbs
# such as "learn", which on their own do not identify a lesson.
LESSON_TITLES = ("lesson", "lessons", "पाठ", "سبق")


def tutorial_subjects(groups):
    """A lesson or course can answer a tutorial only with its other concepts."""
    if not any("tutorial" in group for group in groups):
        return ()
    return tuple(group for group in groups if "tutorial" not in group)


def expanded_match(words, title_words):
    """Require every original concept, independently of its language."""
    groups = concept_groups(words)
    title = set(title_words)
    return bool(groups and any(len(group)>1 for group in groups)
                and all(title.intersection(group) for group in groups))


def topic_concept(word):
    """Canonical key for reviewed topic aliases only, not arbitrary names."""
    group=_ALIASES.get(word)
    return group[0] if group else None


# Comparison only. These coarse consonant classes can veto a weak
# cross-script hit. Never index them, expand a query or award a match
# based on a shared class sequence. Unsupported scripts stay literal.
_NAME_PARTS = {ch:key for key,chars in (
    ('','aeiouअआइईउऊएऐओऔاآؤوئیےع'), ('k','kकکك'), ('kh','खخ'),
    ('g','gगگ'), ('gh','घغ'), ('ch','चچ'), ('chh','छ'), ('j','jजج'),
    ('jh','झ'), ('t','tतٹटتط'), ('th','थठ'), ('d','dदडدڈض'),
    ('dh','धढ'), ('n','nनणنں'), ('p','pपپ'), ('f','fफف'), ('b','bबب'),
    ('bh','भ'), ('m','mमم'), ('y','yय'), ('r','rरرڑ'), ('l','lलل'),
    ('v','vव'), ('s','sसسصث'), ('sh','शषش'), ('h','hहہھح'),
    ('z','zزذظ'), ('q','qق'), ('w','w'), ('x','x'), ('c','c'),
) for ch in chars}


def _name_key(word):
    letters = [ch for ch in unicodedata.normalize('NFD',word)
               if not unicodedata.category(ch).startswith('M')]
    if any(ch not in _NAME_PARTS for ch in letters):
        return None
    return ''.join(_NAME_PARTS[ch] for ch in letters)


def interview_subject_matches(subject, title):
    """Check whole name spans, including joined or split spellings."""
    if not 1 <= len(subject) <= 6:
        return True
    if set(subject) <= set(title):
        return True
    literal = ''.join(subject)
    key = _name_key(literal)
    def scripts(text):
        return {unicodedata.name(ch, '').split(' ')[0] for ch in text if ch.isalpha()}
    requested = scripts(literal)
    for i in range(len(title)):
        span = ''
        for part in title[i:i+6]:
            span += part
            if span == literal:
                return True
            if (key and len(key)>=4 and _name_key(span)==key
                    and scripts(span)!=requested):
                return True
    return False


def hashtag_groups(words):
    """Exact two-concept tags in submitted order, bounded for GIN retrieval.

    Both halves must be full query concepts. Do not perform substring
    matching, tokenize numbers or translate an unknown name.
    """
    if not 2 <= len(words) <= 6:
        return ()
    concepts=[topic_concept(w) or w for w in words]
    if any(not c.isascii() or not c.isalpha() or not 3<=len(c)<=24 for c in concepts):
        return ()
    tags=[[] for _ in concepts]
    for i,left in enumerate(concepts):
        for j in range(i+1,len(concepts)):
            right=concepts[j]
            if left==right:
                continue
            for joiner in ('','in'):
                compound=left+joiner+right
                tags[i].append(compound)
                tags[j].append(compound)
    return tuple(tuple(g) for g in tags) if all(tags) else ()


def spelling_groups(words):
    """Bounded one-edit recall, not a rewrite of the submitted query.

    Return (position, alternatives) for one possible typo at a time.
    Only Latin ASCII words are edited; other scripts are retained literally.
    Bound mixed-language phrases and total candidate expansion. Never
    rewrite numeric intent or drop other words.
    """
    if not 1 <= len(words) <= 12 or any(
            not word or len(word)>64 or not word[0].isalpha()
            or any(unicodedata.category(ch)[0] not in ("L","M") for ch in word)
            for word in words):
        return ()
    positions=[i for i,word in enumerate(words)
               if word.isascii() and word.isalpha() and 5<=len(word)<=12]
    if len(positions)>4:
        return ()
    alphabet = 'abcdefghijklmnopqrstuvwxyz'
    result = []
    for pos in positions:
        word=words[pos]
        edits = {word[:i]+word[i+1:] for i in range(len(word))}
        edits.update(word[:i]+word[i+1]+word[i]+word[i+2:]
                     for i in range(len(word)-1))
        edits.update(word[:i]+letter+word[i+1:]
                     for i in range(len(word)) for letter in alphabet)
        edits.update(word[:i]+letter+word[i:]
                     for i in range(len(word)+1) for letter in alphabet)
        edits.discard(word)
        result.append((pos, tuple(sorted(edits))))
    return tuple(result)


def spelling_match(words, title_words):
    title = set(title_words)
    missing = [i for i, word in enumerate(words) if word not in title]
    if len(missing) != 1:
        return False
    return any(pos == missing[0] and title.intersection(edits)
               for pos, edits in spelling_groups(words))


def spelling_tsquery(words):
    """Build a bound tsquery; keep non-Latin tokens quoted and unchanged."""
    clauses = []
    for pos, edits in spelling_groups(words):
        fixed=[word if word.isascii() else "'"+word+"'" for word in words]
        parts = fixed[:pos] + ['(' + ' | '.join(edits) + ')'] + fixed[pos+1:]
        clauses.append('(' + ' & '.join(parts) + ')')
    return ' | '.join(clauses)
