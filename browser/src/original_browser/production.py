"""Offer authored work at sites the player actually has in the current area."""
from functools import lru_cache

from .errors import ActionError


_STATIONS = {
    "workshop": ("1", "ClientTaskService/StartCraftingTask", "userMaterialSourceId"),
    "building_task": ("2", "ClientTaskService/StartBuildingTask", None),
    "farming_plot": ("4", "ClientTaskService/StartFarmingTask", "userFarmPlotId"),
    "fishing_boat": ("8", "ClientTaskService/StartFishingTask", "userFishingBoatId"),
    "HuntingSledType": ("9", "ClientTaskService/StartHuntingTask", "userHuntingSledId"),
}
_EQUIPMENT = {
    "farming_plot": ("farming_task", None),
    "fishing_boat": ("fishing_task", "fishingLocationPosition"),
    "HuntingSledType": ("HuntingTask", "huntingLocationPosition"),
}
_PAGE = 24


class SelectionError(ActionError):
    """The browser selected an invalid site, recipe, or page."""


class Production:
    def __init__(self, definitions):
        self.defs = definitions
        self.tasks = lru_cache(maxsize=256)(self._tasks)

    def _tasks(self, kind, template):
        """Only these source-defined tasks may be dispatched at this particular site."""
        family = _STATIONS[kind][0]
        if kind == "building_task":
            task = self.defs.item("task", self.defs.item(kind, template)["taskId"])
            return {int(task["id"]): task} if task["taskType"] == family else {}
        if kind == "workshop":
            tables = self.defs.item("workshop", template)["tableIDs"].split(",")
            return {int(task["id"]): task for task in self.defs.rows("task")
                    if task["taskType"] == family and task["workAreaType"] in tables}
        table, _ = _EQUIPMENT[kind]
        references = {row["taskId"] for row in self.defs.rows(table)}
        return {int(task["id"]): task for task in self.defs.rows("task")
                if task["taskType"] == family and task["id"] in references}

    def _stations(self, world):
        for obj in world["world"]["entities"]:
            kind = obj.get("templateType")
            pos = obj.get("position")
            if (kind not in _STATIONS or not isinstance(pos, dict) or pos.get("areaId") != world["areaId"]
                    or not isinstance(obj.get("id"), str)):
                continue
            yield obj

    def sites(self, world):
        result = []
        for obj in self._stations(world):
            kind, template = obj["templateType"], obj["templateId"]
            if kind == "building_task":
                task = next(iter(self.tasks(kind, template).values()), None)
                if not task:
                    continue
                title = task["name"]
            else:
                row = self.defs.item(kind, template)
                title = row.get("name") or kind.replace("_", " ")
            result.append({"id": obj["id"], "name": title, "kind": kind})
        return result

    def station(self, world, ident):
        if not isinstance(ident, str) or not 1 <= len(ident) <= 256:
            raise SelectionError("Choose a work site.")
        station = next((obj for obj in self._stations(world) if obj["id"] == ident), None)
        if station is None:
            raise SelectionError("The chosen work site is not in the active village.")
        return station

    def _ingredients(self, task, world, inventory, milestones):
        ingredients = []
        for field in ("levelRequirement", "requirementSet"):
            for entry in self.defs.matching("requirement_set_item", "requirementSet", task.get(field, "0")):
                key = entry["materialType"]
                used = float(entry["quantityUsed"]) if field == "requirementSet" else 0
                needed = float(entry["quantity"])
                if needed == used == 0:
                    continue
                have = (world["inventory"].get(key, 0) if used else inventory.requirement_quantity(world, key, milestones))
                ingredients.append({"name": self.defs.item("material_type", key)["name"],
                                    "need": needed, "use": 0 if key in inventory.starter_tools else used,
                                    "have": float(have)})
        return ingredients

    def menu(self, world, fields, game):
        station = self.station(world, fields.get("station"))
        query = fields.get("query", "")
        offset = fields.get("offset", 0)
        if not isinstance(query, str) or len(query) > 80 or type(offset) is not int or not 0 <= offset < 10000:
            raise SelectionError("Invalid recipe search or page.")
        kind = station["templateType"]
        rows = self.tasks(kind, station["templateId"]).values()
        found = sorted((row for row in rows if query.casefold() in row["name"].casefold()),
                       key=lambda row: (float(row["duration"]), int(row["id"])))
        materials = game.materials
        milestones = materials.milestones(world)
        recipes = []
        for task in found[offset:offset + _PAGE]:
            ingredients = self._ingredients(task, world, materials, milestones)
            rewards = [row for row in self.defs.matching("reward_set_item", "setId", task["rewardSet"])
                       if task["rewardSet"] != "0" and float(row["quantity"]) > 0 and float(row["chance"]) > 0]
            blocked = ""
            if any(row["have"] < row["need"] for row in ingredients):
                blocked = "Requirements not met"
            if any(float(row["chance"]) != 1 for row in rewards) or (not rewards and kind != "building_task"):
                blocked = "Reward rule not supported by this revival server"
            recipes.append({"id": int(task["id"]), "name": task["name"], "seconds": float(task["duration"]),
                            "requirements": ingredients, "blocked": blocked})
        return {"recipes": recipes, "count": len(found), "offset": offset, "pageSize": _PAGE}

    def start(self, browser, world, fields, request_id):
        station = self.station(world, fields.get("station"))
        kind, task_id = station["templateType"], fields.get("task")
        if type(task_id) is not int or task_id not in self.tasks(kind, station["templateId"]):
            raise SelectionError("That recipe does not belong to this site.")
        villager = fields.get("villager")
        if not isinstance(villager, str) or not 1 <= len(villager) <= 256:
            raise SelectionError("Choose a villager.")
        pos = station["position"]
        _, service, source_field = _STATIONS[kind]
        data = {"areaId": world["areaId"], "x": pos["x"], "y": pos["y"],
                "villagerId": villager, "taskTypeId": task_id}
        if source_field:
            data[source_field] = station["id"]
        if kind in _EQUIPMENT:
            table, field = _EQUIPMENT[kind]
            if field:
                recipe = self.defs.matching(table, "taskId", task_id)[0]
                data["x"], data["y"] = map(float, recipe[field].split(","))
        browser.rpc(service, data, request_id)
