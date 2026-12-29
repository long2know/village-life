import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from villagelife.protocol.original_client.family import BIRTH_COOLDOWN_SECONDS

from original_browser.assets import OriginalAssets
from original_browser.game import ActionError, BrowserVillage
from original_browser.saves import read_key
from original_fixture import woodland_fixture


@unittest.skipUnless(os.environ.get("VL_TEST_ORIGINAL_ASSETS"), "Original expansion not configured")
class FamilyTests(unittest.TestCase):
    def test_ineligible_couple_then_natural_pregnancy_and_persisted_birth(self):
        assets = OriginalAssets(Path(os.environ["VL_TEST_ORIGINAL_ASSETS"]))
        with TemporaryDirectory() as name:
            path = Path(name) / "play"
            browser = woodland_fixture(assets, path)
            world = browser.normal()
            mother, father = (next(p for p in world["world"]["entities"] if p.get("refId") == ref)["id"]
                              for ref in ("jill", "steve"))
            home = next(e for e in world["world"]["entities"] if e.get("templateType") == "shelter"
                        and len(e.get("beds", [])) >= 2)
            original_population = len(browser.snapshot()["families"])

            def act(verb, **fields):
                return browser.act({"action": verb, "requestId": str(uuid4()), **fields})

            # The starter twins count as the village's most recent birth.
            at = world["lastVillageBirthAt"] + BIRTH_COOLDOWN_SECONDS
            with patch("time.time", return_value=at - 1):
                for person, bed in zip((father, mother), home["beds"]):
                    act("assign-bed", villager=person, home=home["id"], bed=bed["id"])
                locked = act("check-wishes", group="family")["families"]
                for person in (father, mother):
                    self.assertFalse(locked[person]["canTry"])
                    self.assertFalse(locked[person]["awaitingWish"])
                with self.assertRaisesRegex(ActionError, "saved baby wish"):
                    act("try-family", villager=mother)
            with patch("time.time", return_value=at):
                slot = {"villager": mother, "home": home["id"], "bed": home["beds"][1]["id"]}
                act("empty-bed", **slot)
                self.assertFalse(act("check-wishes", group="family")["families"][mother]["canTry"])
                waiting = act("assign-bed", **slot)["families"]
                for person in (father, mother):
                    self.assertTrue(waiting[person]["awaitingWish"])
            for attempt in range(browser.game.family.setting("retriesBeforePregnancySuccess")):
                with patch("time.time", return_value=at):
                    ready = act("check-wishes", group="family")["families"]
                    for person in (father, mother):
                        self.assertTrue(ready[person]["canTry"])
                    result = act("try-family", villager=father if attempt == 0 else mother)
                    record = browser.normal()["pregnancies"][mother]
                for person in (father, mother):
                    self.assertFalse(result["families"][person]["canTry"])
                    self.assertFalse(result["families"][person]["awaitingWish"])
                self.assertIsNone(result["families"][father]["readyAt"])
                if record["status"] == "pregnant":
                    self.assertEqual(result["actionNotice"], "Pregnancy started.")
                    break
                self.assertIn("No pregnancy", result["actionNotice"])
                retry = record["attemptedAt"] + browser.game.family.setting("pregnancySkipRetryDuration")
                for person in (father, mother):
                    self.assertEqual(result["families"][person]["retryAt"], retry)
                at = max(retry, at + browser.game.family.setting("waitDurationAfterLastChildWantGen")) + 1
            else:
                self.fail("The original guaranteed-attempt boundary was not reached")
            due = result["families"][mother]["readyAt"]
            with patch("time.time", return_value=due - 1):
                with self.assertRaisesRegex(ActionError, "not ready"):
                    act("birth", villager=mother)
            with patch("time.time", return_value=due):
                browser = BrowserVillage(assets, path, read_key(path))
                planned = len(browser.normal()["pregnancies"][mother]["children"])
                before = browser.normal()["inventory"]["323"]
                result = act("birth", villager=mother)
                self.assertEqual(len(result["families"]), original_population + planned)
                self.assertIsNone(result["families"][mother]["readyAt"])
                self.assertEqual(browser.normal()["inventory"]["323"], before)
                self.assertEqual(len(act("birth", villager=mother)["families"]), original_population + planned)
