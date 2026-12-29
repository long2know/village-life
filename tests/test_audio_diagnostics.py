"""Unit tests for the read-only original-client audio diagnostics.

Every test runs against temporary databases. The helpers under test must never
modify a save, the game tables or the emulator configuration, so the tests
assert both the reported values and that the files are byte-for-byte unchanged.
"""
from pathlib import Path
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

from villagelife.platforms import bluestacks as bs
from villagelife.protocol.original_client import audio
from villagelife.protocol.original_client.catalog import OriginalDefinitions


PAYLOAD = {
    'originalSave': {
        'normal': {'areaId': 7},
        'gameSettings': {'musicEnabled': False, 'soundEnabled': True},
    }
}


def _make_save_db(path: Path, payload=PAYLOAD, village_id='village-1') -> Path:
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            'CREATE TABLE villages (village_id TEXT PRIMARY KEY, owner_id TEXT NOT NULL,'
            ' format TEXT NOT NULL, schema_version INTEGER NOT NULL,'
            ' revision INTEGER NOT NULL DEFAULT 0, payload_json TEXT NOT NULL,'
            ' created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL)'
        )
        conn.execute(
            'INSERT INTO villages VALUES (?,?,?,?,?,?,?,?)',
            (village_id, 'owner', 'original', 1, 0, json.dumps(payload), 1, 2),
        )
        conn.commit()
    return path


def _make_tables_db(path: Path) -> Path:
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            'CREATE TABLE game_tables(id INTEGER PRIMARY KEY, source_id INTEGER,'
            ' name TEXT, declared_rows INTEGER, actual_rows INTEGER)'
        )
        conn.execute(
            'CREATE TABLE game_rows(table_id INTEGER, ordinal INTEGER, row_id TEXT,'
            ' fields_json TEXT, PRIMARY KEY(table_id, ordinal))'
        )

        def add(table_id, name, rows):
            conn.execute('INSERT INTO game_tables VALUES (?,?,?,?,?)',
                         (table_id, 1, name, len(rows), len(rows)))
            for ordinal, row in enumerate(rows):
                conn.execute('INSERT INTO game_rows VALUES (?,?,?,?)',
                             (table_id, ordinal, str(row.get('id')), json.dumps(row)))

        add(1, 'area', [{'id': 7, 'name': 'Woodland', 'scenario': 70}])
        add(2, 'scenario', [{'id': 70, 'name': 'Woodland Day', 'backgroundMusic': 5}])
        add(3, 'audio', [{'id': 5, 'name': 'Woodland Theme', 'asset': 'files/mp3/lvig1'}])
        conn.commit()
    return path


class SavedAudioTests(unittest.TestCase):

    def test_reports_saved_toggles_and_area(self):
        with tempfile.TemporaryDirectory() as folder:
            db = _make_save_db(Path(folder) / 'worlds.sqlite3')
            result = audio.saved_audio(db)
        self.assertEqual(result['villageId'], 'village-1')
        self.assertEqual(result['areaId'], 7)
        self.assertEqual(result['music'], 'false')
        self.assertEqual(result['sound'], 'true')
        self.assertIn('verbatim', result['note'])

    def test_reads_a_specific_village(self):
        with tempfile.TemporaryDirectory() as folder:
            db = _make_save_db(Path(folder) / 'worlds.sqlite3')
            result = audio.saved_audio(db, village_id='village-1')
        self.assertEqual(result['villageId'], 'village-1')

    def test_string_toggles_from_the_game_are_preserved(self):
        payload = {'originalSave': {
            'normal': {'areaId': 3},
            'gameSettings': {'musicEnabled': 'false', 'soundEnabled': 'true'},
        }}
        with tempfile.TemporaryDirectory() as folder:
            db = _make_save_db(Path(folder) / 'worlds.sqlite3', payload)
            result = audio.saved_audio(db)
        self.assertEqual(result['music'], 'false')
        self.assertEqual(result['sound'], 'true')

    def test_unknown_village_reports_none(self):
        with tempfile.TemporaryDirectory() as folder:
            db = _make_save_db(Path(folder) / 'worlds.sqlite3')
            result = audio.saved_audio(db, village_id='other')
        self.assertIsNone(result['music'])
        self.assertEqual(result['note'], 'No original-client village was found.')

    def test_missing_database_is_reported_without_error(self):
        with tempfile.TemporaryDirectory() as folder:
            result = audio.saved_audio(Path(folder) / 'missing.sqlite3')
        self.assertIsNone(result['villageId'])
        self.assertEqual(result['note'], 'No village database exists yet.')

    def test_database_is_not_modified(self):
        with tempfile.TemporaryDirectory() as folder:
            db = _make_save_db(Path(folder) / 'worlds.sqlite3')
            before = db.read_bytes()
            audio.saved_audio(db)
            after = db.read_bytes()
        self.assertEqual(before, after)


class AreaMusicTests(unittest.TestCase):

    def test_resolves_area_scenario_and_audio_asset(self):
        with tempfile.TemporaryDirectory() as folder:
            definitions = OriginalDefinitions(_make_tables_db(Path(folder) / 'tables.sqlite3'))
            result = audio.area_music(definitions, 7)
        self.assertEqual(result['area'], 'Woodland')
        self.assertEqual(result['scenario'], 'Woodland Day')
        self.assertEqual(result['musicId'], 5)
        self.assertEqual(result['musicName'], 'Woodland Theme')
        self.assertEqual(result['asset'], 'files/mp3/lvig1')
        self.assertNotIn('error', result)

    def test_missing_area_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            definitions = OriginalDefinitions(_make_tables_db(Path(folder) / 'tables.sqlite3'))
            result = audio.area_music(definitions, 999)
        self.assertEqual(result['areaId'], 999)
        self.assertIn('error', result)

    def test_missing_area_id_is_reported(self):
        result = audio.area_music(object(), None)
        self.assertEqual(result['areaId'], None)
        self.assertIn('error', result)


class InstanceCpuTests(unittest.TestCase):

    def _binding(self, folder: Path, ident='Pie64_3') -> Path:
        path = folder / 'bluestacks-binding.json'
        path.write_text(json.dumps({'id': ident, 'name': 'Village Life'}), encoding='utf-8')
        return path

    def _instance(self, cpus):
        return bs.Instance('Pie64_3', 'Village Life', 5555, None, cpus)

    def test_low_allocation_reports_advice(self):
        with tempfile.TemporaryDirectory() as folder:
            binding = self._binding(Path(folder))
            with patch.object(bs, 'list_instances', return_value=[self._instance(2)]):
                result = audio.instance_cpu(binding)
        self.assertEqual(result['cores'], 2)
        self.assertFalse(result['ok'])
        self.assertIn('4', result['advice'])
        self.assertEqual(result['recommended'], bs.MIN_AUDIO_CPUS)

    def test_adequate_allocation_is_ok(self):
        with tempfile.TemporaryDirectory() as folder:
            binding = self._binding(Path(folder))
            with patch.object(bs, 'list_instances', return_value=[self._instance(4)]):
                result = audio.instance_cpu(binding)
        self.assertEqual(result['cores'], 4)
        self.assertTrue(result['ok'])
        self.assertIsNone(result['advice'])

    def test_unknown_allocation_has_no_warning(self):
        with tempfile.TemporaryDirectory() as folder:
            binding = self._binding(Path(folder))
            with patch.object(bs, 'list_instances', return_value=[self._instance(None)]):
                result = audio.instance_cpu(binding)
        self.assertIsNone(result['cores'])
        self.assertTrue(result['ok'])
        self.assertIsNone(result['advice'])

    def test_binding_with_byte_order_mark_is_read(self):
        with tempfile.TemporaryDirectory() as folder:
            binding = Path(folder) / 'bluestacks-binding.json'
            binding.write_text(json.dumps({'id': 'Pie64_3'}), encoding='utf-8-sig')
            with patch.object(bs, 'list_instances', return_value=[self._instance(4)]):
                result = audio.instance_cpu(binding)
        self.assertEqual(result['instance'], 'Pie64_3')
        self.assertTrue(result['ok'])

    def test_missing_binding_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            result = audio.instance_cpu(Path(folder) / 'bluestacks-binding.json')
        self.assertIsNone(result['instance'])
        self.assertIn('No BlueStacks instance', result['advice'])

    def test_missing_instance_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            binding = self._binding(Path(folder))
            with patch.object(bs, 'list_instances', return_value=[]):
                result = audio.instance_cpu(binding)
        self.assertEqual(result['instance'], 'Pie64_3')
        self.assertIsNone(result['cores'])
        self.assertIn('no longer listed', result['advice'])


class ReportTests(unittest.TestCase):

    def test_report_combines_saved_state_instance_and_music(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            db = _make_save_db(root / 'worlds.sqlite3')
            tables = _make_tables_db(root / 'tables.sqlite3')
            binding = root / 'bluestacks-binding.json'
            binding.write_text(json.dumps({'id': 'Pie64_3'}), encoding='utf-8')
            with patch.object(bs, 'list_instances',
                              return_value=[bs.Instance('Pie64_3', 'Village Life', 5555, None, 4)]):
                result = audio.report(db, game_tables=tables)
        self.assertEqual(result['saved']['music'], 'false')
        self.assertTrue(result['instance']['ok'])
        self.assertEqual(result['music']['musicName'], 'Woodland Theme')
        self.assertTrue(any('local OBB' in note for note in result['notes']))

    def test_report_uses_explicit_binding_for_imported_saves(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            imported = root / 'imported-villages'
            imported.mkdir()
            db = _make_save_db(imported / 'village.sqlite3')
            binding = root / 'bluestacks-binding.json'
            binding.write_text(json.dumps({'id': 'Pie64_3'}), encoding='utf-8')
            with patch.object(bs, 'list_instances',
                              return_value=[bs.Instance('Pie64_3', 'Village Life', 5555, None, 2)]):
                result = audio.report(db, binding=binding)
        self.assertEqual(result['instance']['instance'], 'Pie64_3')
        self.assertFalse(result['instance']['ok'])

    def test_report_without_game_tables_omits_music(self):
        with tempfile.TemporaryDirectory() as folder:
            db = _make_save_db(Path(folder) / 'worlds.sqlite3')
            with patch.object(bs, 'list_instances', return_value=[]):
                result = audio.report(db)
        self.assertNotIn('music', result)
        self.assertIn('saved', result)
        self.assertIn('instance', result)


if __name__ == '__main__':
    unittest.main()
