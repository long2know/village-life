"""Paginated original non-seasonal learning catalogue; no premium skips."""
from functools import cached_property

from .errors import ActionError


class Learning:
    def __init__(self, definitions):
        self.defs = definitions

    @cached_property
    def catalog(self):
        return {int(row["id"]): row for row in self.defs.rows("material_type")
                if int(row["id"]) > 0 and int(row["learnDurationSec"]) > 0 and int(row["seasonal"]) == 0}

    def menu(self, game, world, query):
        if not isinstance(query, dict):
            raise ActionError("Expected a material search.")
        name, offset = query.get("query", ""), query.get("offset", 0)
        if not isinstance(name, str) or len(name) > 80 or type(offset) is not int or not 0 <= offset < 10000:
            raise ActionError("Invalid material search or page.")
        learning = world.get("materialLearning", {})
        area, level = world["areaId"], int(world["user"]["userLevelID"])
        milestones = game.materials.milestones(world)
        rows = [r for r in self.catalog.values() if name.casefold() in r["name"].casefold()
                and (int(r["area"]) <= area or r["id"] in learning)]
        rows.sort(key=lambda r: (learning.get(r["id"], {}).get("status") != "learning", int(r["unlockLevel"]),
                                 int(r["learnDurationSec"]), int(r["id"])))
        page = []
        size = 24
        for r in rows[offset:offset + size]:
            key = r["id"]
            state = learning.get(key, {})
            ends = state["startedAt"] + state["duration"] if state.get("status") == "learning" else None
            blocked = ""
            if game.materials.is_unlocked(world, key, r, milestones):
                blocked = "Already learned"
            elif ends is None:
                if int(r["unlockLevel"]) > level:
                    blocked = f"Requires village level {r['unlockLevel']}"
                elif int(r["parentID"]) > 0:
                    parent = self.defs.item("material_type", r["parentID"])
                    if not game.materials.is_unlocked(world, parent["id"], parent, milestones):
                        blocked = f"Learn {parent['name']} first"
            page.append({"id": int(key), "name": r["name"], "seconds": int(r["learnDurationSec"]),
                         "ends": ends, "blocked": blocked})
        return {"materials": page, "count": len(rows), "offset": offset, "pageSize": size}

    def apply(self, browser, command, request):
        ident = command.get("material")
        if type(ident) is not int or ident not in self.catalog:
            raise ActionError("Choose an original non-seasonal material that requires learning.")
        service = {"learn": "ClientMaterialService/StartLearningMaterial",
                   "finish-learning": "ClientMaterialService/CompleteLearningMaterial"}[command["action"]]
        browser.rpc(service, {"materialTypeId": ident}, request)
