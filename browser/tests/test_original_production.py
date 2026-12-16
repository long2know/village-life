import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from original_browser.assets import OriginalAssets
from original_browser.game import ActionError
from original_fixture import woodland_fixture


@unittest.skipUnless(os.environ.get("VL_TEST_ORIGINAL_ASSETS"), "Original expansion not configured")
class ProductionTests(unittest.TestCase):
    def setUp(self):
        state = TemporaryDirectory()
        self.addCleanup(state.cleanup)
        assets = OriginalAssets(Path(os.environ["VL_TEST_ORIGINAL_ASSETS"]))
        self.game = woodland_fixture(assets, Path(state.name) / "play")
        self.view = self.game.snapshot()
        self.shop = next(site for site in self.view["stations"] if site["kind"] == "workshop")
        self.worker = next(entity["id"] for entity in self.view["entities"] if entity.get("canWork"))

    def produce(self, task, station=None):
        return {"action": "produce", "requestId": str(uuid4()), "task": task,
                "villager": self.worker, "station": station or self.shop["id"]}

    def test_paid_recipe_and_timed_harvest_match_original_tables(self):
        search = {"station": self.shop["id"], "query": "flint pick"}
        recipe, = self.game.recipes(search)["recipes"]
        self.assertEqual((recipe["name"], recipe["id"], recipe["seconds"], recipe["blocked"]),
                         ("Craft Flint Pick", 35, 60, ""))
        self.assertIn({"name": "Flint Shards", "have": 5.0, "need": 3.0, "use": 3.0}, recipe["requirements"])
        command = self.produce(recipe["id"])
        view = self.game.act(command)
        job, = view["work"]
        duplicate = self.game.act(command)
        self.assertEqual(duplicate["work"], [job])
        self.assertEqual(next(row["amount"] for row in duplicate["inventory"] if row["id"] == "87"), 2)
        self.assertTrue(self.game.recipes(search)["recipes"][0]["blocked"])
        collect = {"action": "harvest", "requestId": str(uuid4()), "job": job["id"]}
        with patch("time.time", return_value=job["ends"] - 1):
            with self.assertRaisesRegex(ActionError, "not complete"):
                self.game.act(collect)
        have = next((row["amount"] for row in self.view["inventory"] if row["id"] == "122"), 0)
        with patch("time.time", return_value=job["ends"]):
            view = self.game.act({**collect, "requestId": str(uuid4())})
        self.assertEqual(next(row["amount"] for row in view["inventory"] if row["id"] == "122"), have + 1)

    def test_site_membership_paging_and_foundation_cost_gate(self):
        first = self.game.recipes({"station": self.shop["id"]})
        second = self.game.recipes({"station": self.shop["id"], "offset": first["pageSize"]})
        self.assertGreater(first["count"], first["pageSize"])
        self.assertFalse({row["id"] for row in first["recipes"]} & {row["id"] for row in second["recipes"]})
        foundation = next(site for site in self.view["stations"] if site["name"] == "Build Mud Farm House")
        project, = self.game.recipes({"station": foundation["id"]})["recipes"]
        self.assertEqual(project["blocked"], "Requirements not met")
        with self.assertRaises(ActionError):
            self.game.act(self.produce(project["id"], foundation["id"]))
        for task in (True, "35", 14, project["id"]):
            with self.assertRaisesRegex(ActionError, "does not belong"):
                self.game.act(self.produce(task))
        with self.assertRaisesRegex(ActionError, "not in the active village"):
            self.game.recipes({"station": "not-a-station"})
        self.assertEqual(self.game.snapshot()["inventory"], self.view["inventory"])
        self.assertEqual(self.game.snapshot()["work"], [])
