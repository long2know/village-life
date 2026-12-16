from contextlib import closing
from hashlib import file_digest, sha256
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import sqlite3
import struct
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from uuid import uuid4
import zlib

from villagelife.persistence.sqlite_store import dumps

from original_browser.__main__ import Server
from original_browser.assets import MAPS, OriginalAssets, TILE_BYTES
from original_browser.game import ActionError, BrowserVillage
from original_browser.saves import DB_NAME, import_save, read_key, write_state
from original_fixture import woodland_fixture


REAL_ASSETS = os.environ.get("VL_TEST_ORIGINAL_ASSETS")


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def fixture_expansion(folder, tile):
    prefix, width, height = MAPS[1]
    names = bytearray()
    entries = bytearray()
    for x in range(width):
        for y in range(height):
            entries += struct.pack("<4I", len(names), 0, len(tile), 0)
            names += f"{prefix}_{x}{y}.tga\0".encode()
    header = struct.pack("<4sIII", b"TCF1", width * height, len(names), len(tile))
    (folder / "expansion.obb").write_bytes(header + entries + names + tile)
    (folder / "game_tables.sqlite").touch()


def startup_assets(root):
    directory = root / "synthetic"
    directory.mkdir()
    # Startup must not need a decodable Woodland map or any proprietary assets.
    fixture_expansion(directory, b"not terrain")
    rows = {
        "seq_state_tablet_ftue": {"id": "1", "persist": "27", "sequenceType": "62",
                                  "dataJSON": json.dumps({"refId": "test-only"})},
        "villager_starting_variation": {"id": "1", "refId": "test-only", "name": "Example"},
    }
    with closing(sqlite3.connect(directory / "game_tables.sqlite")) as db, db:
        db.executescript("""
            CREATE TABLE game_tables(id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE game_rows(table_id INTEGER, ordinal INTEGER, fields_json TEXT);
        """)
        for ident, (table, row) in enumerate(rows.items(), 1):
            db.execute("INSERT INTO game_tables VALUES (?,?)", (ident, table))
            db.execute("INSERT INTO game_rows VALUES (?,0,?)", (ident, json.dumps(row)))
    return directory


class TutorialProfileTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.assets = OriginalAssets(startup_assets(self.root))

    def test_initial_login_and_blocked_village_actions_preserve_the_real_save(self):
        state = self.root / "play"
        state.mkdir()
        write_state(state, "fresh")
        game = BrowserVillage(self.assets, state, read_key(state))
        self.assertEqual(game.snapshot(), {"mode": "fresh", "tutorial": {"activeSequence": 0}})
        before = game.repo.read_village(game.village_id).payload["originalSave"]
        self.assertIsNone(before.get("normal"))
        self.assertEqual(before["userHash"]["activeSequence"], 0)
        for operation in (game.music, lambda: game.recipes({}), lambda: game.materials({}),
                          lambda: game.act({"action": "gather", "requestId": str(uuid4())})):
            with self.assertRaisesRegex(ActionError, "tutorial") as rejected:
                operation()
            self.assertEqual(rejected.exception.status, 409)
        self.assertEqual(game.repo.read_village(game.village_id).payload["originalSave"], before)
        with self.assertRaises(FileExistsError):
            woodland_fixture(self.assets, state)

    def test_legacy_checkpoint_is_preserved_on_import_and_restart(self):
        source = self.root / "private_state"
        source.mkdir()
        key = sha256(b"test-device").hexdigest()
        profile = source / f"{key}.json"
        profile.write_text(json.dumps({"deviceId": "test-device", "pId": "19"}))
        save = source / f"{key}.tutorial.json"
        payload = {"version": 1, "userHash": {"activeSequence": 27, "data": {"villagers": [
            {"id": "test-only", "name": "Private name", "variationId": 1}
        ]}}}
        save.write_text(json.dumps(payload))
        before = digest(profile), digest(save)
        state = self.root / "play"
        import_save(source, state, None)
        for _ in range(2):
            game = BrowserVillage(self.assets, state, read_key(state))
            self.assertEqual(game.snapshot(), {"mode": "legacy", "tutorial": {"activeSequence": 27}})
            self.assertEqual(game.repo.read_village(game.village_id).payload["originalSave"], payload)
        self.assertEqual((digest(profile), digest(save)), before)
        for invalid in (None, True, -1, "27", 2**53):
            payload["userHash"]["activeSequence"] = invalid
            save.write_text(json.dumps(payload))
            with self.subTest(checkpoint=invalid), self.assertRaisesRegex(ValueError, "checkpoint"):
                import_save(source, self.root / "invalid", None)
            self.assertFalse((self.root / "invalid").exists())


class TileFormatTests(unittest.TestCase):
    def test_decodes_identical_5551_words_and_rejects_bad_streams(self):
        pixels = b"\xc1\x07\x01\xf8" * (TILE_BYTES // 4)
        header = struct.pack("<4I", 1024, 1024, 0x80800000, 0)
        compressed = zlib.compress(pixels)
        with TemporaryDirectory() as folder:
            path = Path(folder)
            fixture_expansion(path, header + compressed + b"\0\0")
            self.assertEqual(OriginalAssets(path).tile(1, 0, 0), pixels)
            for bad in (header + compressed[:-1], header + compressed + b"\xff",
                        header + zlib.compress(pixels + b"\0"), b"BAD!" + header[4:] + compressed):
                with self.subTest(prefix=bad[:4], size=len(bad)):
                    fixture_expansion(path, bad)
                    with self.assertRaises((ValueError, zlib.error)):
                        OriginalAssets(path).tile(1, 0, 0)


@unittest.skipUnless(REAL_ASSETS, "Set VL_TEST_ORIGINAL_ASSETS to a private prepared expansion")
class OriginalIntegrationTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.assets = OriginalAssets(Path(REAL_ASSETS))
        self.seed = woodland_fixture(self.assets, self.folder / "seed")

    def test_current_backup_gather_and_restart_without_touching_source(self):
        source = self.folder / "backup.sqlite3"
        self.seed.repo.backup_to(source)
        before = digest(source)
        stage = self.folder / "play"
        import_save(source, stage, None)
        key = read_key(stage)
        original = self.seed.snapshot()
        actual = BrowserVillage(self.assets, stage, key)
        view = actual.snapshot()
        self.assertEqual(view["mode"], "backup")
        self.assertEqual(view["camera"], original["camera"])
        self.assertEqual(view["inventory"], original["inventory"])
        self.assertEqual(view["terrain"], {"columns": 8, "rows": 5, "tileSize": 1024})
        self.assertTrue(view["music"])
        self.assertGreater(len(actual.music()), 1000)
        person = next(row for row in view["entities"] if row.get("canWork"))
        berries = next(row for row in view["entities"] if row["name"] == "Strawberry Bush")

        def action(game, verb, **fields):
            return game.act({"action": verb, "requestId": str(uuid4()), **fields})

        view = action(actual, "rename", villager=person["id"], name="Private test resident")
        renamed = next(row for row in view["entities"] if row["id"] == person["id"])
        self.assertEqual(renamed["name"], "Private test resident")
        with patch("time.time", return_value=view["clock"]):
            view = action(actual, "gather", villager=person["id"], source=berries["id"])
            job, = view["work"]
            self.assertEqual(berries["gatherSeconds"], 30)
            self.assertIn(job["ends"] - view["clock"], {22, 30})
            with self.assertRaisesRegex(ActionError, "not complete"):
                action(actual, "harvest", job=job["id"])
        with patch("time.time", return_value=job["ends"]):
            reopened = BrowserVillage(self.assets, stage, key)
            self.assertEqual(reopened.snapshot()["work"], [job])
            harvested = action(reopened, "harvest", job=job["id"])
            self.assertEqual(harvested["work"], [])
            stock = {row["id"]: row["amount"] for row in view["inventory"]}
            strawberries = next(row for row in harvested["inventory"] if row["id"] == "107")
            self.assertEqual(strawberries["name"], "Strawberries")
            self.assertEqual(strawberries["amount"], stock.get("107", 0) + 25)
            self.assertEqual(action(reopened, "harvest", job=job["id"])["inventory"], harvested["inventory"])
        self.assertEqual(digest(source), before)
        self.assertFalse(source.with_name(source.name + "-wal").exists())
        with self.assertRaises(FileExistsError):
            import_save(source, stage, None)

    def test_legacy_pair_keeps_its_progress_and_does_not_export_profile(self):
        source = self.folder / "private_state"
        source.mkdir()
        device = "synthetic-legacy-device"
        slot = sha256(device.encode()).hexdigest()
        profile = source / f"{slot}.json"
        save = source / f"{slot}.tutorial.json"
        tagged = "synthetic-profile-only-field"
        profile.write_text(json.dumps({"deviceId": device, "pId": self.seed.identity["pId"], "private": tagged}))
        payload = self.seed.repo.read_village(self.seed.village_id).payload["originalSave"]
        payload["normal"]["user"]["name"] = "Restored test village"
        save.write_text(dumps(payload))
        hashes = [digest(file) for file in (profile, save)]
        play = self.folder / "play"
        import_save(source, play, None)
        restored = BrowserVillage(self.assets, play, read_key(play))
        key = read_key(play)
        with Server(("127.0.0.1", 0), restored, key, static=True) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=4)) as http:
                    http.request("GET", "/api/village")
                    response = http.getresponse()
                    self.assertEqual(response.status, 401)
                    response.read()
                    http.request("POST", "/api/unlock", body=b"{}", headers={"Authorization": f"Bearer {key}",
                                                                            "Content-Type": "application/json"})
                    response = http.getresponse()
                    self.assertEqual(response.status, 200)
                    ticket = json.loads(response.read())["ticket"]
                    self.assertNotEqual(ticket, key)
                    ticket_headers = {"Authorization": f"Bearer {ticket}", "Content-Type": "application/json"}
                    http.request("POST", "/api/unlock", body=b"{}", headers=ticket_headers)
                    response = http.getresponse()
                    self.assertEqual(response.status, 403, "A session ticket must not mint another ticket")
                    response.read()
                    http.request("GET", "/api/village", headers=ticket_headers)
                    response = http.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(json.loads(response.read())["mode"], "legacy")
                    http.request("GET", "/api/village", headers={"Authorization": f"Bearer {key}",
                                                                  "Origin": "http://different.test"})
                    response = http.getresponse()
                    self.assertEqual(response.status, 403)
                    response.read()
                    http.request("GET", "/api/village", headers={"Authorization": f"Bearer {key}"})
                    response = http.getresponse()
                    raw = response.read()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.getheader("Cache-Control"), "no-store")
                    self.assertNotIn(tagged.encode(), raw)
                    self.assertNotIn(device.encode(), raw)
                    self.assertEqual(json.loads(raw)["name"], "Restored test village")
                    self.assertEqual(json.loads(raw)["mode"], "legacy")
                    http.request("GET", "/api/terrain/1/0/0", headers={"Authorization": f"Bearer {key}"})
                    response = http.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.read(), self.assets.tile(1, 0, 0))
            finally:
                server.shutdown()
                thread.join(timeout=4)
        self.assertTrue((play / DB_NAME).is_file())
        self.assertEqual([digest(file) for file in (profile, save)], hashes)

    def test_refuses_pending_sqlite_journal(self):
        source = self.folder / "backup.sqlite3"
        self.seed.repo.backup_to(source)
        source.with_name(source.name + "-wal").write_bytes(b"not checkpointed")
        destination = self.folder / "must-not-install"
        with self.assertRaisesRegex(ValueError, "pending journal"):
            import_save(source, destination, None)
        self.assertFalse(destination.exists())
