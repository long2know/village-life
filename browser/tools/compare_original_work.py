"""Differential replay of starter work inputs against the pinned revival rules.

The oracle is the upstream rule implementation (not the Android renderer or
historic online service). Do not combine rejections with playable successes
to report a whole-game percentage.
"""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from villagelife.persistence.sqlite_store import dumps
from villagelife.protocol.original_client.work import OriginalWorkRules

from original_browser.assets import OriginalAssets
from original_browser.game import ActionError
from original_browser.saves import DB_NAME
from original_fixture import woodland_fixture


@dataclass(frozen=True)
class Case:
    family: str
    rpc: str
    task: int
    station: dict


def source_cases(defs, state):
    """Derive cases from original saved entities and tables, not from the web menu."""
    for obj in state["world"]["entities"]:
        pos = obj.get("position", {})
        if pos.get("areaId") != state["areaId"]:
            continue
        kind, template = obj["templateType"], obj["templateId"]
        if kind == "material_source":
            task = defs.item("material_source", template)["task"]
            if task != "0" and defs.item("task", task)["taskType"] == "3":
                yield Case("gather", "ClientTaskService/StartGatheringTask", int(task), obj)
        elif kind == "workshop":
            tables = defs.item("workshop", template)["tableIDs"].split(",")
            for task in defs.rows("task"):
                if task["taskType"] == "1" and task["workAreaType"] in tables:
                    yield Case("craft", "ClientTaskService/StartCraftingTask", int(task["id"]), obj)
        elif kind == "building_task":
            task = defs.item("building_task", template)["taskId"]
            if defs.item("task", task)["taskType"] == "2":
                yield Case("build", "ClientTaskService/StartBuildingTask", int(task), obj)


def public_work(job):
    return {k: job[k] for k in ("status", "family", "taskTypeId", "sourceId", "villagerId",
                                 "createdAt", "completionTime", "position", "rewards")}


def scene_bag(world):
    return Counter((obj["templateType"], str(obj["templateId"]), json.dumps(obj.get("position"), sort_keys=True))
                   for obj in world["world"]["entities"])


def compare_case(browser, oracle, baseline, worker, case, stamp):
    reference = json.loads(baseline)
    site = case.station
    pos = site["position"]
    wire = {"villagerId": worker, "taskTypeId": case.task, "areaId": reference["areaId"], "x": pos["x"], "y": pos["y"]}
    if case.family != "build":
        wire["userMaterialSourceId"] = site["id"]
    try:
        expected_job = oracle.start(reference, case.rpc, wire, stamp)["workAreaId"]
        expected = 200, ""
    except NotImplementedError as error:
        expected = 501, str(error)
    except (ValueError, KeyError) as error:
        expected = 400, str(error)

    fields = ({"action": "gather", "source": site["id"]} if case.family == "gather" else
              {"action": "produce", "task": case.task, "station": site["id"]})
    try:
        with patch("time.time", return_value=stamp):
            view = browser.act({**fields, "requestId": str(uuid4()), "villager": worker})
        observed = 200, ""
    except ActionError as error:
        observed = error.status, str(error)

    kind = "accepted" if expected[0] == 200 else "rejected"
    if observed != expected:
        return kind, f"outcome differs (upstream {expected[0]}, browser {observed[0]}; reason compared)"
    candidate = browser.normal()
    if candidate["inventory"] != reference["inventory"]:
        return kind, "inventory after start differs"
    if expected[0] != 200:
        if candidate.get("workAreas") and len(candidate["workAreas"]) != len(reference.get("workAreas", {})):
            return kind, "rejected request changed recorded work"
        return kind, None

    (active,) = view["work"]
    actual_job = active["id"]
    expected_record = reference["workAreas"][expected_job]
    if public_work(candidate["workAreas"][actual_job]) != public_work(expected_record):
        return kind, "worker, source, pose, timer, family, or authored rewards differ"
    deadline = expected_record["completionTime"]
    oracle.harvest(reference, {"workAreaId": expected_job, "taskTypeId": case.task}, deadline)
    with patch("time.time", return_value=deadline):
        browser.act({"action": "harvest", "job": actual_job, "requestId": str(uuid4())})
    candidate = browser.normal()
    if (candidate["inventory"] != reference["inventory"]
            or candidate["workAreas"][actual_job]["status"] != reference["workAreas"][expected_job]["status"]
            or scene_bag(candidate) != scene_bag(reference)):
        return kind, "harvest stock, completion, or scene placement differs"
    return kind, None


def replay(directory, limit):
    with TemporaryDirectory(prefix="village-parity-") as temp:
        state = Path(temp) / "play"
        browser = woodland_fixture(OriginalAssets(directory), state)
        normal = browser.normal()
        baseline = dumps(normal)
        cases = list(source_cases(browser.defs, normal))
        stamp = normal["createdAt"] + 1
        worker = next(obj["id"] for obj in normal["world"]["entities"] if obj["templateType"] == "villager_type"
                      and browser.game.world.can_work(obj, stamp))
        reference = OriginalWorkRules(browser.defs)
        results, failures, tried = defaultdict(Counter), [], Counter()
        with closing(sqlite3.connect(":memory:")) as saved, closing(sqlite3.connect(state / DB_NAME)) as working:
            working.backup(saved)
            for case in cases:
                if limit is not None and tried[case.family] >= limit:
                    continue
                saved.backup(working)
                kind, error = compare_case(browser, reference, baseline, worker, case, stamp)
                tried[case.family] += 1
                results[case.family][f"source_{kind}"] += 1
                if error:
                    failures.append({"family": case.family, "task": case.task, "difference": error})
                else:
                    results[case.family][f"matching_{kind}"] += 1
        return {"oracle": "upstream v0.4.1 OriginalWorkRules; same initial save, worker and clock per case",
                "scope": "starter Woodland saved gathering sites, workshops and foundations; no Android runtime oracle",
                "available_cases": len(cases), "replayed": sum(tried.values()), "by_family": results,
                "differences": failures, "whole_game_accuracy": None}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", required=True, type=Path)
    parser.add_argument("--limit-per-family", type=int, help="Short development run (default: all matching starter tasks)")
    args = parser.parse_args()
    if args.limit_per_family is not None and args.limit_per_family <= 0:
        parser.error("--limit-per-family must be positive")
    report = replay(args.assets.resolve(strict=True), args.limit_per_family)
    print(json.dumps(report, indent=2))
    raise SystemExit(1 if report["differences"] else 0)
