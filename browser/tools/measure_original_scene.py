"""Count native art bindings, not whole-game or screenshot accuracy."""
import argparse
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from original_browser.assets import OriginalAssets
from original_fixture import woodland_fixture


def measure(assets):
    with TemporaryDirectory(prefix="village-scene-coverage-") as directory:
        browser = woodland_fixture(OriginalAssets(assets), Path(directory) / "play")
        normal = browser.normal()
        all_objects = [obj for obj in normal["world"]["entities"]
                       if browser.game.world._area(obj) == normal["areaId"]]
        view = browser.snapshot()
        shown, images = set(), set()
        for obj in view["entities"]:
            poses = obj.get("sprites", [])
            if obj.get("avatar"):
                clip = browser.avatars.load(obj["avatar"])
                if clip["frames"] and all(clip["frames"]):
                    poses = clip["images"]
            if poses:
                shown.add(obj["id"])
                images.update(pose["id"] for pose in poses)
        for token in images:
            _, pose = browser.sprites.registered[token]
            if len(browser.sprites.rgba(token)) != pose.width * pose.height * 4:
                raise ValueError("An original frame did not decode at its declared size.")
        omitted = Counter(row["templateType"] for row in all_objects if row.get("id") not in shown)
        if sum(omitted.values()) + len(shown) != len(all_objects):
            raise ValueError("Scene projection did not preserve distinct authored entity IDs.")
        return {
            "scope": "all saved entity records in an explicitly seeded Woodland test fixture",
            "total": len(all_objects), "boundToOriginalArt": len(shown),
            "decodedUniqueImages": len(images), "unmappedByType": dict(sorted(omitted.items())),
            "limitation": "A matched frame is not proof of correct visibility, scale, facing, timing or game rules.",
            "wholeGameAccuracy": None,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", required=True, type=Path)
    print(json.dumps(measure(parser.parse_args().assets.resolve(strict=True)), indent=2))
