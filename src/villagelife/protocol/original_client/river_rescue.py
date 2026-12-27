"""River Rescue: authored six-chapter event and one-time sibling reward."""
from __future__ import annotations

import os as _v7_os
_V21_VERBOSE_RPC = _v7_os.environ.get("VL_VERBOSE_RPC") == "1"

import copy
import json
import uuid
from .world import OriginalWorldRules
from .native_ids import reserve_ids
from .relationships import add_relation
from .birth_skills import authored_adult_shields

# RIVER_RESCUE_V3
SERVICE = 'ClientUserStory/StoryEventStatus'
FINISH = 'ClientUserStory/FinishStory'
DURATION = 18 * 86400
# Client builds its deadline from StartTime and the authored duration, with
# special duration overrides for these three original player segments.
NATIVE_DURATION = {242: 864000, 243: 1296000, 245: 1900800}

KEY = 'localRiverRescueV1'
EVENT = 9
STAGES = {42: (198, 631, '1147'), 43: (199, 632, '1148'),
          44: (200, 633, '1149'), 45: (201, 634, '1150'),
          46: (202, 635, '1154'), 47: (197, 604, '1108')}
SPAWN_SERVICES = {'ClientVillagerService/CreateGachaVillagerSet',
                  'ClientVillagerService/CreateWanderingVillagerSet'}
RESCUE_SEEDS = (60, 61, 62)
# The Steam House is an authored construction prerequisite of Cure Baby.
STEAM_FOUNDATION = 203
STEAM_TASK = 636

ALL_STAGES = set(range(42, 48))


# RIVER_RESCUE_V4
# Coordinates are a first visual calibration from the supplied screenshots,
# not recovered original server coordinates. Keep them separately adjustable.
# RIVER_RESCUE_V5
RIVER_SITE = (1277.0, 3109.0)
BANK_SITE = (1277.0, 3110.0)
SCENE_DECORS = {159, 160, 161, 162, 292}
SCENE_FOUNDATIONS = {198, 199, 200, 201}


def scene_position(stage):
    # RIVER_RESCUE_V6_7
    if stage == 44:
        x, y = 1263.0, 3132.0
    elif stage == 42:
        x, y = RIVER_SITE
    else:
        x, y = BANK_SITE
    return {'x': x, 'y': y, 'rotation': 0, 'areaId': 1}


def scene_objects(state):
    # Only objects belonging to this recovered event; never arbitrary scenery.
    jobs = state.get('workAreas', {})
    out = {}
    for e in state['world']['entities']:
        kind = e.get('templateType')
        template = e.get('templateId')
        job = jobs.get(e.get('sourceWorkAreaId'), {})
        if int(e.get('position', {}).get('areaId', 0)) == 1 and (
            (kind == 'building_task' and str(template) in {'198','199','200','201'})
            or e.get('riverRescueStage') in (42, 43, 44, 45) or e.get('riverRescueSceneV4') or (
            kind == 'decor_item' and template in SCENE_DECORS
            and str(job.get('taskTypeId')) in {'631','632','633','634'}
        )):
            if kind in ('decor_item', 'building_task'):
                out[e['id']] = e
    return out


def reconcile_scene(state, defs, record, at):
    if int(state.get('areaId', 1)) != 1:
        return
    stage = int(record['stage'])
    if at >= int(record['expiresAt']) and stage < 46:
        return  # Do not destroy active work or saved progress at expiry.
    entities = state['world']['entities']
    before = copy.deepcopy(scene_objects(state))
    jobs = state.get('workAreas', {})
    busy = {j.get('sourceId') for j in jobs.values() if j.get('status') not in {'harvested','cancelled'}}
    # The log is its own original scene decoration, not a reward or material.
    if stage <= 45:
        log = next((e for e in before.values() if e.get('templateId') == 292
                    and e.get('templateType') == 'decor_item'), None)
        if log is None:
            if defs.item('decor_item', 292)['material_type'] != '2003':
                raise ValueError('Original River Rescue log definition missing')
            ident = 'local-river-log-' + uuid.uuid4().hex
            entities.append({'id': ident, 'templateType': 'decor_item', 'templateId': 292,
                             'serverPersisted': True, 'localCreated': True,
                             'riverRescueSceneV4': True, 'positionId': ident+'-position',
                             'position': scene_position(42)})
    # Temporary chapter objects must not accumulate on top of each other.
    # During chapter 3 the warm twins (160) remain on the bank.
    keep_decor = {42: {159}, 43: {160}, 44: {160}, 45: {160, 162}}.get(stage, set())
    for e in list(scene_objects(state).values()):
        kind, template = e.get('templateType'), e.get('templateId')
        if e['id'] in busy:
            continue
        if kind == 'building_task' and template in SCENE_FOUNDATIONS:
            if stage not in STAGES or template != STAGES[stage][0]:
                entities.remove(e)
                continue
            e['position'].update(scene_position(stage))
        elif kind == 'decor_item' and template in SCENE_DECORS:
            if template == 292:
                if stage >= 46:
                    entities.remove(e)
                else:
                    e['position'].update(scene_position(42))
                continue
            if template not in keep_decor:
                entities.remove(e)
                continue
            e['position'].update(scene_position(42 if template in (159, 161) else 43))
    # RR V1.7: reuse one scene foundation per stage. Never delete paid active work.
    if stage in (42, 43, 44, 45):
        expected = STAGES[stage][0]
        same = [e for e in scene_objects(state).values()
                if e.get('templateType') == 'building_task' and str(e.get('templateId')) == str(expected)]
        same.sort(key=lambda e: (e['id'] not in busy, e.get('riverRescueStage') != stage))
        for duplicate in same[1:]:
            if duplicate['id'] not in busy:
                entities.remove(duplicate)
    # RIVER_RESCUE_V6_4
    if stage == 44:
        foundation = any(
            e.get('templateType') == 'building_task'
            and str(e.get('templateId')) == '200'
            for e in entities
        )
        if foundation:
            for e in list(entities):
                pos = e.get('position', {})
                if (
                    e.get('templateType') == 'decor_item'
                    and str(e.get('templateId')) == '161'
                    and str(pos.get('areaId', 1)) == '1'
                    and e['id'] not in busy
                    and abs(float(pos.get('x', 0)) - RIVER_SITE[0]) < 100
                    and abs(float(pos.get('y', 0)) - RIVER_SITE[1]) < 100
                ):
                    entities.remove(e)
                    touch(state, at)
                    if _V21_VERBOSE_RPC:
                        print('[River Rescue V6.4] Duplicate sister removed', flush=True)

    # RIVER_RESCUE_V6_5
    if stage == 44:
        sisters = [
            e for e in entities
            if e.get('templateType') == 'building_task'
            and str(e.get('templateId')) == '200'
            and str(e.get('position', {}).get('areaId')) == '1'
        ]

        if _V21_VERBOSE_RPC:
            print('[RR V6.5] Save Sister objects:', len(sisters), flush=True)

        referenced = {
            j.get('sourceId') for j in jobs.values()
        }

        sisters.sort(key=lambda e: (
            e['id'] not in referenced,
            e.get('riverRescueStage') != 44
        ))

        if len(sisters) > 1:
            keep = sisters[0]
            for duplicate in sisters[1:]:
                pos = duplicate.get('position', {})
                if duplicate['id'] in referenced:
                    continue
                if abs(float(pos.get('x', 0)) - RIVER_SITE[0]) > 120:
                    continue
                if abs(float(pos.get('y', 0)) - RIVER_SITE[1]) > 120:
                    continue

                entities.remove(duplicate)
                touch(state, at)
                if _V21_VERBOSE_RPC:
                    print('[RR V6.5] Duplicate removed:',
                          duplicate['id'], flush=True)

        for e in entities:
            if str(e.get('templateId')) in {
                '159', '160', '161', '162',
                '198', '199', '200', '201', '292'
            }:
                if _V21_VERBOSE_RPC:
                    print('[RR V6.5] Object:',
                          e.get('templateType'),
                          e.get('templateId'),
                          e.get('id'),
                          e.get('position'),
                          flush=True)

    after = scene_objects(state)
    if before != after:
        touch(state, at)
        if _V21_VERBOSE_RPC:
            print('[River Rescue V5] Scene:', stage,
                  [(e['templateId'], e['position']['x'], e['position']['y']) for e in after.values()], flush=True)


def scene_delta(before, state):
    after = scene_objects(state)
    added = [copy.deepcopy(e) for k,e in after.items() if k not in before]
    for e in added:
        e['position']['id'] = e.get('positionId', e['id']+'-position')
    return {'BuildingModel': {
                'DecorModels': [e for e in added if e['templateType']=='decor_item'],
                'BuildingTaskModels': [e for e in added if e['templateType']=='building_task']},
            'RemovalBuildingIDs': [k for k in before if k not in after]}


def attach_event(response, state, at):
    model = wire(state, at)
    if model is not None:
        response['UserStoryEvents'] = [r for r in response.get('UserStoryEvents', [])
                                      if str(r.get('StoryEventID')) != str(EVENT)] + [model]
    return response


def touch(state, at):
    state['revision'] = int(state.get('revision', 0)) + 1
    state['updatedAt'] = at


def validate_defs(defs):
    event = defs.item('liveops_event', EVENT)
    if event['name'] != 'The River Rescue' or int(event['Duration']) != 1555200:
        raise ValueError('Unexpected River Rescue event definition')
    for stage, (foundation, task, material) in STAGES.items():
        story = defs.item('story', stage)
        if (int(story['event']) != EVENT or int(story['unlockLevel']) != 5
                or str(story['questObjectId']) != material
                or int(story['nextStory']) != (stage + 1 if stage < 47 else -1)
                or int(defs.item('building_task', foundation)['taskId']) != task):
            raise ValueError('Unexpected River Rescue stage definition')
    if int(defs.item('building_task', STEAM_FOUNDATION)['taskId']) != STEAM_TASK:
        raise ValueError('Unexpected Steam House definition')
    if int(defs.item('building_type', 233)['entityID']) != 20:
        raise ValueError('Unexpected Steam House shelter type')
    rows = [r for r in defs.rows('wanderingVillagerSetItem') if str(r['wanderingVillagerSetId']) == '5']
    if {int(r['villagerStartingVariation']) for r in rows} != set(RESCUE_SEEDS):
        raise ValueError('Unexpected original rescued family')
    for r in rows:
        seed = defs.item('villager_starting_variation', r['villagerStartingVariation'])
        gacha = defs.item('gachaVillager', r['gachaVillagerID'])
        if seed['seasonal'] != str(EVENT) or gacha['liveOp'] != str(EVENT):
            raise ValueError('Unexpected River Rescue villager definitions')
    return event


def eligible(state, defs, at):
    try:
        event = defs.item('liveops_event', EVENT)
    except KeyError:
        # Minimal definition fixtures may omit optional live-ops tables; the
        # event cannot be active when its own definition is absent.
        return False
    return (int(state.get('user', {}).get('userLevel', state.get('user', {}).get('userLevelID', 0))) >= 5
            and event['IsLive'] == '1'
            and int(event['startDate']) <= at < int(event['mainQuestLastStartDate']))


def story_id(quest):
    try:
        return int(quest.get('objectId', -1)) if int(quest.get('questTypeId', -1)) == 12 else -1
    except (ValueError, TypeError):
        return -1



# RIVER_RESCUE_V6

def native_story_id(quest):
    kind = str(quest.get("questTypeId"))
    material = str(quest.get("objectId"))
    # Original story table: chapters 42-45 are type 11, 46-47 type 10.
    return next(
        (stage for stage, row in STAGES.items()
         if material == str(row[2])
         and kind in ("10", "11")),
        -1
    )


def chapter_id(quest):
    stage = story_id(quest)
    return stage if stage in ALL_STAGES else native_story_id(quest)


def drop_legacy_story_quest(state, record, stage):
    wants = state.get("quests", [])
    wants[:] = [
        q for q in wants
        if story_id(q) != stage
    ]

    saved = record.get("preIntroQuest")
    if saved and story_id(saved) == stage:
        record.pop("preIntroQuest", None)


def recover_native_completion(state, record, at):
    stage = int(record["stage"])

    if stage not in STAGES:
        return

    if stage in record.get("completed", []):
        return

    if int(state.get("areaId", 1)) != 1:
        return

    task = STAGES[stage][1]
    started = int(record["startedAt"])
    expires = int(record["expiresAt"])

    for entry in state.get("completedQuests", {}).values():
        quest = entry.get("quest", {})
        finished = int(entry.get("completedAt", 0))

        if native_story_id(quest) != stage:
            continue

        if not started <= finished < expires:
            continue

        harvested = any(
            str(job.get("taskTypeId")) == str(task)
            and job.get("status") == "harvested"
            and started <= int(job.get("harvestedAt", 0)) <= finished
            for job in state.get("workAreas", {}).values()
        )

        if not harvested:
            continue

        record.setdefault("completed", []).append(stage)
        record["stage"] = stage + 1
        record["introPending"] = stage < 47

        if stage == 45:
            record.setdefault("adoptionEarnedAt", finished)

        if stage == 47:
            record.setdefault("completedAt", finished)

        drop_legacy_story_quest(state, record, stage)
        touch(state, at)

        if _V21_VERBOSE_RPC:
            print(
                "[River Rescue V6] Recovered completed chapter:",
                stage, "next:", stage + 1,
                flush=True
            )
        return


# RR_ANDROID_V1_7: Harvest is evidence, not the native story-dialogue RPC.
def verified_harvest(state, defs, stage, at, candidate=None):
    record = state.get(KEY, {})
    if stage not in STAGES or not record:
        return None
    _, task, material = STAGES[stage]
    amount = float(defs.item('story', stage)['questAmount'])
    started, expires = int(record['startedAt']), int(record['expiresAt'])
    jobs = state.get('workAreas', {})
    cached = record.get('harvestEvidenceV17', {}).get(str(stage))
    candidates = [(ident, jobs.get(ident)) for ident in dict.fromkeys((candidate, cached)) if ident]
    def valid(job):
        return (isinstance(job, dict)
                and str(job.get('taskTypeId')) == str(task)
                and job.get('status') == 'harvested'
                and started <= int(job.get('createdAt', 0))
                <= int(job.get('harvestedAt', 0)) <= at
                and int(job.get('harvestedAt', 0)) < expires
                and int(job.get('position', {}).get('areaId', 0)) == 1
                and any(str(r.get('materialTypeId')) == material
                        and float(r.get('amount', 0)) >= amount
                        for r in job.get('rewards', [])))
    for ident, job in candidates:
        if valid(job):
            return ident
    for ident, job in jobs.items():
        if valid(job):
            return ident
    return None


def note_harvest(state, defs, data, at):
    record = state.get(KEY)
    if not isinstance(record, dict):
        return
    stage = int(record['stage'])
    if stage not in STAGES or str(data.get('taskTypeId')) != str(STAGES[stage][1]):
        return
    ident = verified_harvest(state, defs, stage, at, data.get('workAreaId'))
    if ident:
        evidence = record.setdefault('harvestEvidenceV17', {})
        if evidence.get(str(stage)) != ident:
            evidence[str(stage)] = ident
            touch(state, at)
        if _V21_VERBOSE_RPC:
            print('[RR V1.7] Harvest confirmed, waiting for story completion:', stage, flush=True)


def story_quest(state, quests, stage, at):
    existing = next((q for q in state.get('quests', []) if story_id(q) == stage), None)
    if existing is not None:
        return existing
    record = state[KEY]
    saved = record.get('preIntroQuest')
    if saved and story_id(saved) == stage:
        record.pop('preIntroQuest', None)
        state.setdefault('quests', []).append(saved)
        return saved
    return quests.add(state, {'questTypeId': 12, 'objectId': str(stage),
                             'amount': 1, 'villagerId': ''}, at)['userQuest']


def prior_completion(state, stage):
    record = state.get(KEY, {})
    started, expires = int(record.get('startedAt', 0)), int(record.get('expiresAt', 0))
    return next((entry for entry in state.get('completedQuests', {}).values()
                 if chapter_id(entry.get('quest', {})) == stage
                 and started <= int(entry.get('completedAt', 0)) < expires), None)


def current_reply(state, quests, at):
    result = {'inventory': quests.inventory.list_items(state)}
    if state.get(KEY):
        result['StoryEventModel'] = wire(state, at, True)
        attach_event(result, state, at)
    return result


def retire_chapter_quests(state, record, stage, response, at):
    completed = state.setdefault('completedQuests', {})
    for q in list(state.get('quests', [])):
        if chapter_id(q) == stage:
            completed.setdefault(q['id'], {'quest': copy.deepcopy(q),
                                         'completedAt': at,
                                         'response': copy.deepcopy(response)})
            state['quests'].remove(q)
    saved = record.get('preIntroQuest')
    if saved and chapter_id(saved) == stage:
        record.pop('preIntroQuest', None)


def commit_chapter(state, defs, quests, stage, at, quest=None):
    """Single state transition for explicit story completion or login recovery."""
    record = state.get(KEY)
    if not record or stage not in STAGES:
        raise ValueError('River Rescue is not active')
    if stage in record.get('completed', []):
        return current_reply(state, quests, at)
    if (int(record['stage']) != stage or int(state.get('areaId', 0)) != 1
            or at >= int(record['expiresAt'])):
        raise ValueError('River Rescue stage is not active')
    if not all(s in record.get('completed', []) for s in range(42, stage)):
        raise ValueError('River Rescue earlier chapters are not completed')
    evidence = verified_harvest(state, defs, stage, at)
    if evidence is None:
        raise ValueError('Finish and harvest the original rescue task first')
    # A previous native objective or story receipt can already have been
    # validated. Never pay it again, and never rely on inventory alone.
    prior = prior_completion(state, stage)
    if quest is not None and quest['id'] not in state.get('completedQuests', {}):
        result = quests.complete(state, {'userQuestId': quest['id']}, at)
    elif prior is None:
        q = story_quest(state, quests, stage, at)
        result = quests.complete(state, {'userQuestId': q['id']}, at)
    else:
        result = {'inventory': quests.inventory.list_items(state)}
    before = copy.deepcopy(scene_objects(state))
    record.setdefault('completed', []).append(stage)
    record.setdefault('harvestEvidenceV17', {})[str(stage)] = evidence
    if stage == 45:
        record.setdefault('adoptionEarnedAt', at)
    record['stage'] = stage + 1
    record['introPending'] = stage < 47
    if stage == 47:
        record.setdefault('completedAt', at)
    touch(state, at)
    retire_chapter_quests(state, record, stage, result, at)
    ensure(state, defs, quests, at)
    delta = scene_delta(before, state)
    record.setdefault('transitionV17', {})[str(stage)] = copy.deepcopy(delta)
    # Keep old field for compatibility with any other code inspecting it.
    record['pendingSceneV4'] = copy.deepcopy(delta)
    result['StoryEventModel'] = wire(state, at, True)
    attach_event(result, state, at)
    if _V21_VERBOSE_RPC:
        print('[RR V1.7] Committed chapter:', stage, 'next:', record['stage'], flush=True)
    return result


def transition_delta(state, stage):
    record = state.get(KEY, {})
    # A delayed request from several chapters ago must not restore old props.
    if int(record.get('stage', 0)) != stage + 1:
        return {'BuildingModel': {'DecorModels': [], 'BuildingTaskModels': []},
                'RemovalBuildingIDs': []}
    deltas = record.setdefault('transitionV17', {})
    if str(stage) not in deltas:
        # Migrate the latest saved V1.6 transition without resetting the event.
        prior = record.get('pendingSceneV4')
        if isinstance(prior, dict):
            deltas[str(stage)] = copy.deepcopy(prior)
        else:
            deltas[str(stage)] = {'BuildingModel': {'DecorModels': [], 'BuildingTaskModels': []},
                                  'RemovalBuildingIDs': []}
    return copy.deepcopy(deltas[str(stage)])


def ensure(state, defs, quests, at):
    """Activate at level 5, once. Existing event records are never reset."""
    if not isinstance(state, dict):
        return None
    record = state.get(KEY)
    existing_v4 = isinstance(record, dict) and bool(record.get('durationV4'))
    if record is None:
        if not eligible(state, defs, at) or int(state.get('areaId', 1)) != 1:
            return None
        event = validate_defs(defs)
        # Respect previous completions, including saves made on another build.
        done = {story_id(r.get('quest', {})) for r in state.get('completedQuests', {}).values()}
        stage = next((s for s in sorted(ALL_STAGES) if s not in done), 48)
        record = {'startedAt': at, 'expiresAt': at + DURATION, 'durationV3': DURATION, 'stage': stage,
                  'completed': sorted(done & ALL_STAGES), 'introPending': stage == 42 or stage in STAGES}
        if stage == 48:
            record['introPending'] = False
        state[KEY] = record
        touch(state, at)
        if _V21_VERBOSE_RPC:
            print('[River Rescue V3] Activated:', stage, 'duration:', DURATION, flush=True)
    # Extend the previously shortened active deadline to the original 18 days.
    # A completed event remains completed. An already expired event is not reset.
    if not record.get('durationV4'):
        if at < int(record['expiresAt']) and int(record['stage']) in STAGES:
            record['expiresAt'] = int(record['startedAt']) + DURATION
        if (at < int(record['expiresAt']) and int(record['stage']) == 42
                and not record.get('completed')
                and not state.get('inventory', {}).get('1147', 0)
                and not any(str(job.get('taskTypeId')) == '631'
                            for job in state.get('workAreas', {}).values())):
            record['introPending'] = True
            # Retain the automatically seeded V1/V2 quest identity, if present,
            # but let the native opening screen introduce it again.
            seeded = [q for q in state.get('quests', []) if story_id(q) == 42]
            if (len(seeded) == 1 and seeded[0].get('createdAt') == record['startedAt']
                    and str(seeded[0].get('id', '')).startswith('local-quest-')):
                record['preIntroQuest'] = copy.deepcopy(seeded[0])
                state['quests'].remove(seeded[0])
        record['durationV4'] = DURATION
        touch(state, at)
    if not record.get('hudStateV5'):
        if (existing_v4 and int(record['stage']) == 42
                and at < int(record['expiresAt']) and record.get('introPending')):
            record['introPending'] = False
            if _V21_VERBOSE_RPC:
                print('[River Rescue V5] Existing first introduction acknowledged', flush=True)
        record['hudStateV5'] = True
        touch(state, at)
    # RR_ANDROID_V1_4: repair existing first-chapter quest whose acceptance
    # bypassed river_rescue.add in older builds (native quest type 11).
    if (int(record['stage']) == 42 and record.get('introPending')
            and at < int(record['expiresAt'])
            and any(native_story_id(q) == 42 and str(q.get('questTypeId')) == '11'
                    for q in state.get('quests', []))):
        record['introPending'] = False
        touch(state, at)
    if int(record['stage']) >= 46:
        reconcile_scene(state, defs, record, at)
    if at >= record['expiresAt'] or int(state.get('areaId', 1)) != 1:
        return record
    stage = int(record['stage'])
    if stage not in STAGES or stage in (46, 47):
        return record
    # The first chapter's intro pans to foundation 198 rather than placing it.
    # Reconstruct the scene from the original asset IDs and calibrated positions.
    foundation, task, material = STAGES[stage]
    entities = state['world']['entities']
    existing = [e for e in entities if e.get('templateType') == 'building_task'
                and int(e.get('templateId', -1)) == foundation
                and int(e.get('position', {}).get('areaId', 1)) == 1]
    existing_work = any(str(j.get('taskTypeId')) == str(task)
                        and j.get('status') not in {'cancelled'}
                        and int(j.get('createdAt', 0)) >= int(record['startedAt'])
                        and int(j.get('position', {}).get('areaId', 0)) == 1
                        for j in state.get('workAreas', {}).values())
    if not existing and not existing_work:
        coords = scene_position(stage)
        ident = 'local-foundation-' + uuid.uuid4().hex
        entities.append({'id': ident, 'templateType': 'building_task', 'templateId': foundation,
                         'serverPersisted': True, 'localCreated': True,
                         'position': {'x': float(coords['x']), 'y': float(coords['y']), 'rotation': 0, 'areaId': 1},
                         'positionId': ident + '-position', 'riverRescueStage': stage})
        touch(state, at)
        if _V21_VERBOSE_RPC:
            print('[River Rescue] Foundation:', foundation, flush=True)
    reconcile_scene(state, defs, record, at)
    # Do not advertise a quest as already accepted while its intro is pending.
    # A legitimate native AddQuest, or actual building work, creates it below.
    return record


def resume_existing(state, defs, quests, at):
    """Repair an already active event on full load, never reset its deadline."""
    record = state.get(KEY)
    if not isinstance(record, dict) or int(state.get('areaId', 1)) != 1:
        return False
    if at >= int(record['expiresAt']):
        return False
    old_stage = int(record['stage'])
    # Migrate the last already committed V1.6 scene delta before changing it.
    if old_stage - 1 in record.get('completed', []):
        transition_delta(state, old_stage - 1)
    changed = False
    # Only contiguous, verified chapters can advance on login. This also
    # handles a disconnect between native CompleteQuest and FinishStory.
    for _ in range(6):
        stage = int(record['stage'])
        if stage not in STAGES or stage in record.get('completed', []):
            break
        if not all(s in record.get('completed', []) for s in range(42, stage)):
            break
        if verified_harvest(state, defs, stage, at) is None:
            break
        story = defs.item('story', stage)
        if (prior_completion(state, stage) is None
                and float(state.get('inventory', {}).get(str(story['questObjectId']), 0))
                    < float(story['questAmount'])):
            break
        commit_chapter(state, defs, quests, stage, at)
        changed = True
    stage = int(record['stage'])
    # Do not keep old active aliases in the quest list. Preserve their receipts.
    for done in record.get('completed', []):
        if any(chapter_id(q) == done for q in state.get('quests', [])):
            retire_chapter_quests(state, record, done, current_reply(state, quests, at), at)
            changed = True
    if stage in STAGES and stage not in record.get('completed', []):
        # Original chapter intro uses a type-12 Story Quest. Native material
        # type 10/11 can coexist but must not replace the story identity.
        if not any(story_id(q) == stage for q in state.get('quests', [])):
            story_quest(state, quests, stage, at)
            changed = True
        if record.get('introPending'):
            record['introPending'] = False
            changed = True
    if changed:
        touch(state, at)
        if _V21_VERBOSE_RPC:
            print('[RR V1.7] Login reconciliation:', old_stage, '->', stage, flush=True)
    return changed


def wire(state, at, status_reply=False):
    record = state.get(KEY)
    if not isinstance(record, dict):
        return None
    stage = int(record['stage'])
    expired = at >= int(record['expiresAt'])
    # 1 is active; status 0 starts the story intro. Status 1 requests the
    # native client's scene repair call, and 2 marks that call as processed.
    progress = 2 if expired or stage == 48 else 1
    # Native RedrawStoryQuests requires ProgressStatus=1 and StoryProgressStatus=1.
    story_status = 2 if expired or stage == 48 else (0 if stage == 42 and record.get('introPending') else 1)
    segment = int(state.get('user', {}).get('segmentId', 0) or 0)
    native_duration = NATIVE_DURATION.get(segment, 1555200)
    # Only the wire projection is shifted: actual start and expiry remain
    # canonical in the local record; no changes to segment or game tables.
    wire_start = min(at, int(record['expiresAt']) - native_duration)
    return {'StoryEventID': EVENT, 'ProgressStatus': progress,
            'StartTime': wire_start, 'StoryID': min(stage, 47),
            'StoryProgressStatus': story_status}


def status(state, defs, quests, data, at):
    if str(data.get('StoryEventID')) != str(EVENT):
        raise NotImplementedError('Only River Rescue event 9 is enabled')
    record = ensure(state, defs, quests, at)
    if record is None:
        raise ValueError('River Rescue requires Woodland and level 5')
    if _V21_VERBOSE_RPC:
        print('[River Rescue V5] StoryEventStatus:', wire(state, at, True), 'remaining=', max(0, int(record['expiresAt']) - at), flush=True)
    return {'result': {'StoryEventModel': wire(state, at, True)}}


def add(state, defs, quests, data, at):
    stage = chapter_id(data)
    if stage not in ALL_STAGES or (story_id(data) not in ALL_STAGES and not state.get(KEY)):
        return quests.add(state, data, at)
    record = ensure(state, defs, quests, at)
    if not record or at >= record['expiresAt'] or int(state.get('areaId', 0)) != 1:
        raise ValueError('River Rescue is not active in Woodland')
    if stage != int(record['stage']):
        if stage in record['completed']:
            prior = next((r['quest'] for r in state.get('completedQuests', {}).values()
                          if chapter_id(r.get('quest', {})) == stage
                          and str(r['quest'].get('questTypeId')) == str(data.get('questTypeId'))
                          and str(r['quest'].get('objectId')) == str(data.get('objectId'))), None)
            if prior is not None:
                return {'userQuest': copy.deepcopy(prior)}
            # A late native AddQuest after login recovery may use the other
            # authored quest type. Return a persistent completed alias only.
            kind = data.get('questTypeId')
            if type(kind) is int and kind in (10, 11, 12) and data.get('amount', 1) == 1:
                alias = {'id': 'local-quest-' + uuid.uuid4().hex,
                         'questTypeId': kind, 'objectId': str(data['objectId']),
                         'amount': 1, 'createdAt': at,
                         'villagerId': str(data.get('villagerId', ''))}
                state.setdefault('completedQuests', {})[alias['id']] = {
                    'quest': copy.deepcopy(alias), 'completedAt': at,
                    'response': current_reply(state, quests, at)}
                touch(state, at)
                return {'userQuest': alias}
        raise ValueError('River Rescue stages must be completed in order')
    if story_id(data) == stage:
        result = {'userQuest': copy.deepcopy(story_quest(state, quests, stage, at))}
    else:
        result = quests.add(state, data, at)
    if record.get('introPending'):
        record['introPending'] = False
        touch(state, at)
    if _V21_VERBOSE_RPC:
        print('[RR V1.7] Quest accepted:', stage, data.get('questTypeId'), flush=True)
    return result


def complete(state, defs, quests, data, at):
    ident = data.get('userQuestId')
    if not isinstance(ident, str):
        return quests.complete(state, data, at)
    completed = state.get('completedQuests', {})
    previous = completed.get(ident)
    quest = previous.get('quest', {}) if previous else next(
        (q for q in state.get('quests', []) if q.get('id') == ident), {})
    stage = chapter_id(quest)
    if stage not in STAGES or not state.get(KEY):
        return quests.complete(state, data, at)
    record = state[KEY]
    if stage in record.get('completed', []):
        return current_reply(state, quests, at)
    if (stage != int(record['stage']) or int(state.get('areaId', 0)) != 1
            or at >= int(record['expiresAt'])):
        raise ValueError('River Rescue stage is not active')
    if verified_harvest(state, defs, stage, at) is None:
        raise ValueError('Finish and harvest the original rescue task first')
    if story_id(quest) == stage:
        # The narrative quest is the authoritative chapter completion.
        return commit_chapter(state, defs, quests, stage, at, quest)
    # Native material quest (type 10/11) is an objective, not the outro.
    # Preserve the story quest so the native FinishStory sequence can run.
    if previous:
        return {'inventory': quests.inventory.list_items(state)}
    story_quest(state, quests, stage, at)
    return quests.complete(state, data, at)


def finish(state, defs, quests, data, at):
    raw = data.get('StoryID')
    if not str(raw).isdecimal() or int(raw) not in ALL_STAGES:
        raise NotImplementedError('Only River Rescue FinishStory is recovered')
    stage = int(raw)
    record = ensure(state, defs, quests, at)
    if record is None:
        raise ValueError('River Rescue is not active')
    result = {}
    if stage not in record.get('completed', []):
        if stage != int(record['stage']):
            raise ValueError('River Rescue stages must be completed in order')
        result = commit_chapter(state, defs, quests, stage, at)
    # FinishStory's original native parser reads the nested result. Keep
    # this stage's stable scene receipt on retries, even after area travel.
    result['result'] = {'StoryEventModel': wire(state, at, True),
                        **transition_delta(state, stage)}
    touch(state, at)
    return result


def _allowed_task(state, task, at):
    record = state.get(KEY)
    if not record or int(state.get('areaId', 0)) != 1:
        return False
    stage = int(record['stage'])
    done = set(record.get('completed', []))
    # Permanent reward buildings can be rebuilt after their chapter is earned.
    if task == STEAM_TASK and 45 in done:
        return True
    if task == 635 and 46 in done:
        return True
    if task == 604 and 47 in done:
        return True
    if at >= int(record['expiresAt']):
        return False
    if task == STEAM_TASK:
        return stage == 45
    return stage in STAGES and STAGES[stage][1] == task


def guard_work(state, service, data, at, quests=None):
    if service != 'ClientTaskService/StartBuildingTask':
        return
    task = data.get('taskTypeId')
    if task not in {v[1] for v in STAGES.values()} | {STEAM_TASK}:
        return
    if not _allowed_task(state, task, at):
        raise ValueError('River Rescue task is not enabled at this stage')
    record = state[KEY]
    stage = int(record['stage'])
    if task != STEAM_TASK and stage in STAGES and STAGES[stage][1] == task:
        # Do not charge a second time for a chapter already harvested.
        if quests is not None and verified_harvest(state, quests.defs, stage, at) is not None:
            raise ValueError('River Rescue task already harvested; finish the story or reload')
        if quests is not None:
            story_quest(state, quests, stage, at)
        if record.get('introPending'):
            record['introPending'] = False
            touch(state, at)


def place_chapter(state, buildings, data, at):
    raw = data.get('buildingTaskTypeId')
    if not str(raw).isdecimal() or int(raw) not in SCENE_FOUNDATIONS:
        return buildings.place(state, data)
    pos = buildings._position(state, data)
    if int(pos.get('areaId', 0)) != 1:
        raise ValueError('River Rescue belongs in Woodland')
    foundation = int(raw)
    record = state.get(KEY, {})
    stage = int(record.get('stage', 0))
    if stage not in STAGES or STAGES[stage][0] != foundation:
        raise ValueError('River Rescue foundation is not enabled at this stage')
    existing = [e for e in state['world']['entities']
                if e.get('templateType') == 'building_task'
                and str(e.get('templateId')) == str(foundation)
                and int(e.get('position', {}).get('areaId', 0)) == 1]
    if existing:
        return {'userBuildingTask': buildings._placement(existing[0])}
    result = buildings.place(state, data)
    ident = result['userBuildingTask'].get('userBuildingTaskId') or result['userBuildingTask'].get('id')
    entity = next((e for e in state['world']['entities'] if e.get('id') == ident), None)
    if entity:
        entity['riverRescueStage'] = stage
    return result


def guard_place(state, data, at):
    raw = data.get('buildingTaskTypeId')
    if not str(raw).isdecimal():
        return
    foundation = int(raw)
    mapping = {v[0]: v[1] for v in STAGES.values()}
    mapping[STEAM_FOUNDATION] = STEAM_TASK
    if foundation in mapping and not _allowed_task(state, mapping[foundation], at):
        raise ValueError('River Rescue foundation is not enabled at this stage')


def _adopt(state, defs, at, owner):
    record = state.get(KEY, {})
    if 45 not in record.get('completed', []) or not record.get('adoptionEarnedAt'):
        raise ValueError('Complete Cure Baby before adopting the family')
    if record.get('adoptedIds') is not None:
        return [], []
    # A prior import with the exact scene references is recognized, never duplicated.
    world = OriginalWorldRules(defs)
    rows = [r for r in defs.rows('wanderingVillagerSetItem') if str(r['wanderingVillagerSetId']) == '5']
    entities = state['world']['entities']
    by_ref = {e.get('refId'): e for e in entities if e.get('templateType') == 'villager_type'
              and e.get('refId') in {'WaterBabySister','WaterBaby1','WaterBaby2'}}
    people, created = [], []
    collection = state.setdefault('villagerCollection', {})
    positions = {}
    for row in defs.rows('seq_state_tablet_seasonal'):
        if str(row['id']) not in {'65','66','67'}:
            continue
        data = json.loads(row['dataJSON'])
        positions[data['villagerRefId']] = {'x': float(data['x']), 'y': float(data['y']), 'rotation': 0, 'areaId': 1}
    for row in sorted(rows, key=lambda x: int(x['villagerStartingVariation'])):
        seed = defs.item('villager_starting_variation', row['villagerStartingVariation'])
        base = defs.item('gachaVillager', row['gachaVillagerID'])
        ref = seed['refId']
        person = by_ref.get(ref)
        if person is None:
            kind = defs.item('villager_type', seed['villagerType'])
            age = int(seed['startAge'])
            skills = authored_adult_shields(defs, base, int(world.global_value('skill_slots_max')))
            if age < 13:
                skills = [item for item in skills if item['skillOriginType'] != 0]
            person = {'id': 'local-river-rescue-' + uuid.uuid4().hex, 'refId': ref,
                      'name': seed['name'], 'templateType': 'villager_type',
                      'templateId': int(kind['id']), 'serverPersisted': True,
                      'villagerBaseId': int(base['id']), 'collectionBaseId': int(base['id']),
                      'startingArea': 1, 'birthType': 0, 'specialType': int(seed['SpecialType']),
                      'energyLevel': int(kind['maxEnergy']), 'energyTimeStamp': at,
                      'startAge': age, 'bornAt': at, 'joinedVillageAt': at, 'updatedAt': at,
                      'pregnant': 'false', 'pregnancyTryCount': 0, 'pregnancyStartTime': 0,
                      'gender': int(seed['Gender']), 'xp': int(float(seed.get('Xp') or 0)),
                      'rarity': max(0, int(base['star']) - 1), 'shelterBedId': '',
                      'position': positions[ref], 'equipment': seed['equipment'],
                      'genetics': seed['genetics'], 'relations': [], 'skills': skills,
                      'wants': [], 'clothing': [], 'isCommunityVillager': 'false',
                      'retireAt': 0, 'retireEventID': 0, 'ownerUserId': str(owner),
                      'acquisitionKind': 'riverRescue'}
            entities.append(person)
            created.append(person)
        people.append(person)
        collection[base['id']] = max(2, int(collection.get(base['id'], 0)))
    for person in people:
        for sibling in people:
            if person is not sibling:
                add_relation(person, sibling, 3)
    expected = {'WaterBabySister', 'WaterBaby1', 'WaterBaby2'}
    if len(people) != 3 or {p.get('refId') for p in people} != expected:
        raise ValueError('River Rescue adoption must contain all three siblings')

    reserve_ids(state, str(owner), [])
    record['adoptedIds'] = [p['id'] for p in people]
    record['adoptedAt'] = at
    touch(state, at)
    if _V21_VERBOSE_RPC:
        print('[River Rescue] Family adopted:', [p['name'] for p in people], flush=True)
    return created, people


def spawn(state, defs, data, at, owner):
    group = str(data.get('wanderingVillagerSetId'))
    if group not in {'5', '6', '7'} or str(data.get('areaId')) != '1':
        raise NotImplementedError('Only the original River Rescue family is supported')
    if int(state.get('areaId', 0)) != 1:
        raise ValueError('River Rescue family belongs in Woodland')
    record = state.get(KEY, {})
    if 45 not in record.get('completed', []) or not record.get('adoptionEarnedAt'):
        raise ValueError('Finish Cure Baby first')
    # Original table groups all three in set 5; the follow-up sets 6/7 are empty.
    if group != '5':
        return {'villagers': [], 'skills': [], 'relations': [], 'wants': []}
    created, people = _adopt(state, defs, at, owner)
    from .native_ids import mappings
    outward, _ = mappings(state, str(owner))
    output = [copy.deepcopy(p) for p in created]
    world = OriginalWorldRules(defs)
    world.project_life_stages(output, at)
    world.project_rescued_residents(state, output)
    world.project_skills(output)
    for p in output:
        p['id'] = outward[p['id']]
        # The spawn parser applies the separate skills/relations arrays.
        p.pop('relations', None)
        p.pop('skills', None)
    return {'villagers': output,
            'skills': [{'villagerId': outward[p['id']], 'skillTypeId': int(s['skilltypeId']),
                        'skillOriginType': int(s['skillOriginType'])} for p in created for s in p['skills']],
            'relations': [{'villagerId': outward[p['id']], 'relativeVillagerId': outward[q['id']],
                           'relationship': 3} for p in created for q in people if p is not q],
            'wants': []}


def recover_adoption(state, defs, at, owner):
    # Login recovery for a disconnect after Cure Baby and before the spawn RPC.
    record = state.get(KEY, {})
    if record.get('adoptionEarnedAt') and record.get('adoptedIds') is None:
        _adopt(state, defs, at, owner)

# RIVER_RESCUE_V7
