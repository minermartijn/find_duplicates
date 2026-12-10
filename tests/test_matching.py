import os
import sys
import types
import unittest
import unicodedata

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)


def _install_calibre_stubs_if_needed():
    '''Allow running pure-Python matching tests outside calibre (e.g. GitHub Actions).'''
    try:
        import calibre.utils.localization  # noqa: F401
    except ImportError:
        calibre_mod = types.ModuleType('calibre')
        calibre_mod.prints = print
        constants_mod = types.ModuleType('calibre.constants')
        constants_mod.DEBUG = False
        utils_mod = types.ModuleType('calibre.utils')
        config_mod = types.ModuleType('calibre.utils.config')
        config_mod.tweaks = {}
        loc_mod = types.ModuleType('calibre.utils.localization')

        class _UDC:
            def decode(self, text):
                nfkd = unicodedata.normalize('NFKD', text)
                return ''.join(c for c in nfkd if not unicodedata.combining(c))

        _udc = _UDC()
        loc_mod.get_udc = lambda: _udc

        sys.modules['calibre'] = calibre_mod
        sys.modules['calibre.constants'] = constants_mod
        sys.modules['calibre.utils'] = utils_mod
        sys.modules['calibre.utils.config'] = config_mod
        sys.modules['calibre.utils.localization'] = loc_mod

    if 'calibre_plugins.find_duplicates' not in sys.modules:
        pkg = types.ModuleType('calibre_plugins')
        sub = types.ModuleType('calibre_plugins.find_duplicates')
        sub.__path__ = [REPO_ROOT]
        sys.modules['calibre_plugins'] = pkg
        sys.modules['calibre_plugins.find_duplicates'] = sub


_install_calibre_stubs_if_needed()

from calibre_plugins.find_duplicates import matching as m  # noqa: E402
from calibre_plugins.find_duplicates.smart_matching import (  # noqa: E402
    normalize_author_tokens,
    score_book_pair,
    extract_volume_tokens,
    jaro_winkler,
    token_set_similarity,
    UnionFind,
)


class TestMatching(unittest.TestCase):
    def test_soundex_classic_and_numerals(self):
        self.assertEqual(m.soundex('Robert'), 'R163')
        self.assertEqual(m.soundex('Rupert'), 'R163')
        self.assertEqual(m.soundex('Ashcraft'), 'A226')
        self.assertEqual(m.soundex('Lee'), 'L000')
        self.assertEqual(m.soundex(''), '0000')
        self.assertNotEqual(m.soundex_title_match('1984'), m.soundex_title_match('2001'))
        self.assertNotEqual(m.soundex_title_match('Catch-22'), m.soundex_title_match('Catch-23'))
        self.assertEqual(m.soundex_title_match('Catch-22'), m.soundex_title_match('Catch 22'))

    def test_title_normalisation(self):
        self.assertEqual(m.similar_title_match('The Stand'), m.similar_title_match('Stand, The'))
        self.assertEqual(m.similar_title_match('War & Peace'), m.similar_title_match('War and Peace'))
        self.assertEqual(m.similar_title_match('China Miéville'), m.similar_title_match('China Mieville'))
        self.assertNotEqual(m.similar_title_match('Dune, Book 1'), m.similar_title_match('Dune, Book 2'))

    def test_soundex_lengths_honoured(self):
        m.set_author_soundex_length(7)
        m.set_publisher_soundex_length(9)
        m.set_series_soundex_length(5)
        m.set_tags_soundex_length(3)
        self.assertEqual(len(m.soundex_authors_match('Plato')[0]), 7)
        self.assertEqual(len(m.soundex_publisher_match('Tor')), 9)
        self.assertEqual(len(m.soundex_series_match('Discworld')), 5)
        self.assertEqual(len(m.soundex_tags_match('Fantasy')), 3)
        self.assertEqual(len(m.soundex_tags_match('Science Fiction')), 3)

    def test_normalize_isbn(self):
        self.assertEqual(m.normalize_isbn('0-306-40615-2'), '9780306406157')
        self.assertEqual(m.normalize_isbn('978-0-306-40615-7'), '9780306406157')
        self.assertEqual(m.normalize_isbn('not-an-isbn'), 'not-an-isbn')

    def test_clean_dup_groups(self):
        cmap = {
            'a': {1, 2},
            'b': {1, 2, 3},
            'c': {1, 2},
            'd': {4, 5},
        }
        result = {frozenset(s) for s in m.clean_dup_groups(cmap)}
        self.assertEqual(result, {frozenset({1, 2, 3}), frozenset({4, 5})})


class TestSmartMatching(unittest.TestCase):
    def test_author_particles_preserved(self):
        self.assertEqual(normalize_author_tokens('Eddie Van Halen'), ('eddie', 'van', 'halen'))
        self.assertEqual(normalize_author_tokens('Halen, Eddie Van'), ('eddie', 'van', 'halen'))

    def test_volume_and_series_guards(self):
        self.assertEqual(extract_volume_tokens('Dune Book 2'), ('2',))
        self.assertEqual(extract_volume_tokens('Dune Book II'), ('2',))
        s_hp, _ = score_book_pair(
            {'title': 'Harry Potter: The Chamber of Secrets', 'authors': ['J. K. Rowling'], 'series': 'Harry Potter', 'series_index': 2},
            {'title': 'Harry Potter: The Prisoner of Azkaban', 'authors': ['J. K. Rowling'], 'series': 'Harry Potter', 'series_index': 3},
        )
        self.assertLess(s_hp, 0.60)

        s_num, _ = score_book_pair(
            {'title': '1984', 'authors': ['George Orwell']},
            {'title': '2001', 'authors': ['Arthur C. Clarke']},
        )
        self.assertLess(s_num, 0.50)

    def test_smart_positive_and_negative_matches(self):
        s_stand, _ = score_book_pair(
            {'title': 'The Stand', 'authors': ['Stephen King']},
            {'title': 'Stand, The', 'authors': ['King, Stephen']},
        )
        self.assertGreaterEqual(s_stand, 0.90)

        s_dune, _ = score_book_pair(
            {'title': 'Dune (Deluxe Edition)', 'authors': ['Frank Herbert']},
            {'title': 'Dune', 'authors': ['F. Herbert']},
        )
        self.assertGreaterEqual(s_dune, 0.85)

        s_isbn, reasons = score_book_pair(
            {'title': 'The Martian', 'authors': ['Andy Weir'], 'identifiers': {'isbn': '0-306-40615-2'}},
            {'title': 'Martian', 'authors': ['A. Weir'], 'identifiers': {'isbn': '9780306406157'}},
        )
        self.assertGreaterEqual(s_isbn, 0.95)
        self.assertTrue(any('isbn' in r for r in reasons))

        s_diff, _ = score_book_pair(
            {'title': 'Foundation', 'authors': ['S. Asimov']},
            {'title': 'Foundation', 'authors': ['Isaac Asimov']},
        )
        self.assertLess(s_diff, 0.85)

    def test_union_find_and_metrics(self):
        self.assertAlmostEqual(jaro_winkler('martha', 'marhta'), 0.961, places=2)
        self.assertGreater(token_set_similarity('the martian way', 'martian way'), 0.8)
        uf = UnionFind()
        uf.union(1, 2)
        uf.union(2, 3)
        self.assertEqual(uf.find(1), uf.find(3))


if __name__ == '__main__':
    unittest.main()
