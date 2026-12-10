from __future__ import unicode_literals, division, absolute_import, print_function

__license__   = 'GPL v3'
__copyright__ = '2026, minermartijn'

import re
import unicodedata
from functools import lru_cache

from calibre_plugins.find_duplicates.matching import decode_udc, normalize_isbn

# Multi-language leading/trailing articles stripped during smart title normalisation
_ARTICLES = (
    'the', 'a', 'an',
    'der', 'die', 'das', 'ein', 'eine',
    'le', 'la', 'les', 'un', 'une', 'des',
    'el', 'los', 'las', 'una',
    'il', 'lo', 'gli', 'i',
    'het', 'een', 'de',
)
_LEADING_ARTICLE_PAT = re.compile(r'^(?:' + '|'.join(_ARTICLES) + r')\s+', re.IGNORECASE)
_TRAILING_ARTICLE_PAT = re.compile(r',\s*(?:' + '|'.join(_ARTICLES) + r')\s*$', re.IGNORECASE)
_EDITION_NOISE_PAT = re.compile(
    r'[\(\[\{][^)\]\}]*(?:\b(?:edition|ed\.?|illustrated|unabridged|abridged|reprint|'
    r'anniversary|deluxe|collector|kindle|ebook|audiobook|omnibus|anthology|novel|memoir)\b'
    r'|\b\d{4}\b)[^)\]\}]*[\)\]\}]',
    re.IGNORECASE,
)
_SUBTITLE_NOVEL_PAT = re.compile(r':\s*a\s+novel\s*$', re.IGNORECASE)
_AMPERSAND_PAT = re.compile(r'\s*(?:&|\+)\s*')
_PUNCT_PAT = re.compile(r'[^\w\s]', re.UNICODE)
_WHITESPACE_PAT = re.compile(r'\s+')

# Volume / book / part / issue markers (digits or Roman numerals)
_ROMAN_MAP = {
    'i': 1, 'ii': 2, 'iii': 3, 'iv': 4, 'v': 5,
    'vi': 6, 'vii': 7, 'viii': 8, 'ix': 9, 'x': 10,
    'xi': 11, 'xii': 12, 'xiii': 13, 'xiv': 14, 'xv': 15,
    'xvi': 16, 'xvii': 17, 'xviii': 18, 'xix': 19, 'xx': 20,
}
_EXPLICIT_VOL_PAT = re.compile(
    r'(?:\b(?:book|vol(?:ume)?|part|pt|episode|ep|issue|no|nr)\.?\s*|#\s*)'
    r'(\d+|[ivx]{1,5})\b',
    re.IGNORECASE,
)
_TRAILING_ROMAN_OR_NUM_PAT = re.compile(r'\b(\d+|[ivx]{1,4})\s*$', re.IGNORECASE)

# Author normalisation: strip honorifics and generational suffixes, keep surname particles
_AUTHOR_HONORIFICS = {'dr', 'sir', 'prof', 'professor', 'mr', 'mrs', 'ms', 'miss', 'rev', 'lord', 'lady'}
_AUTHOR_SUFFIXES = {'jr', 'sr', 'ii', 'iii', 'iv', 'phd', 'md', 'esq'}
_AUTHOR_PUNCT_PAT = re.compile(r'[^\w\s\'-]', re.UNICODE)


def _nfkc_casefold(text):
    if not text:
        return ''
    return unicodedata.normalize('NFKC', text).casefold().strip()


@lru_cache(maxsize=16384)
def extract_volume_tokens(title):
    '''
    Extract canonical numeric volume/edition markers from a title so that
    e.g. "Dune Book 1" vs "Dune Book 2" or "1984" vs "2001" are never merged.
    Returns a tuple of strings (e.g. ('1',), ('1984',)).
    '''
    if not title:
        return ()
    norm = _nfkc_casefold(title)
    tokens = []
    for match in _EXPLICIT_VOL_PAT.finditer(norm):
        val = match.group(1).lower()
        if val in _ROMAN_MAP:
            tokens.append(str(_ROMAN_MAP[val]))
        else:
            tokens.append(str(int(val)) if val.isdigit() else val)
    if not tokens:
        m = _TRAILING_ROMAN_OR_NUM_PAT.search(norm)
        if m:
            val = m.group(1).lower()
            if val in _ROMAN_MAP and len(norm.split()) > 1:
                tokens.append(str(_ROMAN_MAP[val]))
            elif val.isdigit():
                tokens.append(str(int(val)))
        else:
            # Standalone numeric titles such as "1984" or "2001"
            stripped = norm.strip()
            if stripped.isdigit():
                tokens.append(str(int(stripped)))
    return tuple(tokens)


@lru_cache(maxsize=16384)
def normalize_title_smart(title):
    '''
    Normalise a book title for similarity comparison:
    NFKC + casefold, transliterate accents, strip edition noise and articles,
    normalise &/+ to 'and', collapse punctuation and whitespace.
    '''
    if not title:
        return ''
    t = _nfkc_casefold(title)
    t = decode_udc(t)
    t = _EDITION_NOISE_PAT.sub(' ', t)
    t = _SUBTITLE_NOVEL_PAT.sub('', t)
    t = _TRAILING_ARTICLE_PAT.sub('', t)
    t = _AMPERSAND_PAT.sub(' and ', t)
    t = _PUNCT_PAT.sub(' ', t)
    t = _WHITESPACE_PAT.sub(' ', t).strip()
    t = _LEADING_ARTICLE_PAT.sub('', t).strip()
    return t


@lru_cache(maxsize=16384)
def normalize_author_tokens(author):
    '''
    Return a tuple of normalised author name tokens in First [Middle...] Last order.
    Preserves surname particles ('van', 'von', 'de', 'del', 'la', 'le') while
    stripping honorifics and suffixes.
    '''
    if not author:
        return ()
    au = _nfkc_casefold(author)
    au = decode_udc(au)
    if ',' in au:
        parts = [p.strip() for p in au.split(',') if p.strip()]
        if len(parts) >= 2:
            au = ' '.join(parts[1:] + parts[:1])
    au = _AUTHOR_PUNCT_PAT.sub(' ', au)
    tokens = []
    for tok in au.split():
        tok = tok.strip("'-")
        if not tok:
            continue
        if tok in _AUTHOR_HONORIFICS or tok in _AUTHOR_SUFFIXES:
            continue
        tokens.append(tok)
    return tuple(tokens)


def jaro_winkler(s1, s2, p=0.1):
    '''Pure-Python Jaro-Winkler similarity in [0.0, 1.0].'''
    if s1 == s2:
        return 1.0
    len1, len2 = len(s1), len(s2)
    if len1 == 0 or len2 == 0:
        return 0.0

    match_distance = max(len1, len2) // 2 - 1
    if match_distance < 0:
        match_distance = 0

    s1_matches = [False] * len1
    s2_matches = [False] * len2
    matches = 0
    transpositions = 0

    for i in range(len1):
        start = max(0, i - match_distance)
        end = min(i + match_distance + 1, len2)
        for j in range(start, end):
            if s2_matches[j] or s1[i] != s2[j]:
                continue
            s1_matches[i] = True
            s2_matches[j] = True
            matches += 1
            break

    if matches == 0:
        return 0.0

    k = 0
    for i in range(len1):
        if not s1_matches[i]:
            continue
        while not s2_matches[k]:
            k += 1
        if s1[i] != s2[k]:
            transpositions += 1
        k += 1

    jaro = (
        (matches / len1)
        + (matches / len2)
        + ((matches - transpositions / 2.0) / matches)
    ) / 3.0

    prefix = 0
    for c1, c2 in zip(s1, s2):
        if c1 == c2 and prefix < 4:
            prefix += 1
        else:
            break

    return jaro + prefix * p * (1.0 - jaro)


def token_set_similarity(s1, s2):
    '''
    Token-set similarity in [0.0, 1.0]. Robust to word reordering and
    extra subtitle/edition words when one title is a clean subset of the other.
    '''
    if s1 == s2:
        return 1.0 if s1 else 0.0
    if not s1 or not s2:
        return 0.0
    t1 = set(s1.split())
    t2 = set(s2.split())
    if not t1 or not t2:
        return 0.0
    inter = t1 & t2
    if not inter:
        return jaro_winkler(s1, s2) * 0.7
    # Jaccard blended with overlap coefficient (penalised slightly when lengths differ a lot)
    jaccard = len(inter) / len(t1 | t2)
    overlap = len(inter) / min(len(t1), len(t2))
    len_ratio = min(len(s1), len(s2)) / max(len(s1), len(s2))
    return max(jaccard, overlap * (0.75 + 0.25 * len_ratio))


def title_similarity(title1, title2):
    n1 = normalize_title_smart(title1)
    n2 = normalize_title_smart(title2)
    if not n1 or not n2:
        return 0.0
    if n1 == n2:
        return 1.0
    return 0.6 * token_set_similarity(n1, n2) + 0.4 * jaro_winkler(n1, n2)


def _token_initial_match(a, b):
    if a == b:
        return 1.0
    if len(a) == 1:
        return 0.90 if b.startswith(a) else 0.0
    if len(b) == 1:
        return 0.90 if a.startswith(b) else 0.0
    return jaro_winkler(a, b)


def author_pair_similarity(author1, author2):
    '''
    Initials-aware author similarity in [0.0, 1.0].
    "K. J. Anderson" vs "Kevin J. Anderson" scores high (~0.92+),
    whereas "S. Anderson" vs "Kevin J. Anderson" scores low.
    '''
    t1 = normalize_author_tokens(author1)
    t2 = normalize_author_tokens(author2)
    if not t1 or not t2:
        return 0.0
    if t1 == t2:
        return 1.0

    # Compare surname (last token) primarily, then given/middle tokens
    surname_sim = jaro_winkler(t1[-1], t2[-1])
    if surname_sim < 0.75:
        # Handle un-comma'd reversed order like "Anderson Kevin" vs "Kevin Anderson"
        if set(t1) == set(t2):
            return 0.98
        return surname_sim * 0.6

    given1, given2 = t1[:-1], t2[:-1]
    if not given1 and not given2:
        return surname_sim
    if not given1 or not given2:
        return surname_sim * 0.7

    first_sim = _token_initial_match(given1[0], given2[0])
    if first_sim < 0.6:
        # Incompatible first name/initial (e.g. S. Anderson vs Kevin Anderson)
        return 0.35 * surname_sim + 0.65 * first_sim

    return 0.55 * surname_sim + 0.45 * first_sim


def authors_similarity(authors1, authors2):
    if not authors1 and not authors2:
        return None
    if not authors1 or not authors2:
        return 0.0
    best = 0.0
    for a1 in authors1:
        for a2 in authors2:
            sim = author_pair_similarity(a1, a2)
            if sim > best:
                best = sim
                if best >= 0.99:
                    return best
    return best


def _normalized_identifiers(idents):
    if not idents:
        return {}
    out = {}
    for k, v in idents.items():
        if not v:
            continue
        kl = str(k).lower()
        out[kl] = normalize_isbn(v) if kl == 'isbn' else str(v).strip().lower()
    return out


def score_book_pair(book_a, book_b, include_languages=False):
    '''
    Score how likely two book metadata dicts are duplicates.
    Each dict may contain: title, authors, identifiers, series, series_index, languages.
    Returns (score in [0.0, 1.0], list_of_reason_strings).
    '''
    reasons = []

    if include_languages:
        la = set(book_a.get('languages') or ())
        lb = set(book_b.get('languages') or ())
        if la and lb and not (la & lb):
            return 0.0, ['different language']

    t_sim = title_similarity(book_a.get('title', ''), book_b.get('title', ''))
    a_sim = authors_similarity(book_a.get('authors') or (), book_b.get('authors') or ())

    if a_sim is None:
        base = t_sim
    else:
        base = 0.60 * t_sim + 0.40 * a_sim

    if t_sim >= 0.90:
        reasons.append('title %.0f%%' % (t_sim * 100))
    elif t_sim >= 0.70:
        reasons.append('similar title %.0f%%' % (t_sim * 100))

    if a_sim is not None and a_sim >= 0.85:
        reasons.append('author %.0f%%' % (a_sim * 100))

    # Identifier signals
    id_a = _normalized_identifiers(book_a.get('identifiers'))
    id_b = _normalized_identifiers(book_b.get('identifiers'))
    shared_id_types = [k for k in (set(id_a) & set(id_b)) if id_a[k] == id_b[k]]
    if shared_id_types:
        base = max(base, 0.92) + 0.08
        reasons.append('same %s' % '/'.join(sorted(shared_id_types)[:2]))
    elif 'isbn' in id_a and 'isbn' in id_b and id_a['isbn'] != id_b['isbn']:
        base -= 0.12
        reasons.append('different ISBN')

    # Series + series_index guard
    ser_a = (book_a.get('series') or '').strip().lower()
    ser_b = (book_b.get('series') or '').strip().lower()
    if ser_a and ser_b and ser_a == ser_b:
        idx_a = book_a.get('series_index')
        idx_b = book_b.get('series_index')
        if idx_a is not None and idx_b is not None and idx_a != idx_b:
            base -= 0.45
            reasons.append('different series index')

    # Explicit volume token guard
    vol_a = extract_volume_tokens(book_a.get('title', ''))
    vol_b = extract_volume_tokens(book_b.get('title', ''))
    if vol_a and vol_b and vol_a != vol_b:
        base -= 0.45
        reasons.append('different volume')

    score = max(0.0, min(1.0, base))
    return score, reasons


class UnionFind(object):
    def __init__(self):
        self.parent = {}

    def find(self, x):
        p = self.parent.setdefault(x, x)
        if p != x:
            self.parent[x] = self.find(p)
        return self.parent[x]

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra
