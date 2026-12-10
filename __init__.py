from __future__ import unicode_literals, division, absolute_import, print_function

__license__   = 'GPL v3'
__copyright__ = '2011, Grant Drake'

# The class that all Interface Action plugin wrappers must inherit from
from calibre.customize import InterfaceActionBase

class ActionFindDuplicates(InterfaceActionBase):
    '''
    This class is a simple wrapper that provides information about the actual
    plugin class. The actual interface plugin class is called InterfacePlugin
    and is defined in the ui.py file, as specified in the actual_plugin field
    below.

    The reason for having two classes is that it allows the command line
    calibre utilities to run without needing to load the GUI libraries.
    '''
    name                    = 'Find Duplicates Plus'
    description             = 'Find possible duplicate books based on their metadata'
    supported_platforms     = ['windows', 'osx', 'linux']
    author                  = 'Grant Drake, minermartijn'
    version                 = (2, 0, 0)
    minimum_calibre_version = (2, 0, 0)

    #: This field defines the GUI plugin class that contains all the code
    #: that actually does something. Its format is module_path:class_name
    #: The specified class must be defined in the specified module.
    actual_plugin           = 'calibre_plugins.find_duplicates.action:FindDuplicatesAction'

    def is_customizable(self):
        '''
        This method must return True to enable customization via
        Preferences->Plugins
        '''
        return True

    def config_widget(self):
        '''
        Implement this method and :meth:`save_settings` in your plugin to
        use a custom configuration dialog.

        This method, if implemented, must return a QWidget. The widget can have
        an optional method validate() that takes no arguments and is called
        immediately after the user clicks OK. Changes are applied if and only
        if the method returns True.

        If for some reason you cannot perform the configuration at this time,
        return a tuple of two strings (message, details), these will be
        displayed as a warning dialog to the user and the process will be
        aborted.

        The base class implementation of this method raises NotImplementedError
        so by default no user configuration is possible.
        '''
        if self.actual_plugin_:
            from calibre_plugins.find_duplicates.config import ConfigWidget
            return ConfigWidget(self.actual_plugin_)

    def save_settings(self, config_widget):
        '''
        Save the settings specified by the user with config_widget.

        :param config_widget: The widget returned by :meth:`config_widget`.
        '''
        config_widget.save_settings()
        if self.actual_plugin_:
            self.actual_plugin_.rebuild_menus()

    def cli_main(self, args):
        '''
        Headless CLI entry point:
            calibre-debug -r "Find Duplicates Plus" -- --library ~/Calibre --mode smart --export dupes.json
        '''
        import argparse
        import csv
        import json
        from calibre.library import db as DB
        from calibre.utils.config import prefs
        import calibre_plugins.find_duplicates.config as cfg
        from calibre_plugins.find_duplicates.book_algorithms import create_algorithm
        from calibre_plugins.find_duplicates.duplicates import ExemptionMap

        parser = argparse.ArgumentParser(prog='Find Duplicates Plus')
        parser.add_argument('--library', default=prefs['library_path'], help='Path to calibre library')
        parser.add_argument('--mode', choices=['smart', 'titleauthor', 'identifier', 'binary', 'cover'], default='smart')
        parser.add_argument('--title-match', choices=['identical', 'similar', 'soundex', 'fuzzy', 'ignore'], default='similar')
        parser.add_argument('--author-match', choices=['identical', 'similar', 'soundex', 'fuzzy', 'ignore'], default='similar')
        parser.add_argument('--identifier-type', default='isbn')
        parser.add_argument('--threshold', type=int, default=85, help='Smart similarity threshold (60-100)')
        parser.add_argument('--cover-distance', type=int, default=5, help='Cover dHash max Hamming distance (0-16)')
        parser.add_argument('--include-languages', action='store_true')
        parser.add_argument('--export', default='', help='Export results to .json or .csv')
        opts = parser.parse_args(args)

        db = DB(opts.library, read_only=True)
        try:
            book_ex, author_ex = cfg.get_exemption_lists(db)
            alg, alg_desc = create_algorithm(
                None, db, opts.mode, opts.identifier_type,
                opts.title_match, opts.author_match,
                ExemptionMap(book_ex), ExemptionMap(author_ex),
                smart_threshold=max(0.6, min(1.0, opts.threshold / 100.0)),
                cover_max_distance=max(0, min(16, opts.cover_distance)),
            )
            all_ids = list(db.all_ids())
            bfg_map, _gfb_map = alg.run_duplicate_check(
                include_languages=opts.include_languages,
                book_ids=all_ids,
            )
            conf_map = getattr(alg, 'group_confidence_map', {})
            reasons_map = getattr(alg, 'group_reasons_map', {})
            print('Find Duplicates Plus (%s): %d duplicate group(s) across %d books' % (
                alg_desc, len(bfg_map), len(all_ids)))

            if opts.export:
                if opts.export.lower().endswith('.csv'):
                    with open(opts.export, 'w', newline='', encoding='utf-8') as f:
                        writer = csv.writer(f)
                        writer.writerow(['group_id', 'confidence', 'reasons', 'book_id', 'title', 'authors'])
                        for gid, bids in sorted(bfg_map.items()):
                            conf = ('%.0f%%' % (conf_map[gid] * 100)) if gid in conf_map else ''
                            reasons = '; '.join(reasons_map.get(gid, ()))
                            for bid in bids:
                                title = db.title(bid, index_is_id=True) or ''
                                authors = db.authors(bid, index_is_id=True) or ''
                                writer.writerow([gid, conf, reasons, bid, title, authors])
                else:
                    payload = {
                        'algorithm': alg_desc,
                        'library_path': opts.library,
                        'groups': [
                            {
                                'group_id': gid,
                                'confidence': conf_map.get(gid),
                                'reasons': reasons_map.get(gid, []),
                                'books': [
                                    {
                                        'id': bid,
                                        'title': db.title(bid, index_is_id=True) or '',
                                        'authors': db.authors(bid, index_is_id=True) or '',
                                    }
                                    for bid in bids
                                ],
                            }
                            for gid, bids in sorted(bfg_map.items())
                        ],
                    }
                    with open(opts.export, 'w', encoding='utf-8') as f:
                        json.dump(payload, f, indent=2)
                print('Exported results to:', opts.export)
        finally:
            db.close()


# For testing, run from command line with this:
# calibre-debug -e __init__.py
if __name__ == '__main__':
    from qt.core import QApplication
    from calibre.gui2.preferences import test_widget
    app = QApplication([])
    test_widget('Advanced', 'Plugins')
