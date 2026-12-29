import hashlib
import json
from functools import cached_property
from threading import RLock
import time

from villagelife.persistence.history import active_work
from villagelife.persistence.sqlite_store import SqliteSaveRepository
from villagelife.protocol.original_client.catalog import OriginalDefinitions
from villagelife.protocol.original_client.services import OriginalClientGame

from . import care, family, housing, npc, settlement
from .assets import AUDIO, MAPS, TILE_SIZE
from .avatars import Avatars
from .errors import ActionError
from .environment import RIVER, river_rgba
from .materials import Learning
from .production import Production
from .saves import DB_NAME, STATE_NAME, VILLAGE_ID, tutorial_checkpoint
from .sprites import SceneSprites


def actor_id(value):
    if not isinstance(value, str) or not 0 < len(value) <= 256:
        raise ActionError("Invalid original scene identifier.")
    return value


def coordinates(value):
    if not isinstance(value, dict):
        return None
    x, y = value.get("x"), value.get("y")
    return {"x": x, "y": y} if all(type(axis) in {int, float} and -100000 <= axis <= 100000
                                  for axis in (x, y)) else None


def display_text(text, fallback):
    return text if isinstance(text, str) and 0 < len(text) <= 256 else fallback


class BrowserVillage:
    def __init__(self, assets, state, key):
        self.assets = assets
        self.sprites = SceneSprites(assets)
        self.guard = RLock()
        meta = json.loads((state / STATE_NAME).read_text(encoding="utf-8"))
        self.mode = meta["mode"]
        if self.mode not in {"backup", "legacy", "fresh"}:
            raise ValueError("Invalid original-browser state type.")
        db = state / DB_NAME
        if self.mode != "fresh" and not db.is_file():
            raise ValueError("The imported working database is missing. Import a new copy.")
        self.repo = SqliteSaveRepository(db)
        self.repo.enable_history_storage()
        self.defs = OriginalDefinitions(assets.tables)
        self.avatars = Avatars(self.defs, self.sprites)
        self.production = Production(self.defs)
        self.learning = Learning(self.defs)
        self.game = OriginalClientGame(self.repo, self.defs, selected_village=meta["village"])
        device = "vl-browser-" + hashlib.sha256(key.encode("ascii")).hexdigest()
        response = self.game.login({"deviceId": device})
        if response["code"] != 200 or len(response["data"]["users"]) != 1:
            raise ValueError("The Revival server could not open this village.")
        profile, = response["data"]["users"]
        self.identity = {k: profile[k] for k in ("deviceId", "sessionId", "pId")}
        self.village_id = self.game.sessions.authenticate(self.identity).village_id

    def _save(self):
        save = self.repo.read_village(self.village_id).payload.get("originalSave")
        if not isinstance(save, dict):
            raise ValueError("The Revival server did not initialize this profile.")
        return save

    def normal(self):
        return self._save().get("normal")

    def _require_world(self):
        world = self.normal()
        if world is None:
            raise ActionError("This save is still in the tutorial. Village actions are unavailable.", 409)
        return world

    def rpc(self, service, body, request_id):
        record = {"service": service, "data": body, "id": request_id}
        result, = self.game.process({**self.identity, "data": {"calls": [record]}})["data"]["calls"]
        if result["code"] != 200:
            status = result["code"] if result["code"] in {400, 403, 409, 501} else 500
            message = result.get("message") or "The Revival server rejected this action."
            raise ActionError(message if status != 500 else "The Revival server could not complete this action.", status)
        return result["data"]

    def _scene(self, area, world, now):
        entities = world["world"]["entities"]
        by_worker = {job["villagerId"]: job for job in active_work(world)
                     if job.get("status") == "working" and job["completionTime"] > now
                     and job["position"]["areaId"] == area}
        for entity in entities:
            kind = entity.get("templateType")
            if kind not in {"villager_type", "material_source", "shelter", "workshop", "shrine", "scenery",
                            "critter", "container_type", "decor_item", "building_task", "farm_building",
                            "farming_plot", "fun_building", "fishing_boat", "HuntingSledType", "fire_type"}:
                continue
            position = entity.get("position", entity.get("posiiton"))
            point = coordinates(position)
            if point is None or self.game.world._area(entity) != area:
                continue
            ident = actor_id(entity["id"])
            template = self.defs._indexed(kind).get(str(entity["templateId"]))
            if template is None:
                # Saves can contain newer, unmapped presentation types. Never
                # replace those with fabricated artwork or make up task rules.
                yield {"id": ident, "kind": kind, "name": f"Unmapped {kind} #{entity['templateId']}", **point}
                continue
            record = {"id": ident, "kind": kind, "name": display_text(entity.get("name"), template.get("name") or kind),
                      **point}
            if kind != "villager_type":
                art, art_kind = template, kind
                if kind == "building_task":
                    built = self.defs.item("building_type", template["buildingType"])
                    art_kind = built["entityRef"]
                    art = self.defs._indexed(art_kind).get(str(built["entityID"]), {})
                if art_kind == "decor_item" and "material_type" in art:
                    art = self.defs.item("material_type", art["material_type"])
                pose_kind = kind
                if kind == "fire_type" and entity.get("isBurning") and entity.get("endsAt", 0) > now:
                    pose_kind = "burning_with_oil" if entity.get("oilAppliedAt") else "burning"
                record["sprites"] = self.sprites.placements(pose_kind, art, position.get("rotation"))
            if kind == "villager_type":
                record["canWork"] = self.game.world.can_work(entity, now)
                appearance = self.game.world.current_villager_type(entity, now)
                energy_view = dict(entity)
                self.game.wants.daily.recover_energy(energy_view, now)
                record.update(happiness=entity.get("xp", 0), energy=energy_view.get("energyLevel"),
                              maxEnergy=int(appearance["maxEnergy"]))
                record["avatar"] = self.avatars.reference(entity, appearance, position.get("rotation"))
                if "bornAt" in entity and "startAge" in entity:
                    record["age"] = int(self.game.world.current_age(entity, now))
                if ident in by_worker:
                    job = by_worker[ident]
                    task = self.defs.item("task", job["taskTypeId"])
                    site = self.defs.item("work_area", task["workAreaType"])
                    anchor = coordinates(job["position"])
                    if anchor is not None:
                        worker_offset = self._work_offset(site.get("villagerPosition"))
                        source_offset = self._work_offset(site.get("sourcePosition"))
                        angle = str(site.get("characterRotation", ""))
                        token = self.avatars.reference(entity, appearance, int(angle) if angle.isdecimal() else 0,
                                                       int(task["avatarAction"]))
                        if worker_offset is not None and source_offset is not None:
                            vx, vy = worker_offset
                            sx, sy = source_offset
                            record["workPose"] = {"x": anchor["x"] + vx - sx, "y": anchor["y"] + vy - sy,
                                                  "avatar": token, "until": job["completionTime"]}
                        else:
                            record["workPoseLimit"] = "Unmapped original work-area anchor"
            if kind == "material_source" and template["task"] != "0":
                task = self.defs.item("task", template["task"])
                if task["taskType"] == "3":
                    record["gatherSeconds"] = int(task["duration"])
            yield record

    @staticmethod
    def _work_offset(value):
        if not value:
            return 0, 0
        parts = value.split(",")
        if len(parts) < 2:
            return None
        return float(parts[0]), float(parts[1])

    def _music(self, area):
        scenario = self.defs.scenario_for_area(area)[1]
        audio_id = scenario.get("backgroundMusic", "0")
        if audio_id == "0":
            return None
        name = "files/mp3/" + self.defs.item("audio", audio_id)["asset"].rsplit("/", 1)[-1].lower()
        return name if AUDIO.fullmatch(name) and name in self.assets.members else None

    @cached_property
    def river(self):
        return river_rgba(self.assets)

    def snapshot(self):
        with self.guard, self.repo.request_scope():
            save = self._save()
            world = save.get("normal")
            if world is None:
                return {"mode": self.mode, "tutorial": {"activeSequence": tutorial_checkpoint(save)}}
            area = world["areaId"]
            now = int(time.time())
            region = self.defs.item("area", area)["name"]
            layout = MAPS.get(area)
            music = self._music(area)
            camera = world["world"].get("camera") if area == 1 else self.game.world.startup(world, now)["world"].get("camera")
            return {
                "mode": self.mode, "area": area, "region": region,
                "name": display_text(world["user"].get("name"), region),
                "level": int(world["user"]["userLevelID"]),
                "clock": now, "camera": coordinates(camera), "music": music is not None,
                "terrain": {"columns": layout[1], "rows": layout[2], "tileSize": TILE_SIZE} if layout else None,
                "river": area == 1 and RIVER in self.assets.members,
                "entities": list(self._scene(area, world, now)),
                "stations": self.production.sites(world),
                "care": care.snapshot(self, world),
                "homes": housing.snapshot(self, world),
                "families": family.snapshot(self, world, now),
                "localDating": npc.snapshot(self, world, now),
                "settlement": settlement.snapshot(self, world),
                "inventory": [self._inventory_row(key, amount) for key, amount in world["inventory"].items() if amount],
                "work": [{"id": job["id"], "source": job["sourceId"], "worker": job["villagerId"],
                          "task": self._title("task", job["taskTypeId"]), "ends": job["completionTime"]}
                         for job in active_work(world)
                         if job["status"] in {"working", "ready"} and job["position"]["areaId"] == area],
            }

    def _title(self, table, key):
        row = self.defs._indexed(table).get(str(key))
        return (row and (row.get("name") or row.get("title"))) or f"Original {table.replace('_', ' ')} #{key}"

    def _inventory_row(self, key, amount):
        row = self.defs._indexed("material_type").get(str(key))
        frames = self.sprites.placements("inventory", row, 0) if row else []
        icon = frames[0] if frames and frames[0]["w"] <= 256 and frames[0]["h"] <= 256 else None
        return {"id": key, "name": self._title("material_type", key), "amount": amount, "icon": icon}

    def music(self):
        with self.guard:
            name = self._music(self._require_world()["areaId"])
            if name is None:
                raise KeyError("No original music for this area.")
            return self.assets.music(name)

    def recipes(self, request):
        if not isinstance(request, dict):
            raise ActionError("Expected a recipe search.")
        with self.guard, self.repo.request_scope():
            return self.production.menu(self._require_world(), request, self.game)

    def materials(self, request):
        with self.guard, self.repo.request_scope():
            return self.learning.menu(self.game, self._require_world(), request)

    def act(self, command):
        if not isinstance(command, dict):
            raise ActionError("Expected an action object.")
        action, request = command.get("action"), command.get("requestId")
        if not isinstance(action, str):
            raise ActionError("An action requires a name.")
        if not isinstance(request, str) or not VILLAGE_ID.fullmatch(request):
            raise ActionError("An action requires a request ID.")

        with self.guard:
            world = self._require_world()
            area = world["areaId"]
            notice = None
            if action == "rename":
                self.rpc("ClientVillagerService/SetName",
                         {"villagerId": actor_id(command.get("villager")), "name": command.get("name")}, request)
            elif action == "gather":
                source_id = actor_id(command.get("source"))
                source = next((item for item in world["world"]["entities"]
                               if item.get("id") == source_id and item.get("templateType") == "material_source"
                               and self.game.world._area(item) == area), None)
                if source is None or coordinates(source.get("position")) is None:
                    raise ActionError("Choose a resource in the active village.")
                task = int(self.defs.item("material_source", source["templateId"])["task"])
                self.rpc("ClientTaskService/StartGatheringTask",
                         {"villagerId": actor_id(command.get("villager")), "taskTypeId": task,
                          "userMaterialSourceId": source_id, "areaId": area, **coordinates(source["position"])}, request)
            elif action == "harvest":
                job_id = actor_id(command.get("job"))
                job = world.get("workAreas", {}).get(job_id)
                if not job or job["position"]["areaId"] != area:
                    raise ActionError("Choose work in the active village.")
                self.rpc("ClientTaskService/HarvestTask", {"workAreaId": job_id, "taskTypeId": job["taskTypeId"]}, request)
            elif action == "produce":
                self.production.start(self, world, command, request)
            elif action in {"check-wishes", "serve-wish", "collect-happiness", "shrine-level", "finish-quest",
                            "light-fire", "refuel-fire"}:
                care.apply(self, world, command, request)
            elif action in {"learn", "finish-learning"}:
                self.learning.apply(self, command, request)
            elif action in {"try-family", "birth"}:
                notice = family.apply(self, world, command, request)
            elif action in {"assign-bed", "empty-bed", "start-shelter-timer", "claim-shelter-happiness"}:
                housing.apply(self, world, command, request)
            elif action in {"date-opt-in", "find-dates", "invite-date", "accept-date", "check-date-replies", "propose",
                            "prepare-wedding", "complete-wedding"}:
                notice = npc.apply(self, world, command, request, int(time.time()))
            elif action in {"unlock-next-area", "visit-area", "move-resident"}:
                notice = settlement.apply(self, world, command, request)
            else:
                raise ActionError("That original action is not available in this browser.")
            result = self.snapshot()
            if notice:
                result["actionNotice"] = notice
            return result
