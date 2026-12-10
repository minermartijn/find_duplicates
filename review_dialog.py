from __future__ import unicode_literals, division, absolute_import, print_function

__license__   = 'GPL v3'
__copyright__ = '2026, minermartijn'

try:
    from qt.core import (
        QDialogButtonBox, QVBoxLayout, QHBoxLayout, QSplitter, QListWidget,
        QListWidgetItem, QTableWidget, QTableWidgetItem, QLabel, QPushButton,
        QRadioButton, QButtonGroup, QAbstractItemView, QHeaderView, QSize,
        QColor, QBrush, QPixmap, QIcon, Qt, QSpinBox, QCheckBox, QShortcut,
        QKeySequence, QWidget,
    )
except ImportError:
    from PyQt5.Qt import (
        QDialogButtonBox, QVBoxLayout, QHBoxLayout, QSplitter, QListWidget,
        QListWidgetItem, QTableWidget, QTableWidgetItem, QLabel, QPushButton,
        QRadioButton, QButtonGroup, QAbstractItemView, QHeaderView, QSize,
        QColor, QBrush, QPixmap, QIcon, Qt, QSpinBox, QCheckBox, QShortcut,
        QKeySequence, QWidget,
    )

from calibre.ebooks.metadata import authors_to_string, fmt_sidx
from calibre.gui2 import error_dialog, info_dialog
from calibre.gui2.dialogs.confirm_delete import confirm
from calibre.utils.date import format_date, is_date_undefined

from calibre_plugins.find_duplicates.common_dialogs import SizePersistedDialog
from calibre_plugins.find_duplicates.common_widgets import (
    ImageTitleLayout, ReadOnlyTableWidgetItem, CheckableTableWidgetItem,
)

try:
    load_translations()
except NameError:
    pass

DEFAULT_PREFERRED_FORMATS = ['EPUB', 'AZW3', 'MOBI', 'KEPUB', 'PDF', 'CBZ', 'CBR', 'TXT']


def _format_size(num_bytes):
    if not num_bytes:
        return '0 B'
    val = float(num_bytes)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if val < 1024.0 or unit == 'GB':
            return ('%.1f %s' % (val, unit)) if unit != 'B' else ('%d B' % int(val))
        val /= 1024.0
    return '%d B' % int(num_bytes)


def score_book_for_keep(book_info, preferred_formats=None):
    '''
    Score a book dict for "smart keep" selection.
    Returns (numeric_score, list_of_reasons).
    '''
    prefs = preferred_formats or DEFAULT_PREFERRED_FORMATS
    score = 0.0
    reasons = []

    formats = [str(f).upper() for f in (book_info.get('formats') or ())]
    best_fmt = None
    best_fmt_pts = 0
    for idx, pfmt in enumerate(prefs):
        if pfmt in formats:
            best_fmt = pfmt
            best_fmt_pts = max(5, 40 - idx * 4)
            break
    if best_fmt:
        score += best_fmt_pts
        reasons.append(best_fmt)
    elif formats:
        score += 4
        reasons.append(formats[0])

    if book_info.get('has_cover'):
        score += 25
        reasons.append(_('has cover'))

    idents = book_info.get('identifiers') or {}
    if 'isbn' in idents and idents['isbn']:
        score += 20
        reasons.append(_('has ISBN'))
    extra_ids = min(3, len([k for k, v in idents.items() if k != 'isbn' and v]))
    if extra_ids:
        score += extra_ids * 5

    meta_fields = 0
    for field in ('series', 'publisher', 'comments', 'tags', 'languages'):
        if book_info.get(field):
            meta_fields += 1
    pubdate = book_info.get('pubdate')
    if pubdate is not None and not is_date_undefined(pubdate):
        meta_fields += 1
    if meta_fields:
        score += meta_fields * 4
        reasons.append(_('{0} metadata fields').format(meta_fields))

    score += min(15, len(formats) * 3)
    total_size = book_info.get('total_size') or 0
    # Tiny tie-breaker for larger file size (up to +1.0)
    score += min(1.0, total_size / (50.0 * 1024 * 1024))

    return score, reasons


def pick_best_book(books_info, preferred_formats=None):
    '''
    Given a list of book_info dicts, return (best_book_id, explanation_str).
    '''
    if not books_info:
        return None, ''
    best_id = None
    best_score = -1.0
    best_reasons = []
    for info in books_info:
        sc, reasons = score_book_for_keep(info, preferred_formats)
        if sc > best_score or (sc == best_score and (best_id is None or info['id'] < best_id)):
            best_score = sc
            best_id = info['id']
            best_reasons = reasons
    return best_id, ', '.join(best_reasons)


def load_book_info(db, book_id):
    '''Load a lightweight metadata dict for display and keep-scoring.'''
    if hasattr(db, 'new_api'):
        api = db.new_api
        mi = api.get_proxy_metadata(book_id)
        formats = list(mi.formats or ())
        total_size = 0
        for fmt in formats:
            try:
                fmeta = api.format_metadata(book_id, fmt)
                if fmeta and 'size' in fmeta:
                    total_size += int(fmeta['size'])
            except Exception:
                pass
        return {
            'id': book_id,
            'title': mi.title or '',
            'authors': list(mi.authors or ()),
            'series': mi.series or '',
            'series_index': mi.series_index,
            'publisher': mi.publisher or '',
            'pubdate': mi.pubdate,
            'languages': list(mi.languages or ()),
            'identifiers': dict(mi.identifiers or {}),
            'formats': formats,
            'total_size': total_size,
            'has_cover': bool(mi.has_cover),
            'comments': mi.comments or '',
            'tags': list(mi.tags or ()),
            'timestamp': mi.timestamp,
        }
    mi = db.get_metadata(book_id, index_is_id=True, get_user_categories=False)
    formats = list(mi.formats or ())
    return {
        'id': book_id,
        'title': mi.title or '',
        'authors': list(mi.authors or ()),
        'series': mi.series or '',
        'series_index': mi.series_index,
        'publisher': mi.publisher or '',
        'pubdate': mi.pubdate,
        'languages': list(mi.languages or ()),
        'identifiers': dict(mi.identifiers or {}),
        'formats': formats,
        'total_size': 0,
        'has_cover': bool(db.cover(book_id, index_is_id=True)),
        'comments': mi.comments or '',
        'tags': list(mi.tags or ()),
        'timestamp': mi.timestamp,
    }


class AutoResolvePreviewDialog(SizePersistedDialog):
    '''
    Dry-run preview table before auto-resolving multiple duplicate groups.
    '''
    def __init__(self, parent, plan_items, has_confidence=False):
        SizePersistedDialog.__init__(self, parent, 'find_duplicates_plugin:auto_resolve_dialog')
        self.setWindowTitle(_('Auto-Resolve Preview (Dry Run)'))
        self.plan_items = plan_items
        self.has_confidence = has_confidence

        layout = QVBoxLayout(self)
        self.setLayout(layout)
        layout.addLayout(ImageTitleLayout(self, 'images/find_duplicates.png', _('Auto-Resolve Duplicate Groups')))

        top_bar = QHBoxLayout()
        self.merge_radio = QRadioButton(_('Merge others into Keep (preserves all formats & metadata)'), self)
        self.delete_radio = QRadioButton(_('Keep best only, delete others'), self)
        self.merge_radio.setChecked(True)
        top_bar.addWidget(self.merge_radio)
        top_bar.addWidget(self.delete_radio)
        top_bar.addStretch(1)
        if has_confidence:
            top_bar.addWidget(QLabel(_('Min confidence:'), self))
            self.min_conf_spin = QSpinBox(self)
            self.min_conf_spin.setRange(60, 100)
            self.min_conf_spin.setValue(90)
            self.min_conf_spin.setSuffix('%')
            self.min_conf_spin.valueChanged.connect(self._filter_by_confidence)
            top_bar.addWidget(self.min_conf_spin)
        else:
            self.min_conf_spin = None
        layout.addLayout(top_bar)

        self.table = QTableWidget(self)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        headers = [_('Apply'), _('Group'), _('Confidence'), _('Keep'), _('Remove / Merge'), _('Why Keep')]
        self.table.setColumnCount(len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self._populate_table()
        layout.addWidget(self.table, 1)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(_('Apply Selected'))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        layout.addWidget(bb)
        self.resize_dialog()

    def _populate_table(self):
        self.table.setRowCount(len(self.plan_items))
        for row, item in enumerate(self.plan_items):
            conf_pct = int(round(item['confidence'] * 100)) if item['confidence'] is not None else None
            checked = True if conf_pct is None or conf_pct >= 90 else False
            self.table.setItem(row, 0, CheckableTableWidgetItem(checked))
            self.table.setItem(row, 1, ReadOnlyTableWidgetItem('#%d' % item['group_id']))
            conf_text = ('%d%%' % conf_pct) if conf_pct is not None else '-'
            self.table.setItem(row, 2, ReadOnlyTableWidgetItem(conf_text))
            self.table.setItem(row, 3, ReadOnlyTableWidgetItem(item['keep_label']))
            self.table.setItem(row, 4, ReadOnlyTableWidgetItem(item['drop_label']))
            self.table.setItem(row, 5, ReadOnlyTableWidgetItem(item['reason']))
        self.table.resizeColumnsToContents()

    def _filter_by_confidence(self, min_pct):
        for row, item in enumerate(self.plan_items):
            conf_pct = int(round(item['confidence'] * 100)) if item['confidence'] is not None else 100
            self.table.item(row, 0).setCheckState(Qt.Checked if conf_pct >= min_pct else Qt.Unchecked)

    def selected_operations(self):
        mode = 'merge' if self.merge_radio.isChecked() else 'delete'
        ops = []
        for row, item in enumerate(self.plan_items):
            if self.table.item(row, 0).get_boolean_value():
                ops.append((item['group_id'], item['keep_id'], item['drop_ids'], mode))
        return ops


class ReviewDuplicatesDialog(SizePersistedDialog):
    '''
    Side-by-side duplicate review and resolution dialog.
    '''
    FIELD_ROWS = [
        ('keep', _('Keep')),
        ('cover', _('Cover')),
        ('title', _('Title')),
        ('authors', _('Authors')),
        ('series', _('Series')),
        ('publisher', _('Publisher')),
        ('pubdate', _('Published')),
        ('languages', _('Languages')),
        ('identifiers', _('Identifiers')),
        ('formats', _('Formats')),
        ('size', _('Total Size')),
        ('timestamp', _('Date Added')),
        ('tags', _('Tags')),
    ]

    def __init__(self, gui, duplicate_finder):
        SizePersistedDialog.__init__(self, gui, 'find_duplicates_plugin:review_dialog')
        self.gui = gui
        self.db = gui.current_db
        self.finder = duplicate_finder
        self.current_group_id = None
        self.current_books = []
        self.keep_button_group = None
        self.selected_keep_id = None
        self.resolved_count = 0

        self.setWindowTitle(_('Review & Resolve Duplicates'))
        self.setWindowIcon(QIcon(I('search.png')))
        self._build_ui()
        self._populate_group_list()
        self.resize_dialog()

    def _build_ui(self):
        root = QVBoxLayout(self)
        self.setLayout(root)
        root.addLayout(ImageTitleLayout(self, 'images/find_duplicates.png', _('Review Duplicate Groups')))

        splitter = QSplitter(Qt.Horizontal, self)
        root.addWidget(splitter, 1)

        # Left: group list
        left = QWidget(self)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        self.group_count_label = QLabel('', self)
        left_layout.addWidget(self.group_count_label)
        self.group_list = QListWidget(self)
        self.group_list.setAlternatingRowColors(True)
        self.group_list.currentItemChanged.connect(self._on_group_selected)
        left_layout.addWidget(self.group_list, 1)
        splitter.addWidget(left)

        # Right: side-by-side comparison table
        right = QWidget(self)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        self.group_info_label = QLabel('', self)
        self.group_info_label.setWordWrap(True)
        right_layout.addWidget(self.group_info_label)

        self.compare_table = QTableWidget(self)
        self.compare_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.compare_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.compare_table.setAlternatingRowColors(False)
        right_layout.addWidget(self.compare_table, 1)
        splitter.addWidget(right)
        splitter.setSizes([240, 720])

        # Action bar
        actions = QHBoxLayout()
        self.prev_btn = QPushButton(_('&Previous'), self)
        self.prev_btn.clicked.connect(lambda: self._step_group(-1))
        self.next_btn = QPushButton(_('&Next'), self)
        self.next_btn.clicked.connect(lambda: self._step_group(1))
        self.merge_btn = QPushButton(_('&Merge into Keep (M)'), self)
        self.merge_btn.setToolTip(_('Merge formats and metadata from the other books into the selected Keep book'))
        self.merge_btn.clicked.connect(self._merge_current_group)
        self.delete_btn = QPushButton(_('&Keep Selected, Delete Others (K)'), self)
        self.delete_btn.setToolTip(_('Keep only the selected book and delete the other books in this group'))
        self.delete_btn.clicked.connect(self._delete_others_current_group)
        self.exempt_btn = QPushButton(_('Not Duplicates / E&xempt (X)'), self)
        self.exempt_btn.setToolTip(_('Mark this group as exempt from future duplicate searches'))
        self.exempt_btn.clicked.connect(self._exempt_current_group)
        self.auto_btn = QPushButton(_('Auto-Resolve...'), self)
        self.auto_btn.setToolTip(_('Preview and resolve multiple groups automatically using Smart Keep rules'))
        self.auto_btn.clicked.connect(self._auto_resolve)
        self.close_btn = QPushButton(_('&Close'), self)
        self.close_btn.clicked.connect(self.accept)

        for btn in (self.prev_btn, self.next_btn, self.merge_btn, self.delete_btn,
                    self.exempt_btn, self.auto_btn):
            actions.addWidget(btn)
        actions.addStretch(1)
        actions.addWidget(self.close_btn)
        root.addLayout(actions)

        QShortcut(QKeySequence('M'), self, self._merge_current_group)
        QShortcut(QKeySequence('K'), self, self._delete_others_current_group)
        QShortcut(QKeySequence('X'), self, self._exempt_current_group)
        QShortcut(QKeySequence(Qt.Key_Right), self, lambda: self._step_group(1))
        QShortcut(QKeySequence(Qt.Key_Left), self, lambda: self._step_group(-1))

    def _populate_group_list(self, select_index=0):
        self.finder._cleanup_deleted_books()
        self.group_list.blockSignals(True)
        self.group_list.clear()
        groups_map = self.finder._books_for_group_map or {}
        conf_map = getattr(self.finder, '_group_confidence_map', {}) or {}
        reasons_map = getattr(self.finder, '_group_reasons_map', {}) or {}

        sorted_ids = sorted(groups_map.keys())
        for gid in sorted_ids:
            count = len(groups_map[gid])
            conf = conf_map.get(gid)
            if conf is not None:
                label = _('Group #{0} ({1} books) - {2}%').format(gid, count, int(round(conf * 100)))
            else:
                label = _('Group #{0} ({1} books)').format(gid, count)
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, gid)
            reasons = reasons_map.get(gid)
            if reasons:
                item.setToolTip(', '.join(reasons))
            self.group_list.addItem(item)

        self.group_list.blockSignals(False)
        self.group_count_label.setText(_('{0} duplicate groups remaining').format(len(sorted_ids)))
        has_any = len(sorted_ids) > 0
        for btn in (self.prev_btn, self.next_btn, self.merge_btn, self.delete_btn, self.exempt_btn, self.auto_btn):
            btn.setEnabled(has_any)

        if has_any:
            idx = max(0, min(select_index, len(sorted_ids) - 1))
            self.group_list.setCurrentRow(idx)
            self._load_group(sorted_ids[idx])
        else:
            self.current_group_id = None
            self.compare_table.clear()
            self.compare_table.setRowCount(0)
            self.compare_table.setColumnCount(0)
            self.group_info_label.setText(_('All duplicate groups have been resolved.'))

    def _on_group_selected(self, current, _previous):
        if current is None:
            return
        gid = int(current.data(Qt.UserRole))
        self._load_group(gid)

    def _load_group(self, group_id):
        self.current_group_id = group_id
        groups_map = self.finder._books_for_group_map or {}
        book_ids = list(groups_map.get(group_id, ()))
        self.current_books = [load_book_info(self.db, bid) for bid in book_ids if self.db.data.has_id(bid)]
        if len(self.current_books) < 2:
            self._populate_group_list()
            return

        best_id, best_reason = pick_best_book(self.current_books)
        self.selected_keep_id = best_id

        conf_map = getattr(self.finder, '_group_confidence_map', {}) or {}
        reasons_map = getattr(self.finder, '_group_reasons_map', {}) or {}
        info_parts = ['<b>%s</b>' % _('Group #{0}').format(group_id)]
        if group_id in conf_map:
            info_parts.append(_('Confidence: {0}%').format(int(round(conf_map[group_id] * 100))))
        if reasons_map.get(group_id):
            info_parts.append(_('Match: {0}').format(', '.join(reasons_map[group_id])))
        if best_reason:
            info_parts.append(_('Suggested Keep: {0}').format(best_reason))
        self.group_info_label.setText(' &nbsp;|&nbsp; '.join(info_parts))

        self.compare_table.clear()
        self.compare_table.setRowCount(len(self.FIELD_ROWS))
        self.compare_table.setColumnCount(len(self.current_books))
        self.compare_table.setVerticalHeaderLabels([label for _, label in self.FIELD_ROWS])
        self.compare_table.setHorizontalHeaderLabels(
            [_('Book #{0}').format(b['id']) for b in self.current_books]
        )

        self.keep_button_group = QButtonGroup(self)
        self.keep_button_group.buttonClicked.connect(self._on_keep_radio_clicked)

        diff_brush = QBrush(QColor(255, 243, 205))
        diff_fg = QBrush(QColor(30, 30, 30))
        same_fg = QBrush(QColor(130, 130, 130))

        for col, b in enumerate(self.current_books):
            rdo = QRadioButton(_('Keep (Best)') if b['id'] == best_id else _('Keep'), self)
            rdo.book_id = b['id']
            rdo.setChecked(b['id'] == best_id)
            self.keep_button_group.addButton(rdo)
            self.compare_table.setCellWidget(0, col, rdo)

            # Cover thumbnail
            cover_lbl = QLabel(self)
            cover_lbl.setAlignment(Qt.AlignCenter)
            if b['has_cover']:
                try:
                    cdata = self.db.cover(b['id'], index_is_id=True)
                    if cdata:
                        pm = QPixmap()
                        pm.loadFromData(cdata)
                        cover_lbl.setPixmap(pm.scaled(72, 100, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                    else:
                        cover_lbl.setText(_('No cover'))
                except Exception:
                    cover_lbl.setText(_('No cover'))
            else:
                cover_lbl.setText(_('No cover'))
            self.compare_table.setCellWidget(1, col, cover_lbl)
        self.compare_table.setRowHeight(1, 108)

        # Populate text rows & highlight differences
        for row_idx, (field_key, _label) in enumerate(self.FIELD_ROWS[2:], start=2):
            vals = [self._format_field(b, field_key) for b in self.current_books]
            differs = len(set(vals)) > 1
            for col, val in enumerate(vals):
                item = ReadOnlyTableWidgetItem(val)
                if differs:
                    item.setBackground(diff_brush)
                    item.setForeground(diff_fg)
                else:
                    item.setForeground(same_fg)
                self.compare_table.setItem(row_idx, col, item)

        header = self.compare_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Stretch)

    def _format_field(self, b, key):
        if key == 'title':
            return b['title']
        if key == 'authors':
            return authors_to_string(b['authors'])
        if key == 'series':
            if b['series']:
                return '%s [%s]' % (b['series'], fmt_sidx(b['series_index']))
            return ''
        if key == 'publisher':
            return b['publisher']
        if key == 'pubdate':
            dt = b['pubdate']
            return '' if dt is None or is_date_undefined(dt) else format_date(dt, format='yyyy-MM-dd')
        if key == 'languages':
            return ', '.join(b['languages'])
        if key == 'identifiers':
            return ', '.join('%s:%s' % (k, v) for k, v in sorted(b['identifiers'].items()))
        if key == 'formats':
            return ', '.join(b['formats'])
        if key == 'size':
            return _format_size(b['total_size'])
        if key == 'timestamp':
            dt = b['timestamp']
            return '' if dt is None or is_date_undefined(dt) else format_date(dt, format=None)
        if key == 'tags':
            return ', '.join(b['tags'])
        return ''

    def _on_keep_radio_clicked(self, button):
        self.selected_keep_id = button.book_id

    def _step_group(self, delta):
        count = self.group_list.count()
        if count == 0:
            return
        row = self.group_list.currentRow()
        new_row = (row + delta) % count
        self.group_list.setCurrentRow(new_row)

    def _execute_merge(self, keep_id, drop_ids):
        edit_meta = self.gui.iactions['Edit Metadata']
        src_formats = edit_meta.formats_for_ids(drop_ids)
        edit_meta.add_formats(keep_id, src_formats, replace=False)
        edit_meta.merge_metadata(keep_id, drop_ids)
        edit_meta.delete_books_after_merge(drop_ids)
        self.gui.library_view.model().refresh_ids((keep_id,))

    def _execute_delete(self, drop_ids):
        self.gui.library_view.model().delete_books_by_id(drop_ids)

    def _merge_current_group(self):
        if self.current_group_id is None or self.selected_keep_id is None:
            return
        drop_ids = [b['id'] for b in self.current_books if b['id'] != self.selected_keep_id]
        if not drop_ids:
            return
        keep_title = next((b['title'] for b in self.current_books if b['id'] == self.selected_keep_id), '')
        if not confirm(
            '<p>' + _('Merge {0} duplicate(s) into <b>{1}</b>? The other book records will be deleted after merging their formats and metadata.').format(len(drop_ids), keep_title) + '</p>',
            'find_duplicates_review_merge',
            self,
        ):
            return
        row = self.group_list.currentRow()
        self._execute_merge(self.selected_keep_id, drop_ids)
        self.resolved_count += 1
        self._populate_group_list(select_index=row)

    def _delete_others_current_group(self):
        if self.current_group_id is None or self.selected_keep_id is None:
            return
        drop_ids = [b['id'] for b in self.current_books if b['id'] != self.selected_keep_id]
        if not drop_ids:
            return
        keep_title = next((b['title'] for b in self.current_books if b['id'] == self.selected_keep_id), '')
        if not confirm(
            '<p>' + _('Keep <b>{0}</b> and delete the {1} other book(s) in this group?').format(keep_title, len(drop_ids)) + '</p>',
            'find_duplicates_review_delete',
            self,
        ):
            return
        row = self.group_list.currentRow()
        self._execute_delete(drop_ids)
        self.resolved_count += 1
        self._populate_group_list(select_index=row)

    def _exempt_current_group(self):
        if self.current_group_id is None:
            return
        row = self.group_list.currentRow()
        self.finder.mark_group_as_exempt_by_id(self.current_group_id)
        self._populate_group_list(select_index=row)

    def _auto_resolve(self):
        groups_map = self.finder._books_for_group_map or {}
        if not groups_map:
            return
        conf_map = getattr(self.finder, '_group_confidence_map', {}) or {}
        plan_items = []
        for gid in sorted(groups_map.keys()):
            bids = [bid for bid in groups_map[gid] if self.db.data.has_id(bid)]
            if len(bids) < 2:
                continue
            books = [load_book_info(self.db, bid) for bid in bids]
            keep_id, reason = pick_best_book(books)
            keep_book = next(b for b in books if b['id'] == keep_id)
            drop_books = [b for b in books if b['id'] != keep_id]
            plan_items.append({
                'group_id': gid,
                'confidence': conf_map.get(gid),
                'keep_id': keep_id,
                'drop_ids': [b['id'] for b in drop_books],
                'keep_label': '%s [%s]' % (keep_book['title'], ', '.join(keep_book['formats'])),
                'drop_label': '; '.join('%s [%s]' % (b['title'], ', '.join(b['formats'])) for b in drop_books),
                'reason': reason,
            })

        if not plan_items:
            return
        preview = AutoResolvePreviewDialog(self, plan_items, has_confidence=bool(conf_map))
        if preview.exec_() != preview.Accepted:
            return
        ops = preview.selected_operations()
        if not ops:
            return

        # Track already-deleted IDs in case a book belongs to multiple groups
        deleted_ids = set()
        applied = 0
        for gid, keep_id, drop_ids, mode in ops:
            if keep_id in deleted_ids or not self.db.data.has_id(keep_id):
                continue
            valid_drops = [d for d in drop_ids if d not in deleted_ids and self.db.data.has_id(d)]
            if not valid_drops:
                continue
            if mode == 'merge':
                self._execute_merge(keep_id, valid_drops)
            else:
                self._execute_delete(valid_drops)
            deleted_ids.update(valid_drops)
            applied += 1

        self.resolved_count += applied
        info_dialog(self, _('Auto-Resolve Complete'),
                    _('Resolved {0} duplicate group(s).').format(applied),
                    show=True, show_copy_button=False)
        self._populate_group_list()
