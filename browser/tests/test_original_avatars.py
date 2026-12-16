import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from original_browser.avatar_format import IDENTITY, compose, layer
from original_browser.assets import OriginalAssets
from original_browser.sprites import SpriteFormatError
from original_fixture import woodland_fixture


class AnimationFormat(unittest.TestCase):
    def test_packed_transforms_references_and_opacity(self):
        desc = layer(struct.pack("<HBbbB", 0x104, 0x01, -8, 3, 91))
        self.assertEqual((desc.kind, desc.index, desc.opacity), ("clip", 4, 91))
        self.assertEqual(desc.transform, (1, 0, 0, 1, -2, .75))
        self.assertEqual(layer(struct.pack("<H", 0x840b)).index, 11)
        self.assertEqual(layer(struct.pack("<H", 0x8002)).kind, "prop")
        # A quarter turn and a mirrored, half-scale layer translated by -3, 5.
        part = layer(struct.pack("<HBhhB", 0x402, 0xCE, -12, 20, 64) + (32768).to_bytes(3, "little"))
        for actual, expected in zip(part.transform, (0, .5, .5, 0, -3, 5)):
            self.assertAlmostEqual(actual, expected)
        self.assertEqual(compose((1, 0, 0, 1, 2, 1), desc.transform), (1, 0, 0, 1, 0, 1.75))
        with self.assertRaisesRegex(SpriteFormatError, "Truncated"):
            layer(b"\x01\x04\x10\0\0")

    def test_expanded_layer_matrix(self):
        reference = struct.pack("<HhhhBB6f", 0xffff, -1, 1, -1, 171, 4, *IDENTITY)
        part = layer(reference)
        self.assertEqual((part.kind, part.index, part.opacity, part.frame, part.transform),
                         ("prop", 1, 171, 4, IDENTITY))


@unittest.skipUnless(os.environ.get("VL_TEST_ORIGINAL_ASSETS"), "Original expansion not configured")
class AnimationIntegration(unittest.TestCase):
    def test_saved_outfits_animate_and_worker_uses_the_authored_task_clip(self):
        assets = OriginalAssets(Path(os.environ["VL_TEST_ORIGINAL_ASSETS"]))
        with TemporaryDirectory() as name:
            browser = woodland_fixture(assets, Path(name) / "play")
            view = browser.snapshot()
            actors = [row for row in view["entities"] if row["kind"] == "villager_type"]
            self.assertEqual(len(actors), 6)
            for actor in actors:
                clip = browser.avatars.load(actor["avatar"])
                self.assertRegex(clip["clip"], r"^idle[1-3]_(90|180)$")
                self.assertGreater(len(clip["frames"]), 1)
                self.assertNotEqual(clip["frames"][0], clip["frames"][1])
                parts = [browser.sprites.registered[item["id"]][0] for item in clip["images"]]
                self.assertTrue(any("avatar_types__" in item for item in parts))
                self.assertTrue(any("avatar_props__" in item for item in parts))
            bush = next(row for row in view["entities"] if row["name"] == "Strawberry Bush")
            worker = next(row for row in actors if row["canWork"])
            started = browser.act({"action": "gather", "source": bush["id"], "villager": worker["id"],
                                   "requestId": str(uuid4())})
            actor = next(row for row in started["entities"] if row["id"] == worker["id"])
            pose = actor["workPose"]
            self.assertEqual((pose["x"], pose["y"]), (bush["x"] + 75, bush["y"] + 25))
            self.assertEqual(pose["until"], started["work"][0]["ends"])
            self.assertEqual(browser.avatars.load(pose["avatar"])["clip"], "gather_180")
