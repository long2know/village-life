import hashlib
import os
from pathlib import Path
import struct
import unittest
import zlib

from original_browser.assets import OriginalAssets
from original_browser.environment import river_rgba
from original_browser.sprites import SceneSprites, SpriteFormatError, decode_frame, read_directory


def fixture():
    frames = b"\x00\x01\x01\x00\x00\xff\x80\x00"
    palette = bytes.fromhex("00000000 98664400")
    packed = zlib.compress(frames) + b"\0"
    n = 2
    names = 8 + n * 48 + n * 20
    base = names + 128 * n
    records = struct.pack("<I I", names - 4, n)
    for mode, colors, ref, pos in [(2, 2, 65535, base), (0, 0, 0, base + len(palette + packed))]:
        records += struct.pack("<BB7Hff6I", mode, 0, colors, ref, 0, 1, 1, 2, 2,
                               -1.5, -2.0, pos, 0, 0, 0, 0, 0)
    for start, stop in [(len(palette), len(palette + packed)), (0, 0)]:
        records += struct.pack("<IIIHHhh", 0, start, stop, 2, 2, 0, 0)
    records += b"world_0".ljust(128, b"\0") + b"world_270".ljust(128, b"\0")
    return records, palette, packed


class Sprites(unittest.TestCase):
    def test_world_pose_alias_palette_and_alpha(self):
        index, palette, packed = fixture()
        poses = read_directory(index, len(index + palette + packed))
        pose = poses[b"world_270"]
        self.assertEqual(pose, poses[b"world_0"])
        self.assertEqual((pose.dx, pose.dy), (-1.5, -2.0))
        self.assertEqual(decode_frame(pose, palette, packed),
                         bytes.fromhex("00000000 986644ff 98664480 00000000"))
        with self.assertRaisesRegex(SpriteFormatError, "padding"):
            decode_frame(pose, palette, packed[:-1] + b"X")

    def test_rejects_bad_reference_and_out_of_member_frame(self):
        index, palette, packed = fixture()
        end = len(index + palette + packed)
        with self.assertRaisesRegex(SpriteFormatError, "bounds"):
            read_directory(index, end - 1)
        cycle = bytearray(index)
        struct.pack_into("<H", cycle, 8 + 48 + 4, 1)
        with self.assertRaisesRegex(SpriteFormatError, "Circular"):
            read_directory(cycle, end)

    @unittest.skipUnless(os.environ.get("VL_TEST_ORIGINAL_ASSETS"), "Original expansion not configured")
    def test_decoded_original_strawberry_world_pose(self):
        sprites = SceneSprites(OriginalAssets(Path(os.environ["VL_TEST_ORIGINAL_ASSETS"])))
        template = {"assets": "assets/graphics/environment/resource_sources/strawberry_source.swf"}
        pose, = sprites.placements("material_source", template, 0)
        self.assertEqual((pose["w"], pose["h"], pose["x"], pose["y"]), (155, 83, -95.1875, -50.5))
        self.assertEqual(hashlib.sha256(sprites.rgba(pose["id"])).hexdigest(),
                         "02a32f68c79b5dbbe23ac5a2e884156b4b555a13ddb6bfec040b311afe3046a9")
        self.assertEqual(sprites.placements("material_source", template, 270), [pose])

    @unittest.skipUnless(os.environ.get("VL_TEST_ORIGINAL_ASSETS"), "Original expansion not configured")
    def test_authored_river_and_material_icon_are_not_placeholders(self):
        assets = OriginalAssets(Path(os.environ["VL_TEST_ORIGINAL_ASSETS"]))
        self.assertEqual(hashlib.sha256(river_rgba(assets)).hexdigest(),
                         "0e50fbe62d1e5ceaf8b42754370a6700ebaa05df186f0273c2e116ab0137c245")
        sprites = SceneSprites(assets)
        icon, = sprites.placements("inventory",
                                   {"library": "assets/graphics/environment/resource_types/coins.swf"}, 0)
        self.assertEqual((icon["w"], icon["h"]), (55, 57))
        rgba = sprites.rgba(icon["id"])
        self.assertIn(0, rgba[3::4])
        self.assertIn(255, rgba[3::4])
