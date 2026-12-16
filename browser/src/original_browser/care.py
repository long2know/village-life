"""Use the revival's saved wants, consumption receipts and shrine rules."""
from .errors import ActionError


_WISHES = {"food": "ClientWant/GenerateFoodWants", "water": "ClientWant/GenerateWaterWants",
           "shelter": "ClientWant/GenerateShelterWants", "family": "ClientWant/GenerateChildWants",
           "relationship": "ClientWant/GenerateRelationshipWants", "warmth": "ClientWant/GenerateFireWants"}
_CATEGORIES = {1: "Water", 2: "Food", 3: "Fun", 4: "Warmth", 5: "Family", 6: "Shelter", 8: "Activity"}


def snapshot(browser, world):
    area = world["areaId"]
    people = {actor["id"] for actor in world["world"]["entities"]
              if actor.get("templateType") == "villager_type" and browser.game.world._area(actor) == area}
    wishes = []
    for row in world.get("wants", []):
        if row.get("VillagerStringID") not in people:
            continue
        category, material = row["wantableCategoryType"], row["MaterialID"]
        wishes.append({"id": row["WantId"], "villager": row["VillagerStringID"], "material": material,
                       "name": browser._title("material_type", material), "category": _CATEGORIES.get(category, "Wish"),
                       "canServe": category in (1, 2), "stock": world["inventory"].get(str(material), 0)})
    level = int(world["user"]["userLevelID"])
    levels = browser.defs.matching("user_level", "levelNumber", level)
    if len(levels) != 1:
        raise ValueError("No unique original definition for the current village level.")
    quests = []
    for quest in world.get("quests", []):
        kind = browser.defs.item("quest_type", quest["questTypeId"])
        target_type, target_id = kind["targetObjectType"], quest["objectId"]
        quests.append({"id": quest["id"], "name": kind["name"], "amount": quest["amount"],
                       "target": browser._title(target_type, target_id)})
    fires = []
    for obj in world["world"]["entities"]:
        if obj.get("templateType") != "fire_type" or browser.game.world._area(obj) != area:
            continue
        definition = browser.defs.item("fire_type", obj["templateId"])
        rows = browser.defs.matching("fire_task", "fireType", obj["templateId"])
        if len(rows) != 1:
            continue
        task = browser.defs.item("task", rows[0]["taskId"])
        costs = [{"name": browser._title("material_type", r["materialType"]), "need": float(r["quantity"]),
                  "use": float(r["quantityUsed"]), "have": world["inventory"].get(r["materialType"], 0)}
                 for r in browser.defs.matching("requirement_set_item", "requirementSet", task["requirementSet"])
                 if float(r["quantity"]) or float(r["quantityUsed"])]
        fires.append({"id": obj["id"], "name": definition["name"], "requirements": costs,
                      "ends": obj.get("endsAt", 0) if obj.get("isBurning") else 0,
                      "burnSeconds": int(rows[0]["burnDuration"]), "refuelCost": int(definition["oilQuantity"]),
                      "refuelMaterial": browser._title("material_type", 8), "refuelStock": world["inventory"].get("8", 0)})
    return {"wishes": wishes, "quests": quests, "fires": fires, "shrineXp": world["user"].get("xp", 0),
            "nextXp": int(levels[0]["experienceRequired"]),
            "hasNextLevel": bool(browser.defs.matching("user_level", "levelNumber", level + 1))}


def apply(browser, world, command, request):
    action = command["action"]
    if action == "check-wishes":
        group = command.get("group")
        if not isinstance(group, str) or group not in _WISHES:
            raise ActionError("Choose a supported wish category.")
        browser.rpc(_WISHES[group], {}, request)
    elif action == "serve-wish":
        ident, material, actor = command.get("wish"), command.get("material"), command.get("villager")
        if type(ident) is not int or type(material) is not int or not isinstance(actor, str):
            raise ActionError("Choose a saved food or water wish.")
        saved = next((w for w in world.get("wants", []) if w["WantId"] == ident), None)
        if saved is None:
            prior = world.get("consumptionReceipts", {}).get(str(ident))
            if not prior or prior.get("villagerId") != actor or prior.get("materialId") != material:
                raise ActionError("That wish is no longer active.", 409)
        elif (saved["VillagerStringID"] != actor or saved["MaterialID"] != material
              or saved["wantableCategoryType"] not in (1, 2)):
            raise ActionError("The chosen material or villager does not match the saved wish.")
        browser.rpc("ClientVillager/Consume", {"WantID": ident, "VillagerStringID": actor, "MaterialTypeID": material}, request)
    elif action == "collect-happiness":
        actor = command.get("villager")
        if not isinstance(actor, str) or not 1 <= len(actor) <= 256:
            raise ActionError("Choose a villager.")
        browser.rpc("ClientVillager/ReleaseXp", {"VillagerStringID": actor}, request)
    elif action == "shrine-level":
        # A browser level claim never spends gems in lieu of earned XP.
        browser.rpc("ClientUser/IncreaseLevel", {"IsPaid": "false"}, request)
    elif action in {"light-fire", "refuel-fire"}:
        fire = command.get("fire")
        if not isinstance(fire, str) or not 1 <= len(fire) <= 256:
            raise ActionError("Choose a fire site in the active village.")
        if action == "light-fire":
            actor = command.get("villager")
            if not isinstance(actor, str) or not 1 <= len(actor) <= 256:
                raise ActionError("Choose a villager.")
            browser.rpc("ClientUserFireService/StartFire", {"userFireId": fire, "villagerId": actor}, request)
        else:
            browser.rpc("ClientUserFireService/OilFire", {"userFireId": fire}, request)
    elif action == "finish-quest":
        ident = command.get("quest")
        if not isinstance(ident, str) or not any(q["id"] == ident for q in world.get("quests", [])):
            raise ActionError("Choose an active saved quest.")
        browser.rpc("ClientQuestService/CompleteQuest", {"userQuestId": ident}, request)
    else:
        raise ActionError("Unknown care action.")
