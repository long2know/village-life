"""Project only members of this save; an NPC relationship is not a network player."""
from villagelife.protocol.original_client.relationships import partner

from .errors import ActionError


_RELATIONS = {0: "Parent", 1: "Child", 2: "Spouse", 3: "Sibling", 4: "Dating"}


def snapshot(browser, world, now):
    roster = {p["id"]: p for p in world["world"]["entities"] if p.get("templateType") == "villager_type"}
    wishes = {w["VillagerStringID"] for w in world.get("wants", [])
              if w["wantableCategoryType"] == 5 and w["MaterialID"] == 343}
    pregnancies = world.get("pregnancies", {})
    result = {}
    for ident, person in roster.items():
        if browser.game.world._area(person) != world["areaId"]:
            continue
        connections = []
        for relation in person.get("relations", []):
            relative = roster.get(relation.get("villagerId"))
            if relative and relation.get("type") in _RELATIONS:
                connections.append({"relation": _RELATIONS[relation["type"]], "name": relative.get("name", "")})
        # Either spouse can retry, but only the mother owns the saved birth.
        record = pregnancies.get(ident, {})
        attempt = record or pregnancies.get(partner(person, 2), {})
        retry = browser.game.family.retry_remaining(attempt, now)
        eligible = not retry and browser.game.family.eligible(world, person, now)
        result[ident] = {
            "relations": connections,
            "canTry": ident in wishes and eligible,
            "readyAt": record["readyAt"] if record.get("status") == "pregnant" else None,
            "retryAt": now + retry if retry else None,
            "awaitingWish": ident not in wishes and eligible,
        }
    return result


def apply(browser, world, command, request):
    ident = command.get("villager")
    if not isinstance(ident, str) or not any(p.get("templateType") == "villager_type" and p["id"] == ident
            and browser.game.world._area(p) == world["areaId"] for p in world["world"]["entities"]):
        raise ActionError("Choose a villager in the active village.")
    if command["action"] == "try-family":
        if not any(w["VillagerStringID"] == ident and w["wantableCategoryType"] == 5 and w["MaterialID"] == 343
                   for w in world.get("wants", [])):
            raise ActionError("This villager does not currently have a saved baby wish.", 409)
        response = browser.rpc("ClientVillager/CanConcievePregnancy", {"villagerId": ident}, request)
        conceived = response["result"]["PregnancyInfo"]["pregnant"]
        return "Pregnancy started." if conceived else "No pregnancy this time. The original retry timer is saved."
    response = browser.rpc("ClientVillager/Birth", {"VillagerStringID": ident}, request)
    return f"Newborns in this birth: {len(response['result']['villagers'])}. Your play copy is saved."
