"""Use the beds that actually exist in the working save, not the shelter's apparent size."""
from villagelife.protocol.original_client.habitats import SHELTER_INTERVAL

from .errors import ActionError


def _homes(browser, world):
    return (e for e in world["world"]["entities"] if e.get("templateType") == "shelter" and e.get("beds")
            and browser.game.world._area(e) == world["areaId"])


def snapshot(browser, world):
    homes = []
    for home in _homes(browser, world):
        beds = [{"id": b["id"], "slot": b.get("shelterSlotID"), "occupant": b.get("villagerId") or None}
                for b in home["beds"]]
        start = home.get("happinessCollectedAt", 0)
        homes.append({"id": home["id"], "name": browser._title("shelter", home["templateId"]), "beds": beds,
                      "readyAt": start + SHELTER_INTERVAL if start and any(b["occupant"] for b in beds) else None})
    return homes


def apply(browser, world, data, request):
    home = next((h for h in _homes(browser, world) if h["id"] == data.get("home")), None)
    if not home:
        raise ActionError("Choose a shelter with saved beds in the active village.")
    action = data["action"]
    if action in {"start-shelter-timer", "claim-shelter-happiness"}:
        if not any(b.get("villagerId") for b in home["beds"]):
            raise ActionError("The shelter has no occupants.")
        if action == "start-shelter-timer":
            browser.rpc("ClientUserShelterService/ResetHappinessTimer", {"userShelterId": home["id"]}, request)
        else:
            if not home.get("happinessCollectedAt"):
                raise ActionError("Start this shelter's happiness timer before collecting.")
            browser.rpc("ClientUserShelterService/CollectShelterHappiness", {"userShelterId": home["id"]}, request)
        return
    bed = next((b for b in home["beds"] if b["id"] == data.get("bed")), None)
    if not bed:
        raise ActionError("Choose a saved bed in this shelter.")
    actor = data.get("villager")
    if not isinstance(actor, str) or not 1 <= len(actor) <= 256:
        raise ActionError("Choose a resident.")
    if action == "assign-bed":
        browser.rpc("ClientUserShelterService/AssignBedToVillager", {"shelterBedId": bed["id"], "villagerId": actor}, request)
    elif action == "empty-bed":
        if bed.get("villagerId") and bed["villagerId"] != actor:
            raise ActionError("The occupant of that bed has changed. Reopen the village before emptying it.", 409)
        browser.rpc("ClientUserShelterService/EmptyBed", {"shelterBedId": bed["id"]}, request)
    else:
        raise ActionError("Unknown shelter action.")
