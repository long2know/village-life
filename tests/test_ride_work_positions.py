"""Regression tests for native work-position projection (Riverside walking).

The native Script_2656_VillagerGetWorkPosition treats sourcePosition and
villagerPathingPosition as centi-tile offsets, quantizes the resulting tile
coordinate to quarter tiles, and applies the work-area/task special cases.
"""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from villagelife.protocol.original_client.catalog import OriginalDefinitions
from villagelife.protocol.original_client.work_position import gathering_anchor, native_work_position
from villagelife.protocol.original_client.worker_projection import worker_position


def make_definitions():
    rows = {
        'material_source': [{'id': 'src1', 'task': '10'},
                            {'id': 'src2', 'task': '20'},
                            {'id': 'src3', 'task': '30'}],
        'task': [{'id': '10', 'taskType': '3', 'workAreaType': '1'},
                 {'id': '20', 'taskType': '7', 'workAreaType': '1'},
                 {'id': '30', 'taskType': '3', 'workAreaType': '8'}],
        'work_area': [{'id': '1', 'sourcePosition': '0,25', 'villagerPosition': '75,50',
                       'collisionComponent': '2'},
                      {'id': '8', 'sourcePosition': '0,25', 'villagerPosition': '75,50'}],
        'collision_component': [{'id': '2', 'villagerPathingPosition': '25,-25,-10'}],
    }
    folder = Path(tempfile.mkdtemp())
    path = folder / 'game_tables.sqlite'
    connection = sqlite3.connect(path)
    connection.execute('CREATE TABLE game_tables(id INTEGER PRIMARY KEY, source_id INTEGER, name TEXT, declared_rows INTEGER, actual_rows INTEGER)')
    connection.execute('CREATE TABLE game_rows(table_id INTEGER, ordinal INTEGER, row_id TEXT, fields_json TEXT, PRIMARY KEY(table_id, ordinal))')
    for index, (table, table_rows) in enumerate(sorted(rows.items()), start=1):
        connection.execute('INSERT INTO game_tables VALUES (?,?,?,?,?)', (index, 1, table, len(table_rows), len(table_rows)))
        for ordinal, row in enumerate(table_rows):
            connection.execute('INSERT INTO game_rows VALUES (?,?,?,?)', (index, ordinal, str(ordinal), json.dumps(row)))
    connection.commit()
    connection.close()
    return OriginalDefinitions(path)


class NativeWorkPositionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.defs = make_definitions()

    def source(self, source_id):
        return {'id': source_id, 'templateType': 'material_source', 'templateId': source_id,
                'position': {'x': 2800, 'y': 4424}, 'rotation': 0}

    def task(self, task_id):
        return self.defs.item('task', task_id)

    def test_anchor_uses_centi_tile_offsets_and_quantization(self):
        anchor = gathering_anchor(self.defs, self.source('src1'), self.task('10'))
        # base tile (112.0, 176.96) + sourcePosition (0,25)/100 + pathing (25,-25)/100
        # -> tile (112.25, 176.96), quantized to quarter tiles.
        self.assertEqual((anchor['x'], anchor['y']), (2806.25, 4418.75))

    def test_worker_position_matches_native_anchor(self):
        source = self.source('src1')
        task = self.task('10')
        self.assertEqual(worker_position(self.defs, source, task), gathering_anchor(self.defs, source, task))

    def test_taskType7_workAreaType1_subtracts_a_quarter_tile_on_x(self):
        # taskType 7 + workAreaType 1: x loses 0.25 tile -> 112.0 tile.
        anchor = native_work_position(self.defs, self.source('src2'), self.task('20'))
        self.assertEqual((anchor['x'], anchor['y']), (2800.0, 4418.75))

    def test_workAreaType8_adds_three_quarters_tile_on_y(self):
        # taskType 3 + workAreaType 8: y gains 0.75 tile on top of the offsets.
        anchor = native_work_position(self.defs, self.source('src3'), self.task('30'))
        # x: 112.0 + (0+75)/100 = 112.75 -> 112.75 tile; y: 176.96 + 0.75 + 0.75 = 178.46 -> 178.25 tile
        self.assertEqual((anchor['x'], anchor['y']), (2818.75, 4456.25))

    def test_positions_are_quantized_to_quarter_tiles(self):
        for source_id, task_id in (('src1', '10'), ('src2', '20'), ('src3', '30')):
            anchor = native_work_position(self.defs, self.source(source_id), self.task(task_id))
            for value in (anchor['x'], anchor['y']):
                # One quarter tile is 25 / 4 = 6.25 pixels.
                self.assertEqual(value % 6.25, 0)

    def test_non_gathering_task_returns_none(self):
        source = self.source('src1')
        self.assertIsNone(gathering_anchor(self.defs, source, {'id': '20', 'taskType': '7', 'workAreaType': '1'}))

    def test_task_must_match_source_task(self):
        source = self.source('src1')
        wrong_task = {'id': '99', 'taskType': '3', 'workAreaType': '1'}
        self.assertIsNone(gathering_anchor(self.defs, source, wrong_task))


# Native reference positions for the Riverside (area 2) authored sources,
# recovered from the standalone client work-position formula.
NATIVE_AREA2_POSITIONS = {
    'UserMaterialSource_681090344_140484': (2806.25, 4418.75),
    'UserMaterialSource_681090344_140485': (2306.25, 4212.5),
    'UserMaterialSource_681090344_140486': (3437.5, 5006.25),
    'UserMaterialSource_681090344_140487': (4512.5, 3743.75),
    'UserMaterialSource_681090344_140488': (4375.0, 2918.75),
    'UserMaterialSource_681090344_140489': (3718.75, 2931.25),
    'UserMaterialSource_681090344_140490': (3418.75, 3606.25),
    'UserMaterialSource_681090344_140491': (2306.25, 2718.75),
    'UserMaterialSource_681090344_140492': (2693.75, 3687.5),
    'UserMaterialSource_681090344_140493': (3125.0, 2450.0),
    'UserMaterialSource_681090344_140494': (4106.25, 2018.75),
    'UserMaterialSource_681090344_140495': (4862.5, 3406.25),
    'UserMaterialSource_681090344_140496': (3693.75, 4662.5),
    '00531': (3031.25, 4781.25),
    '00533': (4200.0, 4043.75),
}


class AuthoredAreaPositionTests(unittest.TestCase):
    """Area 2 gathering anchors must match the native reference values."""

    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / 'private-assets' / 'game_tables.sqlite'
        if not path.is_file():
            raise unittest.SkipTest('authored game tables not available')
        cls.defs = OriginalDefinitions(path)
        from villagelife.protocol.original_client.world import OriginalWorldRules
        cls.world = OriginalWorldRules(cls.defs)

    def test_area2_source_anchors_match_native_values(self):
        checked = 0
        for source in self.world.authored(2):
            if source.get('templateType') != 'material_source':
                continue
            material = self.defs.item('material_source', source['templateId'])
            task = self.defs.item('task', int(material['task']))
            anchor = gathering_anchor(self.defs, source, task)
            self.assertIsNotNone(anchor)
            self.assertEqual((anchor['x'], anchor['y']), NATIVE_AREA2_POSITIONS[source['id']])
            worker = worker_position(self.defs, source, task)
            self.assertEqual((worker['x'], worker['y']), (anchor['x'], anchor['y']))
            checked += 1
        self.assertEqual(checked, len(NATIVE_AREA2_POSITIONS))

    def test_area2_anchors_do_not_land_on_the_river_tile(self):
        for source in self.world.authored(2):
            if source.get('templateType') != 'material_source':
                continue
            material = self.defs.item('material_source', source['templateId'])
            task = self.defs.item('task', int(material['task']))
            anchor = gathering_anchor(self.defs, source, task)
            self.assertIsNotNone(anchor)
            tx = int(anchor['x'] // 25)
            ty = int(anchor['y'] // 25)
            row = self.defs.item('expandedCollisionmap', '7')
            values = [int(v) for v in row['tilemapData'].split(',') if v.strip() != '']
            self.assertNotEqual(values[ty * int(row['tilesWide']) + tx], 6)


if __name__ == '__main__':
    unittest.main()
