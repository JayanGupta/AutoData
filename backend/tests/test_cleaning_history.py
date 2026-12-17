"""Regression coverage for cleaning reviews and persisted operation lineage."""
import unittest
import json
import sqlite3
import tempfile
import time
from pathlib import Path
from contextlib import closing
from unittest.mock import patch

import pandas as pd
from pandas.testing import assert_frame_equal

from app.data_engine.cleaning import prepare_clean, review_clean
from app.data_engine import analyze
from app.data_store import storage
from app.sessions.store import DatasetSession, SessionStore


class TestCleaningReview(unittest.TestCase):
    def test_explicit_date_formats_require_exact_valid_calendar_dates(self):
        values = [" 2024-02-29 ", "2023-02-29", "2024-2-29", "02/29/2024",
                  "2024-02-29 12:00:00", None, ""]
        result, review = self.review(pd.DataFrame({"day": values}), "standardize_dates",
                                    column="day", date_format="%Y-%m-%d")
        self.assertEqual(result["day"].iloc[0], pd.Timestamp("2024-02-29"))
        self.assertTrue(result["day"].iloc[1:].isna().all())
        self.assertEqual(review["new_blanks"], 5)
        dates = pd.DataFrame({"day": pd.to_datetime(["2024-01-01", None])})
        unchanged, review = self.review(dates, "standardize_dates", column="day", date_format="%Y-%m-%d")
        assert_frame_equal(dates, unchanged)
        self.assertFalse(review["changed"])
        with self.assertRaisesRegex(ValueError, "text column"):
            prepare_clean(pd.DataFrame({"day": [20240101]}), "standardize_dates",
                          {"column": "day", "date_format": "%Y-%m-%d"})

    def review(self, frame, action, **params):
        original = frame.copy(deep=True)
        result, description = prepare_clean(frame, action, params)
        review = review_clean(frame, result, description, action, params)
        assert_frame_equal(frame, original)
        return result, review

    def test_column_removal_preserves_row_identity(self):
        frame = pd.DataFrame({'a': [10, 20], 'b': ['x', 'y']}, index=[2, 5])
        result, review = self.review(frame, 'drop_column', column='b')
        self.assertEqual(result.index.tolist(), [2, 5])
        self.assertEqual(review['rows_removed'], 0)
        self.assertEqual(review['columns_removed'], ['b'])
        for action in ['drop_empty_columns', 'drop_constant_columns']:
            _, review = self.review(frame.assign(empty=None), action)
            self.assertEqual(review['rows_removed'], 0)

    def test_rename_is_a_schema_change_not_a_cell_edit(self):
        frame = pd.DataFrame({'a': [10, 20]})
        result, review = self.review(frame, 'rename_column', column='a', value='amount')
        self.assertEqual(result.columns.tolist(), ['amount'])
        self.assertTrue(review['changed'])
        self.assertEqual(review['columns_added'], ['amount'])
        self.assertEqual(review['columns_removed'], ['a'])
        self.assertEqual(review['cells_changed'], 0)

    def test_conversion_reports_new_blanks_and_keeps_source(self):
        for action, values in [('convert_numeric', ['1', 'bad', None]),
                               ('standardize_dates', ['2026-01-01', 'bad', None])]:
            with self.subTest(action=action):
                _, review = self.review(pd.DataFrame({'a': values}), action, column='a')
                self.assertEqual(review['new_blanks'], 1)
                self.assertEqual(review['rows_removed'], 0)
                self.assertTrue(any(e['row'] == 2 for e in review['examples']))


class TestTransformationHistory(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.patches = [patch.object(storage, 'DATA_DIR', root),
                        patch.object(storage, 'DB_PATH', root / 'sessions.db')]
        for replacement in self.patches:
            replacement.start()
            self.addCleanup(replacement.stop)
        self.store = SessionStore()

    def test_fitted_values_revisions_and_undo_survive_restart(self):
        frame = pd.DataFrame({'amount': [1.0, None, 5.0], 'code': ['001', '002', '003']})
        session = self.store.create('example', analyze(frame))
        first_revision = session.engine.revision
        session.apply_clean('fill_missing_numeric', {'column': 'amount', 'value': 'median'})
        filled_revision = session.engine.revision
        session.apply_clean('rename_column', {'column': 'code', 'value': 'identifier'})
        self.store.persist(session)
        restarted = SessionStore().get(session.id)
        history = restarted.cleaning_history()
        first = history[0]['transformation']
        self.assertEqual(first['resolved_parameters']['fill_values'], {'amount': 3.0})
        self.assertEqual(first['summary']['cells_changed'], 1)
        self.assertEqual(first['input_revision'], first_revision)
        self.assertEqual(first['output_revision'], filled_revision)
        self.assertEqual(history[1]['transformation']['input_revision'], filled_revision)
        self.assertEqual(restarted.engine.revision, session.engine.revision)
        json.dumps(history, allow_nan=False)
        restarted.undo_clean()
        self.assertEqual(restarted.engine.revision, filled_revision)
        self.assertEqual(len(restarted.cleaning_history()), 1)
        self.assertIn('code', restarted.engine.df.columns)
        restarted.undo_clean()
        assert_frame_equal(restarted.engine.df, frame)
        self.assertEqual(restarted.cleaning_history(), [])

    def test_history_is_detached_and_contains_defaults(self):
        session = self.store.create('duplicates', analyze(pd.DataFrame({'id': ['a', 'a', 'b']})))
        params = {'columns': ['id']}
        session.apply_clean('drop_duplicates', params)
        params['columns'].append('not_a_column')
        history = session.cleaning_history()
        self.assertEqual(history[0]['transformation']['parameters'], {'columns': ['id'], 'keep': 'first'})
        history[0]['transformation']['parameters']['columns'].clear()
        self.assertEqual(session.cleaning_history()[0]['transformation']['parameters']['columns'], ['id'])

    def test_failed_operation_and_preview_do_not_enter_history(self):
        session = self.store.create('numbers', analyze(pd.DataFrame({'a': [1, 2]})))
        revision = session.engine.revision
        result, description = prepare_clean(session.engine.df, 'drop_duplicates', {})
        review_clean(session.engine.df, result, description, 'drop_duplicates', {})
        with self.assertRaises(ValueError):
            session.apply_clean('drop_column', {'column': 'missing'})
        self.assertEqual(session.engine.revision, revision)
        self.assertEqual(session.cleaning_history(), [])

    def test_legacy_history_migration_is_idempotent(self):
        # Recreate the history table exactly as older installations had it.
        with closing(sqlite3.connect(storage.DB_PATH)) as connection, connection:
            connection.execute('DROP TABLE session_history')
            connection.execute('CREATE TABLE session_history (id INTEGER PRIMARY KEY, session_id TEXT, '
                               'step INTEGER, description TEXT, csv BLOB, UNIQUE(session_id, step))')
            frame = pd.DataFrame({'a': ['001', None]})
            connection.execute('INSERT INTO sessions (id,name,created_at,last_access,csv) VALUES (?,?,?,?,?)',
                               ('legacy', 'old', time.time(), time.time(), storage._df_to_bytes(frame)))
            connection.execute('INSERT INTO session_history VALUES (?,?,?,?,?)',
                               (1, 'legacy', 0, 'Old step', storage._df_to_bytes(frame)))
        storage.initialize_db()
        storage.initialize_db()
        raw = storage.load_session('legacy')
        self.assertIsNone(raw['history'][0]['transformation'])
        session = DatasetSession.from_data(raw['id'], raw['name'], raw['created_at'], raw['last_access'],
                                           raw['df'], raw['history'], raw['conversation'])
        self.assertIsNone(session.cleaning_history()[0]['transformation'])
        self.assertEqual(session.cleaning_history()[0]['description'], 'Old step')
        assert_frame_equal(session.undo_clean()[0].df, frame)
