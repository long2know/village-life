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
class CareTests(unittest.TestCase):
    def setUp(self):
        state = TemporaryDirectory()
        self.addCleanup(state.cleanup)
        assets = OriginalAssets(Path(os.environ["VL_TEST_ORIGINAL_ASSETS"]))
        self.game = woodland_fixture(assets, Path(state.name) / "play")

    def act(self, action, **fields):
        return self.game.act({"action": action, "requestId": str(uuid4()), **fields})

    def test_matching_food_wish_debit_replay_and_shrine_transfer(self):
        view = self.act("check-wishes", group="food")
        foods = [w for w in view["care"]["wishes"] if w["category"] == "Food"]
        missing = next(w for w in foods if w["stock"] < 1)
        with self.assertRaisesRegex(ActionError, "Not enough material"):
            self.act("serve-wish", villager=missing["villager"], wish=missing["id"], material=missing["material"])
        self.assertEqual(self.game.snapshot()["inventory"], view["inventory"])

        wish = next(w for w in foods if w["stock"] >= 1)
        person = next(e for e in view["entities"] if e["id"] == wish["villager"])
        material = self.game.defs.item("material_type", wish["material"])
        stock = next(r["amount"] for r in view["inventory"] if r["id"] == str(wish["material"]))
        self.assertEqual((wish["name"], wish["stock"], wish["canServe"]), (material["name"], stock, True))
        arguments = {"villager": person["id"], "wish": wish["id"], "material": wish["material"]}
        with self.assertRaisesRegex(ActionError, "does not match"):
            self.act("serve-wish", **{**arguments, "material": missing["material"]})
        fed = self.act("serve-wish", **arguments)
        self.assertNotIn(wish["id"], [w["id"] for w in fed["care"]["wishes"]])
        self.assertIn(missing, fed["care"]["wishes"])
        remaining = next((r["amount"] for r in fed["inventory"] if r["id"] == str(wish["material"])), 0)
        self.assertEqual(remaining, stock - 1)
        self.assertEqual(self.act("serve-wish", **arguments)["inventory"], fed["inventory"])
        happy = next(e["happiness"] for e in fed["entities"] if e["id"] == person["id"])
        self.assertEqual(happy, person["happiness"] + float(material["xpRewardPerUnitConsumed"]))
        claimed = self.act("collect-happiness", villager=person["id"])
        self.assertEqual(claimed["care"]["shrineXp"], view["care"]["shrineXp"] + happy)
        self.assertEqual(next(e["happiness"] for e in claimed["entities"] if e["id"] == person["id"]), 0)
        self.assertEqual(self.act("collect-happiness", villager=person["id"])["care"]["shrineXp"],
                         claimed["care"]["shrineXp"])

    def test_level_cannot_spend_premium_currency_or_claim_another_quest(self):
        initial = self.game.snapshot()
        with self.assertRaisesRegex(ActionError, "Not enough shrine XP"):
            self.act("shrine-level", IsPaid=True)
        with self.assertRaisesRegex(ActionError, "active saved quest"):
            self.act("finish-quest", quest="not-an-active-quest")
        self.assertEqual(self.game.snapshot()["level"], initial["level"])
        self.assertEqual(self.game.snapshot()["inventory"], initial["inventory"])
        with self.assertRaises(ActionError):
            self.act("check-wishes", group="anything-else")

    def test_saved_beds_check_occupant_and_only_pay_earned_household_happiness(self):
        view = self.game.snapshot()
        home = next(h for h in view["homes"] if any(not b["occupant"] for b in h["beds"]))
        bed = next(b for b in home["beds"] if not b["occupant"])
        first, second = [p["id"] for p in view["entities"] if p.get("canWork")][:2]
        slot = {"home": home["id"], "bed": bed["id"]}
        with self.assertRaisesRegex(ActionError, "saved bed"):
            self.act("assign-bed", **{**slot, "bed": str(bed["slot"])}, villager=first)
        occupied = self.act("assign-bed", **slot, villager=first)
        saved = next(h for h in occupied["homes"] if h["id"] == home["id"])
        self.assertEqual(next(b["occupant"] for b in saved["beds"] if b["id"] == bed["id"]), first)
        with self.assertRaisesRegex(ActionError, "occupied"):
            self.act("assign-bed", **slot, villager=second)
        with self.assertRaisesRegex(ActionError, "occupant.*changed"):
            self.act("empty-bed", **slot, villager=second)
        with patch("time.time", return_value=saved["readyAt"] - 1):
            with self.assertRaisesRegex(ActionError, "not ready"):
                self.act("claim-shelter-happiness", home=home["id"])
        with patch("time.time", return_value=saved["readyAt"]):
            obj = next(e for e in self.game.normal()["world"]["entities"] if e["id"] == home["id"])
            reward = int(self.game.defs.item("shelter", obj["templateId"])["happinessReward"])
            claimed = self.act("claim-shelter-happiness", home=home["id"])
            self.assertEqual(claimed["care"]["shrineXp"], occupied["care"]["shrineXp"] + reward)
            emptied = self.act("empty-bed", **slot, villager=first)
            self.assertIsNone(next(h for h in emptied["homes"] if h["id"] == home["id"])["readyAt"])
            self.assertFalse(any(b["occupant"] == first for h in emptied["homes"] for b in h["beds"]))

    def test_fire_uses_required_resources_and_satisfies_current_area_warmth(self):
        view = self.act("check-wishes", group="warmth")
        fire, = view["care"]["fires"]
        worker = next(e["id"] for e in view["entities"] if e.get("canWork"))
        pine = next(e["id"] for e in view["entities"] if e["name"] == "Pine Tree")
        args = {"fire": fire["id"], "villager": worker}
        with self.assertRaisesRegex(ActionError, "Missing fire material"):
            self.act("light-fire", **args)
        with self.assertRaisesRegex(ActionError, "Light this fire"):
            self.act("refuel-fire", **args)
        job, = self.act("gather", source=pine, villager=worker)["work"]
        with patch("time.time", return_value=job["ends"]):
            stocked = self.act("harvest", job=job["id"])
            lit = self.act("light-fire", **args)
            before = {r["id"]: r["amount"] for r in stocked["inventory"]}
            after = {r["id"]: r["amount"] for r in lit["inventory"]}
            self.assertEqual((before["72"] - after["72"], before["87"] - after["87"]), (10, 2))
            self.assertFalse(any(w["category"] == "Warmth" for w in lit["care"]["wishes"]))
            self.assertEqual(lit["care"]["fires"][0]["ends"], lit["clock"] + 1800)
            self.assertTrue(next(e for e in lit["entities"] if e["id"] == fire["id"])["sprites"])
            self.assertEqual(self.act("light-fire", **args)["inventory"], lit["inventory"])
