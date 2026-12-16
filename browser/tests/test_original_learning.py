import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from original_browser.assets import OriginalAssets
from original_browser.game import ActionError, BrowserVillage
from original_browser.saves import read_key
from original_fixture import woodland_fixture


@unittest.skipUnless(os.environ.get("VL_TEST_ORIGINAL_ASSETS"), "Original expansion not configured")
class LearningTests(unittest.TestCase):
    def test_free_original_learning_persists_and_requires_deadline(self):
        assets = OriginalAssets(Path(os.environ["VL_TEST_ORIGINAL_ASSETS"]))
        with TemporaryDirectory() as name:
            path = Path(name) / "play"
            browser = woodland_fixture(assets, path)
            query = {"query": "Mangos"}
            material = next(m for m in browser.materials(query)["materials"] if m["id"] == 26)
            self.assertEqual((material["name"], material["seconds"], material["blocked"]), ("Mangos", 60, ""))
            start = {"action": "learn", "material": 26, "requestId": str(uuid4())}
            finish = {"action": "finish-learning", "material": 26, "requestId": str(uuid4())}
            baseline = browser.snapshot()
            with patch("time.time", return_value=baseline["clock"]):
                browser.act(start)
                browser.act(start)
            tracked = next(m for m in browser.materials(query)["materials"] if m["id"] == 26)
            self.assertEqual(tracked["ends"], baseline["clock"] + 60)
            with patch("time.time", return_value=tracked["ends"] - 1):
                with self.assertRaisesRegex(ActionError, "timer has not finished"):
                    browser.act(finish)
            with patch("time.time", return_value=tracked["ends"]):
                reloaded = BrowserVillage(assets, path, read_key(path))
                reloaded.act({**finish, "requestId": str(uuid4())})
                record = reloaded.normal()["materialLearning"]["26"]
                self.assertEqual((record["status"], record["gemsSpent"]), ("unlocked", 0))
                self.assertEqual(next(m for m in reloaded.materials(query)["materials"] if m["id"] == 26)["blocked"],
                                 "Already learned")
                with self.assertRaisesRegex(ActionError, "non-seasonal material"):
                    reloaded.act({**start, "material": 0, "requestId": str(uuid4())})
