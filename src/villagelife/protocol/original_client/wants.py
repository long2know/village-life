"""Persistent daily wishes and original food/water consumption."""
from __future__ import annotations
from collections.abc import MutableMapping
import copy
import json
import math
from decimal import Decimal
from functools import cached_property, lru_cache
from .daily import DailyLife, satisfy_wants
from .interactive import OriginalInteractiveRules
from .catalog import OriginalDefinitions
from .inventory import OriginalInventoryRules
from .retirement import active_retirements

RETIREMENT_WANTS = 'GenerateRetirementWants'

class OriginalWantRules:
    BASIC={'ClientWant/GenerateWaterWants':(1,6,'thirstIntervalSec'),
           'ClientWant/GenerateFoodWants':(2,107,'hungerIntervalSec')}
    CATEGORIES = {'GenerateFunWants': 3, 'GenerateFireWants': 4,
                  'GenerateShelterWants': 6, 'GenerateInteractiveWants': 8,
                  RETIREMENT_WANTS: 9}

    def __init__(self, definitions: OriginalDefinitions,
                 inventory: OriginalInventoryRules | None = None):
        self.defs = definitions
        self.inventory = inventory or OriginalInventoryRules(definitions)
        self.daily = DailyLife(definitions)
        self.interactive = OriginalInteractiveRules(definitions, self.inventory, self.daily)

    @cached_property
    def globals(self) -> dict:
        return self.daily.world.global_values

    @cached_property
    def fun_buildings(self) -> dict:
        activities = {row['id']:row for row in self.defs.rows('fun_activity')}
        return {int(row['id']):activities[row['funActivity']]
                for row in self.defs.rows('fun_building') if row['funActivity'] in activities}

    @cached_property
    def fun_building_materials(self):
        # Building variants can share an activity (e.g. Riverside Baby Hammock).
        # Its construction material, not the shared activity, identifies its area.
        return {int(row['id']): int(row.get('materialType', self.fun_buildings[int(row['id'])]['materialType']))
                for row in self.defs.rows('fun_building') if int(row['id']) in self.fun_buildings}

    @cached_property
    def fun_building_areas(self):
        materials = {int(row['id']): row for row in self.defs.rows('material_type')}
        return {i: int(materials[i].get('area', 0))
                for i in self.fun_building_materials.values() if i in materials}

    # WANTS_V4_5: regional wishes use the authored material area for both
    # fixed buildings and portable toys. Actual use of owned portable toys
    # remains unchanged. The client's wish bubble needs a real material asset.
    @cached_property
    def wish_materials(self):
        return {int(row['id']): row for row in self.defs.rows('material_type')}

    def fun_material_local(self, material, person):
        row = self.wish_materials.get(int(material))
        return row is not None and int(row.get('area', 0)) in {
            0, self.daily.world._area(person)}

    @staticmethod
    def has_wish_asset(row):
        # A missing field in a legacy extraction is not evidence of a bad
        # icon; an explicitly empty authored library is.
        return 'library' not in row or bool(str(row['library']).strip())

    def normal_fun_wish(self, row):
        if not self.has_wish_asset(row):
            return False
        i = int(row['id'])
        # WANTS_V4_6: event recipes can masquerade as ordinary construction
        # (Halloween 2 Summoning Circle and Ouija Board have seasonal=0).
        # Reject event wishes independently of ownership and recipe evidence.
        library = str(row.get('library', '')).lower().replace(chr(92), '/')
        if (i in {831, 1732, 1734}
                or int(row.get('seasonal', 0)) != 0
                or '/halloween/' in library
                or int(row.get('keysRequired', 0)) < 0
                or str(row.get('orderReference', '')) == '-1'):
            return False
        # orderReference=0 + level=0 identifies unfinished catalogue entries
        # unless a normal crafting/building reward or starter item proves use.
        if int(row.get('unlockLevel', 0)) == 0 and str(row.get('orderReference', '')) == '0':
            return (i in {132, 442, 755, 1564}
                    or bool(self.balance_production.get(i, set()).intersection({'1', '2'})))
        return True

    @cached_property
    def wish_fun_ids(self):
        return frozenset(int(row['id']) for row, _ in self.balance_fun)

    def valid_fun_wish(self, material, person):
        i = int(material)
        row = self.wish_materials.get(i)
        # Regional variants have identical Creche art/name, but the player
        # wants Creche as a wish only in Woodland. Actual use of an already
        # built regional Creche is not disabled.
        if self.daily.world._area(person) != 1 and (i in {442, 553, 755, 1564}
                or (row and 'creche' in str(row.get('library', '')).lower())):
            return False
        return (row is not None and i in self.wish_fun_ids
                and self.fun_material_local(i, person)
                and self.normal_fun_wish(row))

    def clear_foreign_fun_wants(self, state, at):
        # Reconcile foreign and invalid fun wishes across the entire roster,
        # not just the currently viewed village.
        people = {p['id']: p for p in self._actors(state)}
        wants = state.get('wants', [])
        if 'userLevelID' not in state.get('user', {}):
            return []
        available = self.base_wish_available_v2(state)
        by_area = {}
        for entity in state.get('world',{}).get('entities',[]):
            by_area.setdefault(self.daily.world._area(entity), []).append(entity)
        choices = {}
        def valid(w):
            ident = w['VillagerStringID']
            i = int(w['MaterialID'])
            if i not in available or not self.valid_fun_wish(i, people[ident]):
                return False
            if ident not in choices:
                person = people[ident]
                choices[ident] = set(self.balance_fun_choices(state, person, at, by_area.get(self.daily.world._area(person), [])))
            return i in choices[ident]
        removed = [w for w in wants if w.get('wantableCategoryType') == 3
                   and w.get('VillagerStringID') in people and not valid(w)]
        if not removed:
            return []
        ids = {w['WantId'] for w in removed}
        state['nextWantId'] = max(int(state.get('nextWantId', 1)),
                                  max(int(w['WantId']) for w in wants) + 1)
        wants[:] = [w for w in wants if w['WantId'] not in ids]
        remaining = {w['VillagerStringID'] for w in wants if w.get('wantableCategoryType') == 3}
        for w in removed:
            ident = w['VillagerStringID']
            key = f'{ident}:3'
            generated = state.get('wantsV4GeneratedAt', {})
            # Permit replacement of an invalid wish, but never reset real
            # satisfaction/cooldown clocks or a newer valid generation.
            if ident not in remaining and generated.get(key) == w.get('updatedAt'):
                generated.pop(key, None)
        state['revision'] = int(state.get('revision', 0)) + 1
        state['updatedAt'] = at
        return removed

    def clear_unrenderable_food_wants(self, state, at):
        wants = state.get('wants', [])
        if 'userLevelID' not in state.get('user', {}):
            return []
        allowed = set(self.balance_food(state, []))
        removed = [w for w in wants if w.get('wantableCategoryType') == 2
                   and int(w['MaterialID']) not in allowed]
        if not removed:
            return []
        ids = {w['WantId'] for w in removed}
        state['nextWantId'] = max(int(state.get('nextWantId', 1)),
                                  max(int(w['WantId']) for w in wants) + 1)
        wants[:] = [w for w in wants if w['WantId'] not in ids]
        for w in removed:
            ident = w['VillagerStringID']
            key = f'{ident}:2'
            generated = state.get('wantsV4GeneratedAt', {})
            if not any(x.get('VillagerStringID') == ident and x.get('wantableCategoryType') == 2 for x in wants):
                if generated.get(key) == w.get('updatedAt'):
                    generated.pop(key, None)
        state['revision'] = int(state.get('revision', 0)) + 1
        state['updatedAt'] = at
        return removed

    def _fun_target(self, state: dict, actor: dict, area_entities: list[dict], at: int) -> int | None:
        delay = int(self.globals.get('funWantDelay', 6400))
        if at - int(state.get('createdAt', 0)) < delay:
            return None
        if at - state.get('needSatisfiedAt', {}).get(actor['id'] + ':3', -delay) < delay:
            return None
        owned = {item['templateId'] for item in area_entities if item.get('templateType') == 'fun_building'
                 and item.get('amount', 1) > 0}
        kind = self.daily.world.current_villager_type(actor, at)
        kind_id = str(kind.get('id', actor['templateId']))
        eligible = {ident:activity for ident,activity in self.fun_buildings.items()
                    if kind_id in self.daily.groups.get(activity['usedBy'], ())
                    and self.fun_material_local(self.fun_building_materials[ident], actor)}
        # Owned and usable fun buildings let the native idle animation run.
        # Asking for those same buildings would prevent autonomous play.
        if not eligible or owned.intersection(eligible) or actor.get('xp', 0) >= self.daily.xp_cap(state):
            return None
        level = int(state['user']['userLevelID'])
        preferred = int(self.globals.get('startingFunWantMaterialTypeId', 132))
        choices = []
        for ident in eligible:
            material = self.defs.item('material_type', self.fun_building_materials[ident])
            if (int(material['area']) in {0, self.daily.world._area(actor)} and not int(material['seasonal'])
                    and int(material['unlockLevel']) <= level
                    and material['categoryId'] == '35'
                    and self.valid_fun_wish(int(material['id']), actor)):
                choices.append((int(material['id']) != preferred, int(material['unlockLevel']), int(material['id'])))
        return min(choices)[2] if choices else None

    def shelter_want_age(self) -> int:
        return max(5, int(self.globals.get('villager_wants_shelter_at_age', 5)))

    @cached_property
    def shelter_materials(self):
        return {int(row['materialType']): self.defs.item('material_type', row['materialType'])
                for row in self.defs.rows('building_type') if row.get('entityRef') == 'shelter'}

    def _default_shelter(self, state):
        level = int(state.get('user', {}).get('userLevelID', 1))
        choices = [ident for ident, row in self.shelter_materials.items()
                   if int(row.get('area', 0)) in {0, state['areaId']}
                   and int(row.get('unlockLevel', 0)) <= level
                   and int(row.get('seasonal', 0)) == 0]
        if choices:
            return min(choices, key=lambda ident:(
                int(self.shelter_materials[ident].get('area', 0)) != state['areaId'],
                int(self.shelter_materials[ident].get('unlockLevel', 0)), ident))
        return 131 if state['areaId'] == 1 else None

    def clear_ineligible_shelter_wants(self, state: dict, at: int) -> None:
        too_young = {person['id'] for person in self._actors(state)
                     if self.daily.world.current_age(person, at) < self.shelter_want_age()}
        wants = state.get('wants', [])
        wants[:] = [want for want in wants if want.get('wantableCategoryType') != 6
                    or want.get('VillagerStringID') not in too_young]

    def _target(self, state: dict, actor: dict, category: int,
                area_entities: list[dict], actors: list[dict], at: int) -> int | None:
        if category == 3:
            return self._fun_target(state, actor, area_entities, at)
        if category == 8:
            options = self.interactive.available(state, actor, actors, at)
            return int(options[0]['materialType']) if options else None
        if self.daily.world.current_age(actor, at) < int(self.globals.get('villager_wants_shelter_at_age', 4)):
            return None
        if category == 6:
            if self.daily.world.current_age(actor, at) < self.shelter_want_age():
                return None
            sheltered = any(bed.get('id') == actor.get('shelterBedId')
                            and bed.get('villagerId') == actor['id']
                            for home in area_entities if home.get('templateType') == 'shelter'
                            for bed in home.get('beds', []))
            return None if sheltered else self._default_shelter(state)
        fires = [entity for entity in area_entities if entity.get('templateType') == 'fire_type']
        if any(fire.get('isBurning') and fire.get('endsAt', 0) > at for fire in fires):
            return None
        if fires:
            return int(self.defs.item('fire_type', fires[0]['templateId'])['MaterialTypeID'])
        return 201

    # WANTS_HAPPINESS_V1: six outstanding wishes per person, not per village.
    MAX_WANTS_PER_PERSON = 6
    BASIC_CATEGORY_CAP = {1: 1, 2: 3, 3: 3}

    def has_want_slot(self, state, person_id):
        return sum(w.get('VillagerStringID') == person_id
                   for w in state.get('wants', [])) < self.MAX_WANTS_PER_PERSON

    def _append(self, state: dict, actor: dict, category: int, material: int, at: int) -> None:
        wants = state.setdefault('wants', [])
        ident = max(int(state.get('nextWantId', 1)),
                    max((int(row['WantId']) for row in wants), default=0) + 1)
        state['nextWantId'] = ident + 1
        wants.append({'WantId': ident, 'VillagerStringID': actor['id'], 'MaterialID': material,
                      'wantableCategoryType': category, 'updatedAt': at})

    @cached_property
    def food_definitions(self) -> dict[int, dict]:
        parents = {row['id']: row['parentId'] for row in self.defs.rows('material_category')}
        food_categories = {'41'}
        while True:
            children = {ident for ident, parent in parents.items() if parent in food_categories}
            if children <= food_categories:
                break
            food_categories.update(children)
        return {int(row['id']): row for row in self.defs.rows('material_type')
                if row.get('categoryId') in food_categories}

    def _food_choices(self, state: dict) -> list[int]:
        level = int(state.get('user', {}).get('userLevelID', 1))
        return sorted(ident for ident, row in self.food_definitions.items()
                      if state['inventory'].get(str(ident), 0) >= 1
                      and int(row.get('area', 0)) in {0, state['areaId']}
                      and int(row.get('unlockLevel', 0)) <= level
                      and int(row.get('seasonal', 0)) == 0)

    @cached_property
    def food_sources(self):
        rewards = {}
        for row in self.defs.rows('reward_set_item'):
            ident = int(row['materialType'])
            if (ident in self.food_definitions and float(row['quantity']) > 0
                    and float(row['chance']) > 0):
                rewards.setdefault(row['setId'], set()).add(ident)
        tasks = {row['id']: rewards.get(row['rewardSet'], set()) for row in self.defs.rows('task')}
        return {int(row['id']): tasks.get(row['task'], set()) for row in self.defs.rows('material_source')}

    def _default_food(self, state, stocked):
        if stocked:
            return 107 if 107 in stocked else stocked[0]
        level = int(state.get('user', {}).get('userLevelID', 1))
        sources = {ident for entity in state['world']['entities']
                   if entity.get('templateType') == 'material_source'
                   and self.daily.world._area(entity) == state['areaId']
                   for ident in self.food_sources.get(entity['templateId'], ())}
        choices = [ident for ident in sources
                   if int(self.food_definitions[ident].get('area', 0)) in {0, state['areaId']}
                   and int(self.food_definitions[ident].get('unlockLevel', 0)) <= level
                   and int(self.food_definitions[ident].get('seasonal', 0)) == 0]
        if choices:
            return min(choices, key=lambda ident:(int(self.food_definitions[ident].get('unlockLevel', 0)),ident))
        # Retain the normal opening default when tiny fixtures have no sources;
        # never request a Woodland-only food in another village.
        original = self.food_definitions.get(107)
        return 107 if original is not None and int(original.get('area', 1)) in {0,state['areaId']} else None

    # BALANCED_WANTS_V1
    # WANTS_V4_3: balance food families and report acquired toy satisfaction.
    # WANTS_V4_2: build the wish catalogue from authored definitions, not
    # today's inventory, learned recipes or already placed production objects.
    @cached_property
    def balance_production(self):
        rewards = {}
        for row in self.defs.rows('reward_set_item'):
            if float(row['quantity']) > 0 and float(row['chance']) > 0:
                rewards.setdefault(str(row['setId']), set()).add(int(row['materialType']))
        result = {}
        for task in self.defs.rows('task'):
            kind = str(task.get('taskType', ''))
            if kind not in {'1', '2', '3', '4', '8', '9'}:
                continue
            for ident in rewards.get(str(task.get('rewardSet')), ()):
                result.setdefault(ident, set()).add(kind)
        return result

    @cached_property
    def balance_fun(self):
        # Do not restrict the catalogue to craftable category 20/35. The
        # authored fun_activity table is the actual list of usable activities.
        materials = {int(row['id']): row for row in self.defs.rows('material_type')}
        portable = [(materials[ident], activity) for activity in self.defs.rows('fun_activity')
                    if str(activity['id']) not in self.balance_building_activities
                    and (ident := int(activity['materialType'])) > 0 and ident in materials
                    and ident not in self.fun_building_areas]
        buildings = [(materials[material], self.fun_buildings[ident])
                     for ident, material in self.fun_building_materials.items() if material in materials]
        return tuple(portable + buildings)

    @cached_property
    def balance_area_levels(self):
        from .areas import AreaRules
        materials = {str(row['id']): row for row in self.defs.rows('material_type')}
        return {area: int(materials[marker]['unlockLevel'])
                for area, marker in AreaRules.MATERIAL_MARKERS.items()
                if marker in materials and 'unlockLevel' in materials[marker]}

    def balance_areas(self, state):
        # The village level alone does not unlock travel or its food sources.
        maximum = max(1, min(3, int(state['user'].get('maxAreaId', 1))))
        initialized = set(int(a) for a in state.get('initializedAreas', [1]))
        return {0, 1} | (initialized & set(range(1, maximum+1)))

    def balance_material(self, state, row):
        # Locked recipes with normal nonnegative key requirements are valid.
        # Negative keys and seasonal items are special acquisitions, not
        # ordinary level-unlocks. Already owned items are handled separately.
        level = int(state['user']['userLevelID'])
        return (int(row.get('area', 0)) in self.balance_areas(state)
                and int(row.get('seasonal', 0)) == 0
                and 0 <= int(row.get('unlockLevel', 0)) <= level
                and int(row.get('keysRequired', 0)) >= 0)

    def balance_busy(self, state, at):
        from villagelife.persistence.history import active_work
        return {job.get('villagerId') for job in active_work(state)
                if job.get('status') == 'working' and int(job.get('completionTime', 0)) > at}

    @cached_property
    def balance_source_food(self):
        # Catalogue-wide sources, even when the map has not been seeded yet.
        return frozenset(i for items in self.food_sources.values() for i in items)

    # WANTS_BASE_GAME_V2: original ordinary technology tree + verified icon files.
    @cached_property
    def base_wish_catalog_v2(self):
        return {16: 'assets/graphics/environment/resource_types/blackberry.swf', 17: 'assets/graphics/environment/resource_types/almond.swf', 18: 'assets/graphics/environment/resource_types/hazelnut.swf', 19: 'assets/graphics/environment/resource_types/mushroom.swf', 22: 'assets/graphics/environment/resource_types/apple.swf', 23: 'assets/graphics/environment/resource_types/pear.swf', 24: 'assets/graphics/environment/resource_types/orange.swf', 27: 'assets/graphics/environment/resource_types/dace.swf', 28: 'assets/graphics/environment/resource_types/bream.swf', 29: 'assets/graphics/environment/resource_types/eel.swf', 30: 'assets/graphics/environment/resource_types/zander.swf', 31: 'assets/graphics/environment/resource_types/pike.swf', 32: 'assets/graphics/environment/resource_types/perch.swf', 33: 'assets/graphics/environment/resource_types/roach.swf', 34: 'assets/graphics/environment/resource_types/salmon.swf', 35: 'assets/graphics/environment/resource_types/brown_trout.swf', 36: 'assets/graphics/environment/resource_types/rainbow_trout.swf', 37: 'assets/graphics/environment/resource_types/pond_snail.swf', 38: 'assets/graphics/environment/resource_types/shrimp.swf', 39: 'assets/graphics/environment/resource_types/bleak.swf', 40: 'assets/graphics/environment/resource_types/tench.swf', 41: 'assets/graphics/environment/resource_types/crayfish.swf', 42: 'assets/graphics/environment/resource_types/potato.swf', 43: 'assets/graphics/environment/resource_types/cabbage.swf', 44: 'assets/graphics/environment/resource_types/carrot.swf', 45: 'assets/graphics/environment/resource_types/onion.swf', 47: 'assets/graphics/environment/resource_types/corn.swf', 48: 'assets/graphics/environment/resource_types/wheat.swf', 49: 'assets/graphics/environment/resource_types/rice.swf', 52: 'assets/graphics/environment/resource_types/lettuce.swf', 53: 'assets/graphics/environment/resource_types/tomato.swf', 54: 'assets/graphics/environment/resource_types/cucumber.swf', 55: 'assets/graphics/environment/resource_types/celery.swf', 56: 'assets/graphics/environment/resource_types/garlic.swf', 57: 'assets/graphics/environment/resource_types/hunting_squirrel.swf', 58: 'assets/graphics/environment/resource_types/hunting_pigeon.swf', 59: 'assets/graphics/environment/resource_types/hunting_hedgehog.swf', 60: 'assets/graphics/environment/resource_types/hunting_rabbit.swf', 61: 'assets/graphics/environment/resource_types/hunting_hare.swf', 62: 'assets/graphics/environment/resource_types/hunting_pheasant.swf', 63: 'assets/graphics/environment/resource_types/hunting_grouse.swf', 64: 'assets/graphics/environment/resource_types/hunting_capercaillie.swf', 65: 'assets/graphics/environment/resource_types/hunting_peacock.swf', 66: 'assets/graphics/environment/resource_types/hunting_quail.swf', 67: 'assets/graphics/environment/resource_types/hunting_fallow_deer.swf', 68: 'assets/graphics/environment/resource_types/hunting_red_deer.swf', 69: 'assets/graphics/environment/resource_types/hunting_reindeer.swf', 70: 'assets/graphics/environment/resource_types/hunting_elk.swf', 71: 'assets/graphics/environment/resource_types/hunting_boar.swf', 107: 'assets/graphics/environment/resource_types/strawberry.swf', 108: 'assets/graphics/environment/resource_types/grapes.swf', 109: 'assets/graphics/environment/resource_types/gooseberry.swf', 110: 'assets/graphics/environment/resource_types/blueberry.swf', 115: 'assets/graphics/environment/resource_types/raspberry.swf', 132: 'assets/graphics/environment/fun_buildings/dance_mat.swf', 136: 'assets/graphics/environment/resource_types/flute.swf', 137: 'assets/graphics/environment/resource_types/bongoes.swf', 187: 'assets/graphics/environment/fun_buildings/yoga_mat.swf', 188: 'assets/graphics/environment/fun_buildings/fencing_dummy.swf', 189: 'assets/graphics/environment/fun_buildings/sun_lounger.swf', 190: 'assets/graphics/environment/fun_buildings/sand_pit.swf', 191: 'assets/graphics/environment/fun_buildings/paddling_pool.swf', 192: 'assets/graphics/environment/fun_buildings/easel.swf', 193: 'assets/graphics/environment/fun_buildings/potters_wheel.swf', 194: 'assets/graphics/environment/fun_buildings/stage.swf', 195: 'assets/graphics/environment/fun_buildings/tree_slide.swf', 196: 'assets/graphics/environment/fun_buildings/fish_pond.swf', 197: 'assets/graphics/environment/fun_buildings/rope_swing.swf', 198: 'assets/graphics/environment/fun_buildings/climbing_frame.swf', 199: 'assets/graphics/environment/fun_buildings/punching_bag.swf', 200: 'assets/graphics/environment/fun_buildings/tetherball.swf', 211: 'assets/graphics/environment/resource_types/skipping_rope.swf', 212: 'assets/graphics/environment/resource_types/juggling_clubs.swf', 214: 'assets/graphics/environment/resource_types/lyre.swf', 215: 'assets/graphics/environment/resource_types/knitting.swf', 217: 'assets/graphics/environment/resource_types/yoyo.swf', 218: 'assets/graphics/environment/resource_types/writing_pen_and_paper.swf', 219: 'assets/graphics/environment/resource_types/hackysack.swf', 220: 'assets/graphics/environment/resource_types/bagpipes.swf', 221: 'assets/graphics/environment/resource_types/xylophone.swf', 222: 'assets/graphics/environment/resource_types/hulahoop.swf', 223: 'assets/graphics/environment/resource_types/batandball.swf', 224: 'assets/graphics/environment/resource_types/panpipes.swf', 369: 'assets/graphics/environment/resource_types/reading_book.swf', 441: 'assets/graphics/environment/resource_types/rattle.swf', 442: 'assets/graphics/environment/fun_buildings/baby_creche.swf', 671: 'assets/graphics/environment/resource_types/cauliflower.swf', 672: 'assets/graphics/environment/resource_types/broccoli.swf', 673: 'assets/graphics/environment/resource_types/turnips.swf', 755: 'assets/graphics/environment/fun_buildings/baby_creche.swf', 862: 'assets/graphics/environment/resource_types/rattle.swf', 986: 'assets/graphics/environment/fun_buildings/baby_bouncer.swf', 987: 'assets/graphics/environment/resource_types/teddy_bear.swf', 1050: 'assets/graphics/environment/fun_buildings/abacus.swf', 1051: 'assets/graphics/environment/fun_buildings/building_bricks.swf', 1052: 'assets/graphics/environment/fun_buildings/blackboard.swf', 1159: 'assets/graphics/environment/fun_buildings/baby_bouncer.swf', 1160: 'assets/graphics/environment/resource_types/teddy_bear.swf', 1463: 'assets/graphics/environment/resource_types/birds_eggs.swf', 1464: 'assets/graphics/environment/resource_types/cherry_tree.swf', 1465: 'assets/graphics/environment/resource_types/cashews.swf', 1466: 'assets/graphics/environment/resource_types/chickweed.swf', 1467: 'assets/graphics/environment/resource_types/plum_tree.swf', 1468: 'assets/graphics/environment/resource_types/pistachios.swf', 1469: 'assets/graphics/environment/resource_types/nectarines.swf', 1470: 'assets/graphics/environment/resource_types/honey.swf', 1471: 'assets/graphics/environment/resource_types/black_walnuts.swf', 1472: 'assets/graphics/environment/resource_types/grapefruit_tree.swf', 1473: 'assets/graphics/environment/resource_types/maple_syrup.swf', 1474: 'assets/graphics/environment/resource_types/elderberry.swf', 1503: 'assets/graphics/environment/resource_types/puppets.swf', 1504: 'assets/graphics/environment/resource_types/hobby_horse.swf', 1506: 'assets/graphics/environment/resource_types/curved_horn.swf', 1507: 'assets/graphics/environment/resource_types/golf.swf', 1508: 'assets/graphics/environment/fun_buildings/rock_climbing.swf', 1511: 'assets/graphics/environment/fun_buildings/archery.swf', 1512: 'assets/graphics/environment/fun_buildings/maypole.swf', 1513: 'assets/graphics/environment/fun_buildings/ball_pit.swf', 1564: 'assets/graphics/environment/fun_buildings/baby_creche.swf', 1565: 'assets/graphics/environment/resource_types/rattle.swf', 1566: 'assets/graphics/environment/resource_types/teddy_bear.swf', 1567: 'assets/graphics/environment/fun_buildings/baby_bouncer.swf', 1577: 'assets/graphics/environment/resource_types/jack_box.swf', 1578: 'assets/graphics/environment/fun_buildings/baby_slide.swf', 1579: 'assets/graphics/environment/resource_types/crawling_tunnel.swf', 1580: 'assets/graphics/environment/fun_buildings/baby_rocker.swf', 2099: 'assets/graphics/environment/fun_buildings/baby_bath.swf', 2100: 'assets/graphics/environment/resource_types/baby_bib.swf', 2101: 'assets/graphics/environment/fun_buildings/sandpit.swf', 2102: 'assets/graphics/environment/fun_buildings/baby_pirate_playpen.swf', 2103: 'assets/graphics/environment/resource_types/finger_painting.swf', 2104: 'assets/graphics/environment/resource_types/baby_chew.swf', 2105: 'assets/graphics/environment/fun_buildings/baby_bouncer_chair.swf', 2106: 'assets/graphics/environment/fun_buildings/baby_play_log.swf', 2107: 'assets/graphics/environment/resource_types/baby_walker.swf', 2108: 'assets/graphics/environment/resource_types/toy_rabbit.swf'}

    def base_wish_material_v2(self, state, row):
        i = int(row['id'])
        return (self.base_wish_catalog_v2.get(i) == row.get('library')
                and i in self.base_wish_catalog_v2
                and self.balance_material(state, row))

    @cached_property
    def base_wish_routes_v2(self):
        # Only production tasks actually attached to a native game interaction.
        gather = {}
        for row in self.defs.rows('material_source'):
            gather.setdefault(str(row['task']), set()).add(int(row['id']))
        tables = {k: {str(r['taskId']) for r in self.defs.rows(t)}
                  for k, t in [('1','crafting_task'), ('4','farming_task'),
                               ('8','fishing_task'), ('9','HuntingTask')]}
        builds = {str(r['taskId']): str(r['buildingType'])
                  for r in self.defs.rows('building_task') if str(r.get('linkedEvent','0')) == '0'}
        building_types = {str(r['id']): r for r in self.defs.rows('building_type')}
        rewards = {}
        for row in self.defs.rows('reward_set_item'):
            if float(row['quantity']) > 0:
                rewards.setdefault(str(row['setId']), []).append(row)
        routes = {}
        for task in self.defs.rows('task'):
            k, t = str(task['taskType']), str(task['id'])
            outputs = rewards.get(str(task['rewardSet']), [])
            if not outputs or any(float(row['chance']) != 1 for row in outputs):
                continue
            if k == '3' and t in gather:
                extra = frozenset(gather[t])
            elif k == '2' and t in builds:
                b = building_types.get(builds[t], {})
                if b.get('entityRef') != 'fun_building':
                    continue
                extra = int(b['materialType'])
            elif k in tables and t in tables[k]:
                extra = str(task['workAreaType']) if k == '1' else None
            else:
                continue
            for row in outputs:
                i = int(row['materialType'])
                if i not in self.base_wish_catalog_v2 or (k == '2' and i != extra):
                    continue
                routes.setdefault(i, []).append((k, extra))
        return routes

    def base_wish_available_v2(self, state):
        # Shared food inventory; sources may be in any unlocked region.
        # A normal recipe need not have been learned and its costs need not
        # already be stocked. Equipment must exist for its production action.
        areas = self.balance_areas(state) - {0}
        sources, workshops, farms, fish, hunt = {}, {}, set(), set(), set()
        for e in state.get('world', {}).get('entities', []):
            area = self.daily.world._area(e)
            if area not in areas:
                continue
            kind = e.get('templateType')
            if kind == 'material_source':
                sources.setdefault(area, set()).add(int(e['templateId']))
            elif kind == 'workshop':
                try:
                    workshop = self.defs.item('workshop', e['templateId'])
                except KeyError:
                    continue
                workshops.setdefault(area, set()).update(str(workshop['tableIDs']).split(','))
            elif kind == 'farming_plot':
                farms.add(area)
            elif kind == 'fishing_boat':
                fish.add(area)
            elif kind == 'HuntingSledType':
                hunt.add(area)
        result = set()
        for i, library in self.base_wish_catalog_v2.items():
            row = self.wish_materials.get(i)
            if row is None or not self.base_wish_material_v2(state, row):
                continue
            local = int(row.get('area', 0))
            destinations = {local} if local else areas
            if state.get('inventory', {}).get(str(i), 0) >= 1:
                result.add(i)
                continue
            for k, extra in self.base_wish_routes_v2.get(i, ()):
                if any((k == '3' and bool(sources.get(a,set()) & extra))
                       or (k == '1' and extra in workshops.get(a,set()))
                       or (k == '2')
                       or (k == '4' and a in farms)
                       or (k == '8' and a == 2 and a in fish)
                       or (k == '9' and a == 3 and a in hunt)
                       for a in destinations & areas):
                    result.add(i)
                    break
        return result


    def balance_food(self, state, entities):
        return sorted(self.base_wish_available_v2(state) & self.food_definitions.keys())

    @cached_property
    def balance_building_activities(self):
        return frozenset(str(row['funActivity']) for row in self.defs.rows('fun_building'))

    def balance_fun_choices(self, state, person, at, entities):
        kind = str(self.daily.world.current_villager_type(person, at)['id'])
        owned = self.owned_fun_v4(state, person, at, entities)
        result = set()
        for row, activity in self.balance_fun:
            i = int(row['id'])
            if kind not in self.daily.groups.get(activity['usedBy'], ()):
                continue
            # Do not ask for toys or buildings belonging to another region.
            # This does not prevent actual use of owned portable items.
            if not self.valid_fun_wish(i, person):
                continue
            if i in owned:
                result.add(i)
                continue
            eligibility_state = state
            if str(activity['id']) in self.balance_building_activities:
                eligibility_state = {**state, 'areaId': self.daily.world._area(person)}
            if not self.balance_material(eligibility_state, row):
                continue
            # For normal level-gated activities no production check is needed.
            # Level-zero activities need evidence of ordinary production or
            # be an authored starter/normal special item, not an event prize.
            if (int(row.get('unlockLevel', 0)) > 0
                    or self.balance_production.get(i, set()).intersection({'1', '2'})
                    or i in {132, 442, 755, 1564}):
                result.add(i)
        return sorted(result & self.base_wish_available_v2(state))


    def balance_choose(self, state, person, category, choices,
                       at, people, fresh_only=False):
        if not choices:
            return None

        key = f'{person["id"]}:{category}'
        history = state.setdefault("wantsV4MaterialHistory", {}).setdefault(key, {})
        counts = {}
        for w in state.get("wants", []):
            if w.get("wantableCategoryType") != category:
                continue
            if w.get("VillagerStringID") not in people:
                continue
            i = int(w["MaterialID"])
            counts[i] = counts.get(i, 0) + 1

        level = int(state["user"]["userLevelID"])

        def rank(i):
            row = self.defs.item("material_type", i)
            return (
                history.get(str(i), 0),
                counts.get(i, 0),
                int(row.get("unlockLevel", 0)) != level,
                i
            )

        if category == 2:
            # Include every eligible material, but spread outstanding requests
            # across food families instead of repeatedly selecting low-ID fruit.
            # Original material_category 9 = Plants. Per-person item history
            # still rotates through all eligible crops, fruit, meat and fish.
            families = {i: str(self.food_definitions[i].get('categoryId', '41'))
                        for i in choices}
            family_counts = {}
            for i, count in counts.items():
                row = self.food_definitions.get(i)
                if row is not None:
                    family = str(row.get('categoryId', '41'))
                    family_counts[family] = family_counts.get(family, 0) + count
            def food_rank(i):
                family = families[i]
                return (family_counts.get(family, 0), history.get(str(i), 0),
                        counts.get(i, 0),
                        int(self.food_definitions[i].get('unlockLevel', 0)) != level,
                        family != '9', i)
            chosen = min(choices, key=food_rank)
        else:
            chosen = min(choices, key=rank)
        history[str(chosen)] = at
        state.setdefault("balanceLastMaterial", {})[key] = chosen
        return chosen

    # AUTONOMOUS_FUN_V3: native idle play is suppressed by an outstanding
    # wish for the same already built object. Keep locked/new wishes intact.
    def usable_fun_materials(self, person, at, entities):
        kind = str(self.daily.world.current_villager_type(person, at)['id'])
        result = set()
        for entity in entities:
            if entity.get('templateType') != 'fun_building' or float(entity.get('amount', 1)) <= 0:
                continue
            ident = int(entity['templateId'])
            activity = self.fun_buildings.get(ident)
            if (activity and self.daily.world._area(entity) == self.daily.world._area(person)
                    and kind in self.daily.groups.get(activity['usedBy'], ())):
                material = self.fun_building_materials[ident]
                if self.fun_material_local(material, person):
                    result.add(material)
        return result


    def clear_owned_fun_wants(self, state, at, materials=None):
        if materials is None:
            self.clear_foreign_fun_wants(state, at)
            self.clear_unrenderable_food_wants(state, at)
        entities = state["world"]["entities"]
        people = {p["id"]: p for p in self._actors(state)}
        kept = []
        satisfied = []
        # V4.6: a play wish for an already-owned toy is fulfilled by a real
        # PerformFunActivity, not by inventory polling. Acquisition wishes
        # continue to be satisfied on crafting/building as in V4.5.
        play_ids = {str(i) for i in state.get('babyPlayWishIds', [])}
        live_play_ids = {str(w['WantId']) for w in state.get('wants', [])
                         if str(w['WantId']) in play_ids}
        if play_ids != live_play_ids:
            state['babyPlayWishIds'] = sorted(live_play_ids)
        for want in state.get("wants", []):
            person = people.get(want.get("VillagerStringID"))
            if (want.get("wantableCategoryType") == 3 and person
                    and str(want['WantId']) not in live_play_ids
                    and (materials is None or int(want["MaterialID"]) in materials)):
                area = self.daily.world._area(person)
                local = [e for e in entities
                         if self.daily.world._area(e) == area]
                owned = self.owned_fun_v4(state, person, at, local)
                if int(want["MaterialID"]) in owned:
                    key = f'{person["id"]}:3'
                    state.setdefault("wantsV4GeneratedAt", {})[key] = at
                    state.setdefault("wantsV41FunSatisfiedAt", {})[key] = at
                    state.setdefault("needSatisfiedAt", {})[key] = at
                    satisfied.append({'WantId': want['WantId'], 'VillagerStringID': person['id']})
                    continue
            kept.append(want)
        if satisfied:
            state["wants"] = kept
            state["revision"] = int(state.get("revision", 0)) + 1
            state["updatedAt"] = at
        # No XP, energy or inventory changes here; actual native play handles them.
        return satisfied


    # WANTS_V4
    def wish_interval_v4(self, state, category):
        keys = {
            1: ("WantIntervalDrink", 600),
            2: ("WantIntervalFood", 900),
            3: ("WantIntervalFun", 28800)
        }
        key, default = keys[category]
        level = int(state["user"]["userLevelID"])
        multiplier = next(
            (float(r.get("WantIntervalMultiplier", 1))
             for r in self.defs.rows("user_level")
             if int(r["levelNumber"]) == level), 1
        )
        return max(1, int(float(self.globals.get(key, default)) * multiplier))

    def owned_fun_v4(self, state, person, at, entities):
        owned = self.usable_fun_materials(person, at, entities)
        kind = str(self.daily.world.current_villager_type(person, at)["id"])
        buildings = self.balance_building_activities
        for activity in self.defs.rows("fun_activity"):
            if str(activity["id"]) in buildings:
                continue
            if kind not in self.daily.groups.get(activity["usedBy"], ()):
                continue
            i = int(activity["materialType"])
            if i > 0 and i not in self.fun_building_areas and state["inventory"].get(str(i), 0) > 0:
                owned.add(i)
        # A permanent toy/building satisfies ownership of its authored base,
        # even if an old save has a zero base mirror after the last normal use.
        for row in self.defs.rows('material_upsell'):
            base, premium = int(row['materialType']), int(row['upsellMaterialType'])
            if base > 0 and premium in owned:
                owned.add(base)
        return owned

    def balance_generate(self, state, category, at):
        if category == 3:
            self.clear_owned_fun_wants(state, at)

        wishes = state.setdefault("wants", [])
        area = int(state["areaId"])
        by_area = {}
        for e in state['world']['entities']:
            by_area.setdefault(self.daily.world._area(e), []).append(e)
        entities = by_area.get(area, [])
        people = {p['id']: p for p in entities if p.get('templateType') == 'villager_type'}
        if category == 3:
            # Native iOS may only ask for GenerateFunWants in the current
            # village. Maintain babies' wishes in every unlocked region.
            for region in self.balance_areas(state) - {0, area}:
                for p in by_area.get(region, []):
                    if p.get('templateType') == 'villager_type' and self.daily.in_group(p, '6', at):
                        people[p['id']] = p
        play_ids = {str(i) for i in state.get('babyPlayWishIds', [])}
        busy = self.balance_busy(state, at)
        interval = self.wish_interval_v4(state, category)
        food = self.balance_food(state, entities) if category == 2 else []
        if category == 2:
            # Outstanding and new food wishes stay in the villager's own area,
            # even when another unlocked area's food is still in the pantry.
            food = [i for i in food
                    if int(self.food_definitions[i].get('area', 0)) in {0, area}]
        changed = False

        for ident, person in people.items():
            if self.daily.world.current_villager_type(person, at).get("name") == "Dog Villager":
                continue

            young = category == 3 and self.daily.in_group(person, '6', at)
            owned = set()
            play_choices = set()
            if category == 1:
                choices = [6]
            elif category == 2:
                choices = list(food)
            else:
                local_entities = by_area.get(self.daily.world._area(person), [])
                owned = self.owned_fun_v4(state, person, at, local_entities)
                eligible = self.balance_fun_choices(state, person, at, local_entities)
                choices = [i for i in eligible if i not in owned]
                if young:
                    play_choices = set(eligible) & owned
                    # Preserve a still-valid play wish even when a new recipe
                    # becomes available. Otherwise prefer an unowned toy.
                    existing_play = {int(w['MaterialID']) for w in wishes
                        if w.get('VillagerStringID') == ident and w.get('wantableCategoryType') == 3
                        and str(w['WantId']) in play_ids}
                    if not choices:
                        choices = sorted(play_choices)
                    else:
                        choices = sorted(set(choices) | (existing_play & play_choices))

            if category in {1, 2} and self.daily.in_group(person, "6", at):
                choices = []

            previous = [w for w in wishes
                        if w.get("VillagerStringID") == ident
                        and w.get("wantableCategoryType") == category]
            # Preserve every eligible outstanding wish. Only remove entries
            # that are no longer valid for this person (region, age, ownership).
            valid = []
            invalid_area = False
            for want in previous:
                if int(want["MaterialID"]) in choices:
                    valid.append(want)
                else:
                    if (category == 2 and int(self.food_definitions.get(
                            int(want["MaterialID"]), {}).get("area", 0)) not in {0, area}):
                        invalid_area = True
                    wishes.remove(want)
                    changed = True
            if invalid_area and not valid:
                # Moving to another area drops the old area's food wish; allow
                # the local-area wish to be generated without waiting out the
                # retired wish's cooldown.
                state.setdefault("wantsV4GeneratedAt", {}).pop(f"{ident}:{category}", None)
            # At most one newly generated play request per young child; do
            # not delete valid older acquisition requests just to enforce it.
            cap = 1 if young else self.BASIC_CATEGORY_CAP[category]
            if (len(valid) >= cap or not self.has_want_slot(state, ident)):
                continue
            existing_materials = {int(w["MaterialID"]) for w in valid}
            choices = [i for i in choices if i not in existing_materials]
            if not choices or ident in busy:
                continue

            if category in {2, 3} and person.get("xp", 0) >= self.daily.xp_cap(state):
                continue

            if category == 3:
                delay = int(self.globals.get("funWantDelay", 6400))
                if at - int(state.get("createdAt", 0)) < delay:
                    continue

            key = f"{ident}:{category}"
            if category == 3:
                satisfied = state.get("wantsV41FunSatisfiedAt", {}).get(key, -interval)
            else:
                satisfied = state.get("needSatisfiedAt", {}).get(key, -interval)
            generation_clock = state.setdefault("wantsV4GeneratedAt", {})
            if valid and key not in generation_clock:
                # Older saves may contain a wish with no generation clock.
                # Start a conservative interval; never backfill six at login.
                generation_clock[key] = at
                changed = True
            generated = generation_clock.get(key, -interval)
            if valid:
                generated = max(generated, max(int(w.get('updatedAt', at)) for w in valid))

            # One-time recovery for a baby whose old implementation had
            # automatically cleared an owned toy wish. Do not reset genuine
            # activity cooldowns, or bypass the normal interval repeatedly.
            recovered = state.get('babyPlayRecoveryV46', {})
            first_play = (young and not valid and bool(choices) and set(choices) <= play_choices
                          and ident not in recovered and int(generated) == int(satisfied)
                          and generated >= 0 and int(state.get('lastFunAt', {}).get(ident, -1)) < generated)
            if at - max(satisfied, generated) < interval and not first_play:
                continue

            material = self.balance_choose(
                state, person, category, choices, at, people
            )

            if material is not None:
                self._append(state, person, category, material, at)
                if young and material in play_choices:
                    play_ids.add(str(wishes[-1]['WantId']))
                    state.setdefault('babyPlayRecoveryV46', {})[ident] = at
                state.setdefault("wantsV4GeneratedAt", {})[key] = at
                changed = True

        if category == 3:
            live_play_ids = sorted(play_ids & {str(w['WantId']) for w in wishes})
            if live_play_ids != state.get('babyPlayWishIds', []):
                state['babyPlayWishIds'] = live_play_ids
                changed = True
        if changed:
            state["revision"] = int(state.get("revision", 0)) + 1
            state["updatedAt"] = at

        return {"result": copy.deepcopy(wishes)}

    def generate(self, state: dict, service: str, at: int) -> dict:
        self.clear_foreign_fun_wants(state, at)
        self.clear_unrenderable_food_wants(state, at)
        wants = state.setdefault('wants', [])
        method = service.rsplit('/', 1)[-1]
        if method in {'GenerateBirthWants', 'GenerateChildWants'}:
            # These prompts open dating/conception workflows. Activate together
            # with the corresponding actions so the client cannot open a dead end.
            return {'result': copy.deepcopy(wants)}
        basic = self.BASIC.get(service)
        category = basic[0] if basic else self.CATEGORIES[method]
        if category in {1, 2, 3}:
            return self.balance_generate(state, category, at)
        actors = self._actors(state)
        people = [person for person in actors if self.daily.world._area(person) == state['areaId']]
        retirement = {}
        if method == RETIREMENT_WANTS:
            for person, event in active_retirements(state, self.defs, at):
                retirement[person['id']] = {'VillagerID': person['id'], 'RetireAt': int(person['retireAt']),
                                            'RetireEventID': int(event['id'])}
        area_entities = [entity for entity in state['world']['entities']
                         if self.daily.world._area(entity) == state['areaId']]
        existing = {want['VillagerStringID']: want for want in wants
                    if want.get('wantableCategoryType') == category}
        changed = False
        food = self._food_choices(state) if category == 2 else []
        default_food = self._default_food(state, food) if category == 2 else None
        for actor in people:
            ident = actor['id']
            previous = existing.get(ident)
            if basic:
                interval = int(self.globals[basic[2]])
                last = state.get('needSatisfiedAt', {}).get(f'{ident}:{category}', -interval)
                target = previous['MaterialID'] if previous is not None else basic[1]
                if category == 2:
                    definition = self.food_definitions.get(target)
                    if previous is None or (definition is not None
                            and int(definition.get('area', 0)) not in {0,state['areaId']}):
                        target = default_food
                if previous is None and food:
                    # Advance through foods already in stock at each new wish.
                    # Keep an outstanding wish stable until the player fulfils it.
                    last_food = state.get('lastFoodWish', {}).get(ident)
                    if last_food is None:
                        target = basic[1] if basic[1] in food else food[0]
                    else:
                        target = next((value for value in food if value > last_food), food[0])
                material = (target if at - last >= interval
                            and not self.daily.in_group(actor, '6', at) else None)
            elif method == RETIREMENT_WANTS:
                material = 1966 if ident in retirement else None
            else:
                material = self._target(state, actor, category, area_entities, actors, at)
            if previous is not None and (material is None or previous['MaterialID'] != material):
                wants.remove(previous)
                previous = None
                changed = True
            if previous is None and material is not None and self.has_want_slot(state, ident):
                self._append(state, actor, category, material, at)
                if category == 2:
                    state.setdefault('lastFoodWish', {})[ident] = material
                changed = True
        if changed:
            state['revision'] = int(state.get('revision', 0)) + 1
        if method == RETIREMENT_WANTS:
            # ServerSyncUpdate expects the schedule and wants under separate
            # keys in this response. Other want families use a plain list.
            return {'result': {'RetireVillagers': list(retirement.values()),
                               'RetireWantModels': [dict(want) for want in wants
                                                    if want.get('wantableCategoryType') == 9
                                                    and want['VillagerStringID'] in retirement]}}
        return {'result': copy.deepcopy(wants)}

    def on_login(self, state: dict, at: int) -> None:
        previous = state.get('lastDailyActivityAt')
        state['lastDailyActivityAt'] = at
        if previous is None:
            return
        if at - previous < 3600:
            return
        if 'userLevelID' not in state.get('user', {}):
            return
        stock = state['inventory']
        actors = self._actors(state)
        if not actors or not any(stock.get(str(rule[1]), 0) >= 1 for rule in self.BASIC.values()):
            return
        totals = {'FoodQuantity': 0, 'DrinksQuantity': 0, 'TotalXp': 0}
        cap = self.daily.xp_cap(state)
        for actor in actors:
            if self.daily.in_group(actor, '6', at):
                continue
            ident = actor['id']
            for category, material, interval_key in self.BASIC.values():
                key = str(material)
                last = state.get('needSatisfiedAt', {}).get(f'{ident}:{category}', previous)
                offline_key = "ConsumptionOfflineIntervalWater" if category == 1 else "ConsumptionOfflineIntervalFood"
                interval = int(self.globals.get(offline_key, 3600))
                if at - last < interval or stock.get(key, 0) < 1:
                    continue
                old_xp = actor.get('xp', 0)
                if old_xp >= cap:
                    continue
                gain = float(self.defs.item('material_type', material)['xpRewardPerUnitConsumed'])
                actor['xp'] = min(cap, old_xp + gain)
                stock[key] -= 1
                satisfy_wants(state, {ident}, category, at, material)
                state.setdefault('needSatisfiedAt', {})[f'{ident}:{category}'] = at
                totals['DrinksQuantity' if category == 1 else 'FoodQuantity'] += 1
                totals['TotalXp'] += actor['xp'] - old_xp
        if totals['FoodQuantity'] or totals['DrinksQuantity']:
            pending = state.setdefault('offlineConsumption', {})
            for key, amount in totals.items():
                pending[key] = pending.get(key, 0) + amount
            state['revision'] = int(state.get('revision', 0)) + 1

    @lru_cache(maxsize=512)
    def _consume_category(self,material:int)->int:
        category=self.defs.item('material_type',material)['categoryId'];seen=set()
        while category not in seen and category!='-1':
            if category=='5':return 1
            if category=='41':return 2
            seen.add(category)
            category=self.defs.item('material_category',category)['parentId']
        raise ValueError('Direct consumption requires original food or drink')

    @staticmethod
    def compact_consumption_history(state: dict) -> int:
        """Drop inventory snapshots that _current_receipt always reconstructs.

        Keep every receipt, timestamp, want ID and happiness field so retries
        remain safe. Unknown fields and other history collections are untouched.
        """
        removed = 0
        for name in ('consumptionReceipts', 'directConsumptionReceipts'):
            records = state.get(name, {})
            if not isinstance(records, MutableMapping):
                continue
            for record in records.values():
                response = record.get('response') if isinstance(record, dict) else None
                if not isinstance(response, dict):
                    continue
                for target in (response, response.get('result')):
                    if isinstance(target, dict) and 'inventory' in target:
                        del target['inventory']
                        removed += 1
        return removed

    def _current_receipt(self,state:dict,record:dict)->dict:
        response=copy.deepcopy(record['response'])
        person=next((p for p in self._actors(state) if p['id']==record['villagerId']),None)
        if person is None:raise ValueError('Consumed villager is no longer in this village')
        xp=person.get('xp',0)
        response.setdefault('result',{}).update(VillagerStringID=person['id'],Xp=xp)
        satisfied=response.get('SatisfiedWantModels',[])
        want_id=next((v.get('WantId',v.get('WantID')) for v in satisfied),None)
        if want_id is not None:response.setdefault('result',{}).update(WantID=want_id,wantID=want_id)
        happy={'VillagerStringID':person['id'],'VillagerStringId':person['id'],'Xp':xp}
        for payload in (response, response['result']):
            payload.update(VillagerStringID=person['id'], Xp=xp)
            payload.setdefault('HappinessModel', {}).update(happy)
            payload['HappinessModels'] = [dict(happy)]
        values=self.inventory.list_items(state)
        response['inventory']=values
        response.setdefault('result',{})['inventory']=values
        for want in response.get('SatisfiedWantModels',[]):
            if 'WantID' in want:want['WantId']=want.pop('WantID')
        return response

    @staticmethod
    def _consumption_key(ident, material):
        return json.dumps([ident, material], separators=(',', ':'))

    def _consumption_index(self, state):
        """Index legacy receipts once; ordinary feeding must not load cold history."""
        if 'latestConsumptionReceipts' in state:
            return state['latestConsumptionReceipts']
        index = {}
        clock = state.get('needSatisfiedAt', {})
        for name in ('consumptionReceipts', 'directConsumptionReceipts'):
            for key, record in state.get(name, {}).items():
                if not isinstance(record, dict):
                    continue
                ident, material = record.get('villagerId'), record.get('materialId')
                if not isinstance(ident, str) or type(material) is not int:
                    continue
                try:
                    category = self._consume_category(material)
                except (KeyError, ValueError):
                    # Preserve unknown legacy records without letting one stop
                    # ordinary feeding. Exact receipt-ID replays still work.
                    continue
                stamp = record.get('consumedAt', clock.get(ident + ':' + str(category), 0))
                if type(stamp) not in (int, float) or not math.isfinite(stamp):
                    continue
                pair = self._consumption_key(ident, material)
                if pair not in index or stamp > index[pair]['consumedAt']:
                    index[pair] = {'collection': name, 'key': key, 'consumedAt': stamp}
        state['latestConsumptionReceipts'] = index
        return index

    def consume(self,state:dict,data:dict,at:int,receipt_key:str)->dict:
        ident=data.get('VillagerStringID');material=data.get('MaterialTypeID')
        if not isinstance(ident,str) or isinstance(material,bool) or not isinstance(material,int):
            raise ValueError('Villager and material identifiers required')
        actor=next((p for p in self._actors(state) if p.get('id')==ident),None)
        if actor is None:raise ValueError('Unknown villager')
        if self.daily.world._area(actor) != state['areaId']:
            raise ValueError('Villager is in another area')
        category=self._consume_category(material)
        recent = self._consumption_index(state)
        requested=data.get('WantID')
        direct=state.setdefault('directConsumptionReceipts',{})
        if receipt_key in direct:
            prior=direct[receipt_key]
            if prior['villagerId']!=ident or prior['materialId']!=material:
                raise ValueError('Consumption receipt mismatch')
            return self._current_receipt(state,prior)
        if requested is not None:
            if not str(requested).isdigit():raise ValueError('Invalid want identifier')
            prior=state.get('consumptionReceipts',{}).get(str(int(requested)))
            if prior:
                if prior['villagerId']!=ident or prior['materialId']!=material:
                    raise ValueError('Consumption receipt mismatch')
                return self._current_receipt(state,prior)
        if self.daily.in_group(actor, '6', at):
            raise ValueError('This villager needs a caregiver to feed them')
        want=next((w for w in state.get('wants',[]) if w.get('VillagerStringID')==ident
                   and w.get('MaterialID')==material and
                   (requested is None or str(w.get('WantId'))==str(requested))),None)
        if want is None:
            if requested is not None:raise ValueError('Matching saved want required')
            if category not in {1,2}:raise ValueError('Only original food or drink can be directly consumed')
            entry = recent.get(self._consumption_key(ident, material))
            # Preserve the immediate duplicate-callback guard, not the hunger
            # interval. Distinct consumption after one second earns XP again.
            if entry is not None and 0 <= at - entry['consumedAt'] <= 1:
                previous = state.get(entry['collection'], {}).get(entry['key'])
                if previous is not None:
                    return self._current_receipt(state,previous)
            want={'wantableCategoryType':category,'WantId':None}
        if want['wantableCategoryType'] != category:
            raise NotImplementedError('Fun, housing and equipment consumption need their interaction rules')
        key=str(material)
        if state.get('inventory',{}).get(key,0)<1:raise ValueError('Not enough material to satisfy want')
        level=next((row for row in self.defs.rows('user_level')
                    if int(row['levelNumber'])==int(state['user']['userLevelID'])),None)
        if level is None:raise ValueError('Unknown original user level')
        definition=self.defs.item('material_type',material)
        state['inventory'][key]=float(Decimal(str(state['inventory'][key]))-1)
        actor['xp']=min(int(level['villagerXPCapacity']),
                        actor.get('xp',0)+float(definition['xpRewardPerUnitConsumed']))
        want_id=want['WantId']
        state['wants']=[w for w in state.get('wants',[]) if w.get('WantId')!=want_id]
        state.setdefault('needSatisfiedAt',{})[ident+':'+str(want['wantableCategoryType'])]=at
        happy={'VillagerStringID':ident,'VillagerStringId':ident,'Xp':actor['xp']}
        values=self.inventory.list_items(state)
        satisfied=[{'WantId':want_id,'VillagerStringID':ident}] if want_id is not None else []
        result={'VillagerStringID':ident,'Xp':actor['xp'],'inventory':values,
                'HappinessModel':happy,'HappinessModels':[happy],
                'SatisfiedWantModels':satisfied}
        if want_id is not None:result.update(WantID=want_id,wantID=want_id)
        response={**result,'result':copy.deepcopy(result)}
        record={'villagerId':ident,'materialId':material,'response':copy.deepcopy(response),'consumedAt':at}
        # Replay uses current inventory, never this historical snapshot.
        record['response'].pop('inventory', None)
        record['response']['result'].pop('inventory', None)
        if want_id is None:direct[receipt_key]=copy.deepcopy(record)
        else:state.setdefault('consumptionReceipts',{})[str(want_id)]=copy.deepcopy(record)
        recent[self._consumption_key(ident, material)] = {
            'collection': 'directConsumptionReceipts' if want_id is None else 'consumptionReceipts',
            'key': receipt_key if want_id is None else str(want_id), 'consumedAt': at}
        state['revision']=int(state.get('revision',0))+1
        return response

    def release_xp(self, state: dict, data: dict) -> dict:
        ident = data.get('VillagerStringID')
        actor = next((person for person in self._actors(state)
                      if person['id'] == ident and
                      person.get('position', {}).get('areaId', 1) == state['areaId']), None)
        if actor is None:
            raise ValueError('Unknown villager in the active area')
        amount = actor.get('xp', 0)
        user = state['user']
        if amount:
            user['xp'] = user.get('xp', 0) + amount
            actor['xp'] = 0
            state['revision'] = int(state.get('revision', 0)) + 1
        return {'result': {'UserXp': user.get('xp', 0)}, 'user': dict(user),
                'villager': {'id': actor['id'], 'xp': 0}, 'Xp': 0}

    @staticmethod
    def _actors(state:dict)->list[dict]:
        return [p for p in state.get('world',{}).get('entities',[])
                if p.get('templateType')=='villager_type']
