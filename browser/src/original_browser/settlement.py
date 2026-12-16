"""Unlock, visit and move between settlements through the revival server."""
from .errors import ActionError


def snapshot(browser, world):
    rules = browser.game.areas
    maximum = int(world["user"].get("maxAreaId", 1))
    targets = [{"id": area, "name": browser.defs.item("area", area)["name"]}
               for area in sorted(rules.MATERIAL_MARKERS) if area <= maximum and area != world["areaId"]]
    unlock = None
    if maximum in rules.MATERIAL_MARKERS:
        next_id = int(browser.defs.item("area", maximum)["nextAreaId"])
        if next_id in rules.MATERIAL_MARKERS and next_id == maximum + 1:
            definition = browser.defs.item("material_type", rules.MATERIAL_MARKERS[next_id])
            unlock = {"id": next_id, "name": browser.defs.item("area", next_id)["name"],
                      "level": int(definition["unlockLevel"])}
    return {"targets": targets, "unlock": unlock}


def apply(browser, world, data, request):
    area = data.get("area")
    if type(area) is not int:
        raise ActionError("Choose an original area.")
    eligible = snapshot(browser, world)
    if data["action"] == "unlock-next-area":
        if not eligible["unlock"] or area != eligible["unlock"]["id"]:
            raise ActionError("Only the next supported village can be unlocked.")
        browser.rpc("ClientUserService/UnlockArea", {"areaId": area}, request)
        return "The revival server unlocked the next village."
    if not any(target["id"] == area for target in eligible["targets"]):
        raise ActionError("Choose a different, already unlocked village.")
    if data["action"] == "visit-area":
        browser.rpc("ClientStartupService/GetAreaContent", {"areaId": area}, request)
        return "Visiting the selected village. No villagers were moved."
    actor = data.get("villager")
    if not isinstance(actor, str) or not any(e.get("templateType") == "villager_type" and e["id"] == actor
            and browser.game.world._area(e) == world["areaId"] for e in world["world"]["entities"]):
        raise ActionError("Select a villager from the active area.")
    browser.rpc("ClientVillagerService/MoveVillagers", {"areaId": area, "villagerIds": [actor]}, request)
    return "The villager moved; their old bed is now free."
