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
class LocalDatingTests(unittest.TestCase):
    def test_only_local_opted_in_pair_can_reach_saved_wedding(self):
        assets = OriginalAssets(Path(os.environ["VL_TEST_ORIGINAL_ASSETS"]))
        with TemporaryDirectory() as name:
            path = Path(name) / "play"
            browser = woodland_fixture(assets, path)
            view = browser.snapshot()
            local = next(ident for ident, person in view["localDating"]["people"].items() if person["singleAdult"])
            married = next(ident for ident, rows in view["families"].items() if
                           any(r["relation"] == "Spouse" for r in rows["relations"]))
            now = view["clock"]

            def act(verb, **fields):
                return browser.act({"action": verb, "requestId": str(uuid4()), "villager": local, **fields})

            with patch("time.time", return_value=now):
                with self.assertRaises(ActionError):
                    act("find-dates")
                with self.assertRaises(ActionError):
                    act("date-opt-in", villager=married)
                act("date-opt-in")
                # A two-star rarity gap makes acceptance impossible even on a zero draw.
                with patch.object(browser.game.dating, "npc_skills", return_value=(0, [])):
                    view = act("find-dates")
                guest = next(p for p in view["localDating"]["candidates"]
                             if p["gender"] != view["localDating"]["people"][local]["gender"])
                with self.assertRaises(ActionError):
                    act("invite-date", candidate="foreign-human-id")
                # Choose the agreeing branch for this test only; the live
                # provider decides probabilistically and honors its reply delay.
                with patch("villagelife.protocol.original_client.relationships.randbelow", return_value=0):
                    result = act("invite-date", candidate=guest["id"])
                    again = act("invite-date", candidate=guest["id"])
                offer, = result["localDating"]["dates"]
                self.assertEqual(again["localDating"]["dates"], [offer])
                self.assertEqual(offer["status"], "Waiting")
                with self.assertRaises(ActionError):
                    act("accept-date", offer=offer["id"])
            with patch("time.time", return_value=offer["readyAt"]):
                self.assertEqual(act("check-date-replies")["localDating"]["dates"][0]["status"], "Reply received")
                dated = act("accept-date", offer=offer["id"])
                self.assertEqual(dated["localDating"]["people"][local]["partner"], guest["name"])
                with self.assertRaises(ActionError):
                    act("propose")
            delay = max(browser.game.dating.setting("marriage_want_delay"),
                        int(browser.game.world.global_values.get("WantIntervalRelationship", 28800)))
            with patch("time.time", return_value=offer["readyAt"] + delay + 1):
                available = act("check-wishes", group="relationship")
                self.assertTrue(available["localDating"]["people"][local]["canPropose"])
                wedding, = act("propose")["localDating"]["weddings"]
                with self.assertRaises(ActionError):
                    act("prepare-wedding", wedding=wedding["id"])
            with patch("time.time", return_value=wedding["readyAt"]):
                browser = BrowserVillage(assets, path, read_key(path))
                prepared = act("prepare-wedding", wedding=wedding["id"])
                self.assertEqual(prepared["localDating"]["weddings"][0]["status"], "prepared")
                complete = act("complete-wedding", wedding=wedding["id"])
                self.assertIn({"relation": "Spouse", "name": guest["name"]}, complete["families"][local]["relations"])
                moved = [row for row in complete["entities"] if row["id"] == guest["id"]]
                self.assertEqual(len(moved), 1)
                repeated = act("complete-wedding", wedding=wedding["id"])
                self.assertEqual(len(complete["families"]), len(repeated["families"]))
