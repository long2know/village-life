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
class SettlementTests(unittest.TestCase):
    def test_level_gate_and_moving_only_idle_residents_to_an_unlocked_area(self):
        with TemporaryDirectory() as name:
            path = Path(name) / "play"
            browser = woodland_fixture(OriginalAssets(Path(os.environ["VL_TEST_ORIGINAL_ASSETS"])), path)

            def act(verb, **fields):
                return browser.act({"action": verb, "requestId": str(uuid4()), **fields})

            view = browser.snapshot()
            worker = next(row["id"] for row in view["entities"] if row.get("canWork"))
            bush = next(row["id"] for row in view["entities"] if row["name"] == "Strawberry Bush")
            self.assertEqual(view["settlement"]["unlock"], {"id": 2, "name": "Riverside", "level": 10})
            with self.assertRaisesRegex(ActionError, "level too low"):
                act("unlock-next-area", area=2)
            with self.assertRaises(ActionError):
                act("move-resident", area=2, villager=worker)
            with self.assertRaises(ActionError):
                act("visit-area", area=2)
            with self.assertRaises(ActionError):
                act("unlock-next-area", area=3)

            # A post-tutorial, level-10 test save. Advance neither a real user's
            # save nor the production client's level gate.
            def level_ten(payload):
                payload["originalSave"]["normal"]["user"].update(userLevel=10, userLevelID=10)
                return {}

            browser.repo.mutate(browser.village_id, operation_key="test:level-ten", request={}, change=level_ten)
            opened = act("unlock-next-area", area=2)
            self.assertEqual(opened["settlement"]["targets"], [{"id": 2, "name": "Riverside"}])
            job, = act("gather", villager=worker, source=bush)["work"]
            with self.assertRaisesRegex(ActionError, "Collect existing villager work"):
                act("move-resident", area=2, villager=worker)
            with patch("time.time", return_value=job["ends"]):
                act("harvest", job=job["id"])
                moved = act("move-resident", area=2, villager=worker)
            self.assertEqual(moved["area"], 1)
            self.assertNotIn(worker, [e["id"] for e in moved["entities"]])
            resident = next(obj for obj in browser.normal()["world"]["entities"] if obj["id"] == worker)
            self.assertEqual((resident["position"]["areaId"], resident["shelterBedId"]), (2, ""))
            visited = act("visit-area", area=2)
            self.assertEqual(visited["region"], "Riverside")
            self.assertIn(worker, [e["id"] for e in visited["entities"]])
            shrine = next(e for e in visited["entities"] if e["kind"] == "shrine")
            self.assertEqual(visited["camera"], {k: shrine[k] for k in ("x", "y")})
            browser = BrowserVillage(browser.assets, path, read_key(path))
            self.assertEqual(browser.snapshot()["area"], 2)
            returned = act("visit-area", area=1)
            self.assertNotIn(worker, [e["id"] for e in returned["entities"]], "Visiting must not transfer a resident")
            act("visit-area", area=2)
            act("move-resident", area=1, villager=worker)
            returned = act("visit-area", area=1)
            self.assertIn(worker, [e["id"] for e in returned["entities"]])
            story = next(q for q in browser.normal()["quests"] if q["questTypeId"] == 12)
            target = next(q["target"] for q in returned["care"]["quests"] if q["id"] == story["id"])
            self.assertEqual(target, browser.defs.item("story", story["objectId"])["title"])
