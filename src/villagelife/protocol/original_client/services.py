"""Original Village Life RPC compatibility without importing legacy runtime code.

Each verified operation is isolated as a service on the NEW SQLite repository.
Missing original-game mechanics return per-call 501 and appear in diagnostics.
"""
from __future__ import annotations
import copy
import hashlib
import logging
import os
import time
from time import perf_counter
import uuid
from typing import Any

# Keep expensive raw gameplay logging opt-in; structured diagnostics stay on.
_V21_VERBOSE_RPC = os.environ.get("VL_VERBOSE_RPC") == "1"
from villagelife.persistence.sqlite_store import SqliteSaveRepository
from villagelife.protocol.original_client.sessions import OriginalClientSessions
from villagelife.protocol.original_client.catalog import OriginalDefinitions
from .birth_skills import restore_birth_shields, restore_starter_shields
from villagelife.protocol.original_client.tutorial import TutorialRules
from villagelife.protocol.original_client.world import OriginalWorldRules
from villagelife.protocol.original_client.areas import AreaRules
from villagelife.protocol.original_client.work import OriginalWorkRules
from .buildings import OriginalBuildingRules
from villagelife.protocol.original_client.economy import (
    GEM_PACK_OFFSET, OriginalEconomyRules)
from villagelife.protocol.original_client.randomness import new_state
from villagelife.protocol.original_client.inventory import OriginalInventoryRules, InsufficientGems
from villagelife.protocol.original_client.collection import COLLECT, collect_villager, read_collection
from villagelife.protocol.original_client.villagers import OriginalVillagerRules
from villagelife.protocol.original_client.progression import OriginalProgressionRules
from villagelife.protocol.original_client.quests import OriginalQuestRules
from villagelife.protocol.original_client.wants import OriginalWantRules
from villagelife.protocol.original_client.habitats import SERVICES as HABITAT_SERVICES
from villagelife.protocol.original_client.fun import OriginalFunRules
from .interactive import SERVICE as INTERACTIVE_SERVICE
from .community import CommunityRules
# LOCAL_FAREWELL_EVENT_V1
from . import farewell_event
from .retirement import RETIRE, QUEST_TYPE as FAREWELL_QUEST, OriginalRetirementRules
from . import river_rescue  # RIVER_RESCUE_V3
from .family import CONCEIVE, OriginalFamilyRules, SERVICES as FAMILY_SERVICES
from .timers import gem_price
# LOCAL_FINAL_JOURNEY_V1
from . import final_journey
from .life_stages import ACK_MESSAGE, ACK_NOTICE, CHOOSE_SKILL, OriginalLifeStages
from .charms import RECRUIT, OriginalBabyCharmRules, SERVICES as BABY_CHARM_SERVICES
from .marriage import OriginalMarriageRules, READS as MARRIAGE_READS, SERVICES as MARRIAGE_SERVICES
from .relationships import OriginalDatingRules, SERVICES as DATING_SERVICES, prune_relationship_wants
from .local_friends import FRIEND_READS, friend_rpc, due as friends_due, advance as friends_advance
# LOCAL_DATING_V3
from .learning import OriginalLearningRules, SERVICES as LEARNING_SERVICES
from villagelife.support import record_missing, record_original_call, batch_diagnostics
from villagelife.core.errors import DuplicateActionConflict
from villagelife.protocol.original_client.native_ids import mappings, translate
from .indexes import entity_scope
from .regional_tasks import SERVICE as REGIONAL_TASK, start_remote
from .server_regional_sync import refresh_area_work, audit_wire, area_inventory_audit, safe_area_reply
from .achievements import OriginalAchievementRules, SERVICES as ACHIEVEMENT_SERVICES

# Fixed, value-free labels distinguish server action latency from client-side
# animation/rendering stalls. Never use user-supplied service text as a label.
RPC_TIMING_PHASES = {
    'ClientTaskService/HarvestTask': 'rpc_harvest',
    'ClientTaskService/StartGatheringTask': 'rpc_start_gathering',
    'ClientTaskService/StartCraftingTask': 'rpc_start_crafting',
    'ClientTaskService/StartBuildingTask': 'rpc_start_building',
    'ClientTaskService/StartFarmingTask': 'rpc_start_farming',
    'ClientTaskService/StartFishingTask': 'rpc_start_fishing',
    'ClientTaskService/StartHuntingTask': 'rpc_start_hunting',
    'ClientVillager/Consume': 'rpc_consume',
    'ClientVillager/ReleaseXp': 'rpc_collect_happiness',
    'ClientStartupService/GetAreaContent': 'rpc_area_content',
    'ClientMaterialService/GetUserMaterialTypes': 'rpc_inventory',
    'ClientVillagerService/MoveVillagers': 'rpc_move_villagers',
}

# LOCAL_ADS_V1
from .local_ads import LocalAds, SERVICE as LOCAL_AD_REWARD
LOG = logging.getLogger(__name__)
# The client stores these epochs in signed 32-bit integers and Script_1925
# filters the sale window with signed branches.  An epoch above 2**31-1 turns
# negative on the client and is treated as already expired, which drops every
# record and leaves the gem purchase index at -1 (missing screen sprites and a
# junk HUD sale banner).  Stay just inside the signed limit.
GEM_SALE_END_EPOCH = 2147483600
BIRTH_COST_CHECKS = BABY_CHARM_SERVICES | {
    CONCEIVE, 'ClientStartupService/GetStartupInfo', 'ClientStartupService/GetAreaContent',
}

OPTIONAL_EMPTY={'ClientAnalyticsService/Install','ClientAnalyticsService/Tutorial',
'ClientAnalyticsService/Event','ClientAnalyticsService/Visit',
'ClientDeviceService/SetDeviceInformation',  # Acknowledge push registration for offline play.
'ClientAdvertisement/SyncVideoWatchedCount','ClientAdvertisement/PuppetShow',
'ClientData/GetEmbedVideoData','ClientData/GetBannerData'}

TUTORIAL_SERVICES={'ClientUserHashService/GetUserHash',
'ClientUserHashService/SetActiveSequence','ClientUserHashService/SetVillagerName',
'ClientSettingService/GetUserGameSettings','ClientSettingService/SaveGameSetting',
'ClientUserShelterService/ResetHappinessTimer','ClientUser/KeepActive'}

NORMAL_READ={'ClientStartupService/GetStartupInfo','ClientStartupService/GetAreaContent',
'ClientBuildingService/GetUserBuildingTasks',
'ClientMaterialService/GetUserMaterialTypes','ClientQuestService/GetQuests',
'ClientUserBundleService/GetUserBundles','ClientUserService/GetUserPayments',
'ClientUserService/GetUserNotifications','ClientStartupService/GetStartupInfoForExtras',
'ClientWant/AllWants','ClientVillagerService/GetUserGachaVillagers',
'ClientRequestService/GetPaginatedSentRequests','ClientRequestService/GetPaginatedReceivedRequests',
'ClientData/GetGemSaleData'}
NORMAL_READ |= MARRIAGE_READS
NORMAL_READ|={'ClientVillagerService/GetVillagerRelations','ClientVillagerService/GetVillagerSkills'}

# CLOTHING_EQUIP_V2
from .clothing_equip import SERVICES as CLOTHING_EQUIP_SERVICES
# CLOTHING_SHOP_V1
ECONOMY_SERVICES={'ClientMaterialService/BuyClothing', 'ClientMaterialService/BuyMaterialType',
                  'ClientMaterialService/BuyStoreItem',
                  'ClientMaterialService/SellMaterialType',
                  'ClientFortune/GetWOFSpinResult'}
USER_BUNDLE_SERVICES={'ClientUserBundleService/CreateUserBundle'}
QUEST_SERVICES={'ClientQuestService/AddQuest','ClientQuestService/CompleteQuest',RETIRE,river_rescue.SERVICE,river_rescue.FINISH} | river_rescue.SPAWN_SERVICES
PROGRESSION_SERVICES={'ClientUser/IncreaseLevel','ClientUser/CompleteTutorial'}
WANT_SERVICES={
    'ClientWant/GenerateWaterWants','ClientWant/GenerateFoodWants',
    'ClientWant/GenerateFunWants','ClientWant/GenerateFireWants',
    'ClientWant/GenerateShelterWants','ClientWant/GenerateRetirementWants',
    'ClientWant/GenerateInteractiveWants','ClientWant/GenerateRelationshipWants',
    'ClientWant/GenerateBirthWants','ClientWant/GenerateChildWants'}

BUILDING_SERVICES={'ClientBuildingService/CreateUserBuildingTask',
                   'ClientBuildingService/DeleteUserBuildingTask',
                   'ClientBuildingService/DeleteUserFunBuildingType',
                   'ClientUserDecorItemService/CreateUserDecorItem',
                   'ClientUserDecorItemService/DeleteUserDecorItem',
                   'ClientUserMaterialSourceService/DeleteUserMaterialSource',
                   'ClientUtilityService/UpdatePosition',
                   'ClientFarmingService/PlaceFarmPlot'} | set(OriginalBuildingRules.AREA_EQUIPMENT)
FUN_SERVICES={OriginalFunRules.SERVICE}
SKILL_SERVICES={'ClientVillagerService/BuyVillagerSkill','ClientVillagerService/BuySkillsBundle'}

from .shelter_removal import SERVICE as REMOVE_SHELTER, validate_shelter_removal

EMPTY_BED = 'ClientUserShelterService/EmptyBed'

class OriginalClientGame:
    def __init__(self, repository:SqliteSaveRepository, definitions:OriginalDefinitions, *, selected_village=None):
        self.repo=repository
        self.defs=definitions
        self.sessions=OriginalClientSessions(repository, selected_village=selected_village)
        self.local_ads = LocalAds(self)
        self.tutorial=TutorialRules(definitions)
        self.world=OriginalWorldRules(definitions)
        self.life_stages=OriginalLifeStages(self.world)
        self.areas=AreaRules(definitions)
        self.materials=OriginalInventoryRules(definitions)
        self.work=OriginalWorkRules(definitions,self.materials)
        self.learning=OriginalLearningRules(definitions,self.materials)
        self.economy=OriginalEconomyRules(definitions,self.materials)
        self.buildings=self.work.buildings
        self.villagers=OriginalVillagerRules(definitions)
        self.progression=OriginalProgressionRules(definitions)
        self.quests=OriginalQuestRules(definitions,self.materials)
        self.retirement = OriginalRetirementRules(definitions)
        self.wants=OriginalWantRules(definitions,self.materials)
        self.dating=OriginalDatingRules(self.world,self.wants)
        self.marriage=OriginalMarriageRules(self.dating)
        self.community=CommunityRules(repository,self.sessions,self.dating)
        self.community.achievement_update = self._achievement_update
        self.family=OriginalFamilyRules(self.world,self.materials,self.wants)
        self.baby_charms=OriginalBabyCharmRules(self.family,self.economy)
        self.habitats=self.buildings.habitats
        self.fun=OriginalFunRules(definitions,self.materials)
        self.achievements=OriginalAchievementRules(definitions)

    def login(self, request:dict)->dict:
        try:
            ident,profile,stored=self.sessions.login(request.get('deviceId'))
        except PermissionError as exc:
            return {'code':403,'message':str(exc),'data':{'users':[]}}
        if stored.get('originalSave') is None:
            fresh=self.tutorial.fresh()
            def initialize(payload):
                if payload.get('originalSave') is None:payload['originalSave']=fresh
                return {'initialized':True}
            self.repo.mutate(ident.village_id,operation_key='original:init',
                             request={'action':'initialize'},change=initialize)
        snapshot=self.repo.read_village(ident.village_id)
        existing_save=snapshot.payload.get('originalSave')
        existing_world=existing_save.get('normal') if isinstance(existing_save,dict) else None
        if isinstance(existing_world,dict):
            # Compact legacy inventory snapshots once, before any other login
            # mutation archives the receipts. New receipts are already written
            # without snapshots; replay rebuilds them from current inventory.
            # A fixed operation key makes later logins skip the cold scan.
            def compact_consumption_history(payload):
                normal=payload['originalSave']['normal']
                return {'consumptionSnapshotsRemoved':
                        self.wants.compact_consumption_history(normal)}
            self.repo.mutate(ident.village_id,
                operation_key='original:migrate:consumption-history-v1',
                request={'action':'drop-reconstructable-consumption-inventory-snapshots','version':1},
                change=compact_consumption_history)
            # SHARED_STORAGE_MISSING_REGIONS_V4: repair already-unlocked saves
            # before the initial world response, including login in Mountain.
            from .storage_seed import ensure_regional_stores
            def restore_shared_stores(payload):
                normal=payload['originalSave']['normal']
                changed=False
                maximum=int(normal.get('user',{}).get('maxAreaId',1))
                for region in (2,3):
                    if region <= maximum and (region in normal.get('initializedAreas', []) or normal.get('areaId') == region):
                        changed=ensure_regional_stores(normal,self.defs,self.world,region,int(time.time())) or changed
                return {'sharedStoresRestored':changed}
            # Separate migration key; the older habitat migration is cached.
            self.repo.mutate(ident.village_id,
                operation_key='original:migrate:shared-storage-seed-v4',
                request={'action':'restore-missing-regional-stores','version':4},
                change=restore_shared_stores)
            # MOUNTAIN_GAMEPLAY_V1: separate migration from cached storage V4.
            from .mountain_gameplay import ensure_sources
            def restore_mountain_sources(payload):
                normal=payload['originalSave']['normal']
                if (int(normal.get('user',{}).get('maxAreaId',1)) >= 3
                        and (3 in normal.get('initializedAreas',[]) or normal.get('areaId')==3)):
                    return {'restored':ensure_sources(normal,self.defs,self.world,3,int(time.time()))}
                return {'restored':False}
            if (int(existing_world.get('user',{}).get('maxAreaId',1)) >= 3
                    and (3 in existing_world.get('initializedAreas',[]) or existing_world.get('areaId')==3)):
                self.repo.mutate(ident.village_id,operation_key='original:migrate:mountain-sources-v1',
                    request={'action':'restore-permanent-mountain-sources','version':1},change=restore_mountain_sources)
            def reconcile(payload):
                save=payload.get('originalSave')
                normal=save.get('normal') if isinstance(save,dict) else None
                changed=(self.world.reconcile_authored(normal,1,int(time.time()))
                         if isinstance(normal,dict) and normal.get('areaId')==1 else False)
                if isinstance(save,dict):
                    changed=self.progression.sync_script_assignments(save) or changed
                    if isinstance(normal,dict):
                        at=int(time.time())
                        changed=self.habitats.migrate(normal,at) or changed
                        changed=self.fun.migrate(normal) or changed
                        changed=self.habitats.sync(normal,at) or changed
                return {'authoredObjectsRestored':changed}
            self.repo.mutate(ident.village_id,
                operation_key='original:migrate:habitats-hero-v1',
                request={'action':'restore-authored-world-sync-assignments-and-real-shelter-beds','version':6},
                change=reconcile)
            if snapshot.format == 'legacy.profile+tutorial.v1':
                def restore_legacy_beds(payload):
                    normal=payload['originalSave']['normal']
                    return {'bedsRestored':self.habitats.migrate(normal,int(time.time()),legacy_import=True)}
                self.repo.mutate(ident.village_id,
                    operation_key='original:migrate:legacy-woodland-beds-v2',
                    request={'action':'restore-legacy-woodland-beds','version':2}, change=restore_legacy_beds)
            def reconcile_farm(payload):
                normal=payload['originalSave']['normal']
                return {'removedObsoleteFarmFoundation':self.buildings.reconcile_farm_foundations(normal)}
            self.repo.mutate(ident.village_id,
                operation_key='original:migrate:completed-farm-foundations-v2',
                request={'action':'reconcile-completed-farm-foundations'},
                change=reconcile_farm)
            def restore_skills(payload):
                normal = payload['originalSave']['normal']
                changed = self.baby_charms.restore_adult_shields(normal, int(time.time()))
                changed = restore_starter_shields(self.defs, normal) or changed
                changed = restore_birth_shields(self.defs, normal,
                    self.family.setting('skill_slots_max')) or changed
                if changed:
                    normal['revision'] = int(normal.get('revision', 0)) + 1
                return {'skillRanksRestored': changed}
            self.repo.mutate(ident.village_id,
                operation_key='original:migrate:recorded-skill-ranks-v1',
                request={'action':'restore-proven-charm-and-recorded-birth-ranks'}, change=restore_skills)
            def on_login(payload):
                normal = payload['originalSave']['normal']
                self.materials.restore_starter_tools(normal)
                self.fun.restore_mastered_portables(normal)
                # Restore the original twins' birth timestamp from the bridge,
                # never reset the cooldown to today's login.
                if normal.get('transitionKey') == 'bridge-1-to-2' and not normal.get('starterBirthRecordedAt'):
                    starter = {p.get('refId'): p for p in normal['world']['entities']
                               if p.get('templateType') == 'villager_type'}
                    if {'jill','steve','baby male','baby female'} <= set(starter):
                        born = int(normal.get('createdAt', 0))
                        if born > 0:
                            for role in ('jill', 'steve'):
                                parent = starter[role]
                                parent['lastChildBornAt'] = max(born, int(parent.get('lastChildBornAt', 0)))
                            normal['lastVillageBirthAt'] = max(born, int(normal.get('lastVillageBirthAt', 0)))
                            normal['starterBirthRecordedAt'] = born
                            normal['revision'] = int(normal.get('revision', 0)) + 1
                self.wants.clear_ineligible_shelter_wants(normal, int(time.time()))
                # BALANCED_WANTS_V1
                self.family.prune_child_wants(normal, int(time.time()))
                self.quests.reconcile_travel(normal, int(time.time()))
                self.quests.ensure_level_stories(normal, int(time.time()))
                rr_existing = isinstance(normal.get(river_rescue.KEY), dict)
                rr_now = int(time.time())
                river_rescue.ensure(normal, self.defs, self.quests, rr_now)
                if rr_existing:
                    river_rescue.resume_existing(normal, self.defs, self.quests, rr_now)
                river_rescue.recover_adoption(normal, self.defs, int(time.time()), ident.player_id)
                self.buildings.reconcile_boulder_foundation(normal)
                self.buildings.reconcile_farm_foundations(normal)
                self.wants.on_login(normal, int(time.time()))
                self.wants.clear_owned_fun_wants(normal, int(time.time()))
                prune_relationship_wants(normal, int(time.time()))
                self._achievement_update(normal, int(time.time()))
                return {}
            self.repo.mutate(ident.village_id,
                operation_key=f'original:daily-login:{ident.session_token}',
                request={'action':'daily-login'}, change=on_login)
        self.community.active_identity = ident
        self.local_ads.note(ident)
        slots = getattr(self, 'v22_rpc_slots', None)
        if slots is not None:
            slots.start(ident.session_token)
        return {'code':200,'data':{'users':[profile]}}

    def process(self, request:dict)->dict:
        with self.repo.request_scope(), batch_diagnostics(self.repo), entity_scope():
            started = perf_counter()
            try:
                return self._process(request)
            finally:
                self.repo.observe('request', (perf_counter() - started) * 1000)

    def _process(self, request:dict)->dict:
        calls=request.get('data',{}).get('calls')
        if not isinstance(calls,list) or len(calls)>250:raise ValueError('calls array required, max 250')
        if any(not isinstance(c,dict) for c in calls):raise ValueError('Every original call must be an object')
        # Validate session once before inspecting any player's save or world.
        try:ident=self.sessions.authenticate(request)
        except PermissionError:
            return {'code':200,'currentTime':int(time.time()),'messages':[],
                    'data':{'calls':[{'id':str(c.get('id','')),'code':403,'data':{},
                     'message':'Original-client session mismatch'} for c in calls]}}
        # V22: the original ARM client wraps its call-slot counter at 1000.
        # Wire IDs stay unchanged; only the internal transaction key is extended.
        slots = getattr(self, 'v22_rpc_slots', None)
        sequences = [None] * len(calls)
        if slots is not None:
            from .rpc_slots import SlotConflict
            try:
                sequences = slots.claim(ident.session_token, calls)
            except (SlotConflict, PermissionError) as exc:
                code = 403 if isinstance(exc, PermissionError) else 409
                diagnostic = getattr(self, 'v13_diagnostic', None)
                if diagnostic is not None:
                    diagnostic.write({'event':'rpc_slot_rejected','code':code,'calls':len(calls)})
                return {'code':200,'currentTime':int(time.time()),'messages':[],
                        'data':{'calls':[{'id':str(c.get('id','')),'code':code,
                            'data':{},'message':str(exc)} for c in calls]}}
        self.community.active_identity = ident
        self.local_ads.note(ident)
        initial = self.repo.read_village(ident.village_id)
        # Pair bed changes with their deletion, leaving unrelated RPCs independent.
        removal_groups = {}
        deferred = set()
        try:
            world = (initial.payload.get('originalSave') or {}).get('normal')
            for index, removal in enumerate(calls):
                if removal.get('service') != REMOVE_SHELTER:
                    continue
                if not isinstance(world, dict) or not isinstance(removal.get('data'), dict):
                    raise ValueError('Normal village and shelter data required')
                _, inward = mappings(world, ident.player_id)
                home = validate_shelter_removal(world, translate(removal['data'], inward),
                                                self.defs, require_empty=False)
                if home is None:
                    continue
                beds = {bed['id'] for bed in home.get('beds', [])}
                group = [i for i, call in enumerate(calls[:index]) if i not in deferred
                         and call.get('service') == EMPTY_BED and isinstance(call.get('data'), dict)
                         and any(call['data'].get('shelterBedId') == bed for bed in beds)]
                if group:
                    removal_groups[index] = [*group, index]
                    deferred.update(group)
        except (ValueError, KeyError, TypeError) as exc:
            return {'code':200, 'currentTime':int(time.time()), 'messages':[],
                    'data':{'calls':[{'id':str(c.get('id','')), 'code':400,
                                     'data':{}, 'message':str(exc)[:200]} for c in calls]}}
        initial = self._resolve_blocked_birthdays(initial)
        if any(c.get('service') == 'ClientStartupService/GetStartupInfo' for c in calls):
            initial = self._resolve_final_journeys(initial, ident.player_id)
        current = initial
        mapped_revision = None
        results={}
        check_birth_cost = False
        for index, call in enumerate(calls):
            if index in deferred:
                continue
            if index in removal_groups:
                group = removal_groups[index]
                results.update(zip(group, self._shelter_removal_group(ident, [calls[i] for i in group], sequences=[sequences[i] for i in group])))
                continue
            if not isinstance(call,dict):raise ValueError('Invalid original call')
            service=call.get('service','')
            data=call.get('data',{})
            if _V21_VERBOSE_RPC and service == 'ClientUserService/HandleUserNotification':
                if _V21_VERBOSE_RPC:
                    print('[LF TRACE] Incoming:', repr(data), flush=True)
            rpc_started = perf_counter()
            code=200;message='';response={}
            if not isinstance(service,str) or len(service)>160 or not isinstance(data,dict):
                code=400;message='Invalid service or request body'
            elif service in OPTIONAL_EMPTY:
                response={}
            elif service != LOCAL_AD_REWARD and service not in ACHIEVEMENT_SERVICES|TUTORIAL_SERVICES|NORMAL_READ|ECONOMY_SERVICES|CLOTHING_EQUIP_SERVICES|LEARNING_SERVICES|BUILDING_SERVICES|QUEST_SERVICES|USER_BUNDLE_SERVICES|PROGRESSION_SERVICES|WANT_SERVICES|DATING_SERVICES|FRIEND_READS|MARRIAGE_SERVICES|FAMILY_SERVICES|BABY_CHARM_SERVICES|HABITAT_SERVICES|FUN_SERVICES|SKILL_SERVICES|{REGIONAL_TASK, CHOOSE_SKILL, INTERACTIVE_SERVICE, COLLECT, RECRUIT, 'ClientStartupService/ProcessOfflineConsumption', 'ClientUserService/ProgressArea', 'ClientUserService/UnlockArea', 'ClientVillagerService/MoveVillagers', 'ClientVillagerService/SetName', 'ClientTaskService/StartGatheringTask', 'ClientTaskService/StartCraftingTask', 'ClientTaskService/StartBuildingTask', 'ClientTaskService/StartFarmingTask', 'ClientTaskService/StartFishingTask', 'ClientTaskService/StartHuntingTask', 'ClientTaskService/HarvestTask', 'ClientTaskService/InstantCompleteTaskCurve', 'ClientVillager/Consume', 'ClientVillager/ReleaseXp'}:
                code=501;message='Original gameplay rule not implemented: '+service
            else:
                try:
                    snapshot=self.repo.refresh_snapshot(current)
                    current = snapshot
                    world=(snapshot.payload.get('originalSave') or {}).get('normal')
                    if mapped_revision != snapshot.revision:
                        outward,inward=mappings(world,ident.player_id) if isinstance(world,dict) else ({},{})
                        mapped_revision = snapshot.revision
                    canonical=translate(data,inward)
                    response=self._execute(ident,call,service,canonical,snapshot.payload.get('originalSave'),
                                           legacy_import=snapshot.format=='legacy.profile+tutorial.v1', sequence=sequences[index])
                    response=translate(response,outward)
                    check_birth_cost |= service in BIRTH_COST_CHECKS
                except InsufficientGems as exc:
                    code=400
                    message=str(exc)
                    response=exc.reply()
                    LOG.warning('%s', message)
                except NotImplementedError as exc:
                    code=501;message=str(exc)
                except PermissionError as exc:
                    code=403;message=str(exc)
                except DuplicateActionConflict as exc:
                    code=409;message=str(exc)
                except (ValueError,KeyError,TypeError) as exc:
                    code=400;message=str(exc)[:200]
                    if service in {'ClientVillagerService/SetName','ClientUserHashService/SetVillagerName','ClientUserHashService/SetActiveSequence'}:
                        LOG.warning('VLFTUE rejected %s: %s',service,message)
                    if service == 'ClientBuildingService/CreateUserBuildingTask':
                        LOG.warning('V9 foundation rejected: area=%r type=%r reason=%s',
                                    data.get('areaId'), data.get('buildingTaskTypeId'), message)
            # Regional task tracing: only task metadata, no names or identities.
            if _V21_VERBOSE_RPC and isinstance(service, str) and service.startswith('ClientTaskService/') and isinstance(data, dict):
                if _V21_VERBOSE_RPC:
                    print('[Regional V2]', service, 'code=', code, 'message=', message,
                          'taskTypeId=', data.get('taskTypeId'), 'areaId=', data.get('areaId'),
                          'hasVillager=', bool(data.get('villagerId')),
                          'hasSource=', bool(data.get('userMaterialSourceId')), flush=True)
            if _V21_VERBOSE_RPC and service in ACHIEVEMENT_SERVICES:
                if _V21_VERBOSE_RPC:
                    print('[Achievements]', service, code, message, flush=True)
            if _V21_VERBOSE_RPC and (service in {river_rescue.SERVICE, river_rescue.FINISH} or service in river_rescue.SPAWN_SERVICES or service in {'ClientQuestService/AddQuest', 'ClientQuestService/CompleteQuest', 'ClientTaskService/StartBuildingTask', 'ClientTaskService/HarvestTask'}):
                if _V21_VERBOSE_RPC:
                    print('[River Rescue RPC]', service, 'code=', code, 'message=', message,
                          'data=', repr(data)[:500], flush=True)
            # RIVER_RESCUE_V5_TRACE
            if _V21_VERBOSE_RPC and isinstance(service, str) and (('Learning' in service or 'UnlockMaterial' in service) or (service.startswith('ClientMaterialService/') and code != 200)):
                if _V21_VERBOSE_RPC:
                    print('[Learning V5]', service, 'code=', code, 'message=', message,
                          'data=', repr(data)[:500], flush=True)
            if _V21_VERBOSE_RPC and (service in FUN_SERVICES or service in {'ClientVillager/Consume', INTERACTIVE_SERVICE}):
                if _V21_VERBOSE_RPC:
                    print('[Wants V3 RPC]', service, 'code=', code, 'message=', message,
                          'data=', repr(data)[:400], flush=True)
            if _V21_VERBOSE_RPC and isinstance(service, str) and service.startswith('ClientUserStory/') and service not in {river_rescue.SERVICE, river_rescue.FINISH}:
                if _V21_VERBOSE_RPC:
                    print('[Story V3 RPC]', service, 'code=', code, 'message=', message,
                          'data=', repr(data)[:400], flush=True)
            noisy_payment = False  # Android V7: keep original diagnostics for unsupported services.
            if not noisy_payment:
                audit_wire(service,data,response,code,message)
            # V13: HTTP 200 can hide a rejected game RPC. Record only safe
            # timing/status metadata, not request bodies, identifiers or tokens.
            diagnostic = getattr(self, 'v13_diagnostic', None)
            if diagnostic is not None:
                try:
                    diagnostic.rpc(service, code, (perf_counter() - rpc_started) * 1000,
                                   data, response, sequence=sequences[index],
                                   slot=call.get('id'), conflict=(code == 409))
                except Exception:
                    pass  # Diagnostics must not mask a committed RPC.
            phase = RPC_TIMING_PHASES.get(service) if isinstance(service, str) else None
            if phase is not None:
                self.repo.observe(phase, (perf_counter() - rpc_started) * 1000)
            if code==501 and not noisy_payment:
                try:record_missing(self.repo,'RPC',service,501)
                except Exception:pass
            if isinstance(service,str) and not noisy_payment:
                try:record_original_call(self.repo,service,code,response,data,message)
                except Exception:pass
            results[index] = {'id':str(call.get('id','')),'code':code,
                              'data':response,'message':message}
        now = int(time.time())
        latest = self.repo.refresh_snapshot(current) if calls else initial
        state = (latest.payload.get('originalSave') or {}).get('normal')
        # LOCAL_DAILY_SPIN_V1
        if isinstance(state, dict) and isinstance(state.get('user'), dict):
            daily_status = self.economy.daily_spin_status(state, now)
            for row in results.values():
                if row.get('code') != 200: continue
                wire = row.get('data')
                if not isinstance(wire, dict): continue
                user = wire.get('user')
                if isinstance(user, dict) and ('userLevel' in user or 'userLevelID' in user or 'NextDailySpinAt' in user):
                    # Copy to avoid mutating an existing cached operation receipt.
                    row['data'] = {**wire, 'user': {**user, **daily_status}}
        messages = []
        if check_birth_cost and isinstance(state, dict):
            self._log_unaffordable_birth(state, now)
        if isinstance(state, dict):
            notices = self.life_stages.messages(state, ident.player_id, now)
            if state.get('npcMarriageRequests'):
                notices.extend(self.marriage.messages(state, now, ident.player_id))
            refresh = state.get('storageInventoryRefresh')
            if (refresh and refresh['areaId'] == state['areaId']
                    and any(call.get('service') != ACK_MESSAGE for call in calls)):
                # ServerProcessMessages type 1 asks InventoryListener to fetch
                # GetUserMaterialTypes. Keep it pending until the client requests inventory.
                notices.append({'id': refresh['id'], 'messageTypeId': 1, 'data': {}})
            if notices:
                outward, _ = mappings(state, ident.player_id)
                messages = translate(notices, outward)
        return {'code':200,'currentTime':now,'messages':messages,
                'data':{'calls':[results[i] for i in range(len(calls))]}}

    def _shelter_removal_group(self, ident, calls, *, sequences=None):
        snapshot = self.repo.read_village(ident.village_id)
        save = snapshot.payload.get('originalSave')
        _, inward = mappings(save['normal'], ident.player_id)
        operations = []
        code, message = 200, ''
        try:
            for index, call in enumerate(calls):
                self._execute(ident, call, call['service'], translate(call['data'], inward), save,
                              legacy_import=snapshot.format == 'legacy.profile+tutorial.v1',
                              pending=operations, sequence=sequences[index] if sequences is not None else None)
            outcomes = self.repo.mutate_group(ident.village_id, operations)
            responses = [response for _, response, _ in outcomes]
        except (ValueError, KeyError, TypeError, DuplicateActionConflict) as exc:
            code = 409 if isinstance(exc, DuplicateActionConflict) else 400
            message = str(exc)[:200]
            responses = [{} for _ in calls]
        for call, response in zip(calls, responses, strict=True):
            try:record_original_call(self.repo, call['service'], code, response, call['data'], message)
            except Exception:pass
            yield {'id':str(call.get('id','')),'code':code,'data':response,'message':message}

    def _resolve_final_journeys(self, snapshot, owner):
        at = int(time.time())
        state = (snapshot.payload.get('originalSave') or {}).get('normal')
        if not isinstance(state, dict): return snapshot
        due = sorted(p['id'] for p in final_journey.due(state, self.world, at))
        if not due: return snapshot
        signature = hashlib.sha256(repr(due).encode()).hexdigest()
        def resolve(payload):
            normal = payload['originalSave']['normal']
            retired = final_journey.archive_due(normal, self.world, owner, at)
            if retired:
                self._achievement_update(normal, at)
                if _V21_VERBOSE_RPC:
                    print('[Final Journey V1] archived:', len(retired), flush=True)
            return {'finalJourneyVillagerIds': retired}
        updated, _, _ = self.repo.mutate(snapshot.village_id,
            operation_key='original:final-journey-v1:'+signature,
            request={'action':'final-journey','villagers':due}, change=resolve)
        return updated

    def _resolve_blocked_birthdays(self, snapshot):
        at = int(time.time())
        state = (snapshot.payload.get('originalSave') or {}).get('normal')
        if not isinstance(state, dict):
            return snapshot
        due = sorted((person['id'], birthday)
                     for person, birthday in self.life_stages.blocked_birthdays(state, at))
        if not due:
            return snapshot
        signature = hashlib.sha256(repr(due).encode()).hexdigest()

        def resolve(payload):
            normal = payload['originalSave']['normal']
            for person, _ in self.life_stages.blocked_birthdays(normal, at):
                # The native dialog cannot submit a choice if every skill is mastered.
                self.life_stages.complete(normal, person, 0, at)
            return {}

        updated, _, _ = self.repo.mutate(snapshot.village_id, operation_key=f'original:maxed-birthday:{signature}',
                                         request={'action': 'complete-maxed-birthdays'}, change=resolve)
        return updated

    def _log_unaffordable_birth(self, state, now):
        try:
            balance = float(state.get('inventory', {}).get('323', 0))
        except (TypeError, ValueError):
            return
        for record in state.get('pregnancies', {}).values():
            if record.get('status') != 'pregnant' or not isinstance(record.get('readyAt'), int):
                continue
            try:
                cost = gem_price(self.world, record['readyAt'] - now, 'PregnancySkip')
            except KeyError:
                continue
            if balance < cost:
                LOG.warning('Birth skip costs %g gems. You have %g and need %g more. '
                            'You can close the panel and wait for the birth.',
                            cost, balance, cost - balance)
                return

    def _queue_inventory_refresh(self, normal):
        """Ask the client to re-fetch inventory on its next message poll.

        Wallet-only changes (gems added by the launcher or bought in the gem
        pack store) do not move the client's cached material list by themselves,
        so the HUD keeps the old balance until the world reloaded.  This is the
        same pending notice the client already raises when a village switches
        area.
        """
        message = 'local-storage-refresh-' + uuid.uuid4().hex
        normal['storageInventoryRefresh'] = {'id': message, 'areaId': normal['areaId']}
        normal['storageInventoryMessages'] = [
            *normal.get('storageInventoryMessages', [])[-7:], message]

    def _execute(self, ident, call, service:str, data:dict, save, *, legacy_import=False, pending=None, sequence=None)->dict:
        if not isinstance(save,dict):raise ValueError('Original tutorial not initialised; log in again')
        if service in FRIEND_READS:
            normal=save.get('normal')
            if not isinstance(normal,dict):raise ValueError('Normal world required')
            now=int(time.time())
            if friends_due(normal,self.world,now):
                def tick_friends(payload):
                    friends_advance(payload['originalSave']['normal'],self.world,now)
                    return {}
                self.repo.mutate(ident.village_id,operation_key=f'friends-tick:{uuid.uuid4()}',
                    request={'service':'friends-tick'},change=tick_friends)
                normal=self.repo.read_village(ident.village_id).payload['originalSave']['normal']
            return friend_rpc(normal,ident.player_id,now,self.world,service,data)
        # Native Cross Area Task panel: inspect the actual region, not travel.
        if service=='ClientStartupService/GetAreaContent' and 'inspectArea' in data:
            if set(data)!={'inspectArea'}:raise ValueError('Ambiguous area inspection')
            normal=save.get('normal')
            if not isinstance(normal,dict):raise ValueError('Normal world required')
            area=self.areas.destination(data['inspectArea'])
            if area>int(normal['user'].get('maxAreaId',1)):raise ValueError('Area has not been unlocked')
            if area not in normal.get('initializedAreas',[1]):raise ValueError('Area has not been initialized')
            # Never run travel hooks, inventory reconciliation or mutate saved camera.
            view={**normal,'areaId':area}
            now=int(time.time())
            result=self.world.area_content(view,area,now,inspect_only=True)
            self.wants.daily.project_energy(result['areaJson']['entities'],now)
            return result
        if service in NORMAL_READ and service!='ClientStartupService/GetAreaContent':
            normal = save.get('normal') or {}
            if (service != 'ClientMaterialService/GetUserMaterialTypes'
                    or not normal.get('storageInventoryRefresh')):
                return self._normal_read(save,service,data,ident)
        if service in {'ClientUserHashService/GetUserHash',
                       'ClientSettingService/GetUserGameSettings'}:
            result, changed=self.tutorial.run(save,service,data)
            assert changed is False
            return result
        # Client RPC IDs alone are not unique across sessions. Bind to the session token.
        call_id=call.get('id')
        # When id missing, reject mutation rather than risk duplicate reward grants.
        if call_id is None or len(str(call_id))>120:raise ValueError('Valid original call ID required')
        operation_key=(f'original:{ident.session_token}:slot:{sequence}' if sequence is not None
                       else f'original:{ident.session_token}:{call_id}')
        def apply(payload):
            save=payload.get('originalSave')
            if not isinstance(save,dict):raise ValueError('Missing tutorial save')
            normal=save.get('normal')
            now=int(time.time())
            if normal:
                normal['lastDailyActivityAt']=max(normal.get('lastDailyActivityAt',0),now)
            if service == LOCAL_AD_REWARD:
                if not normal: raise ValueError('Normal world required for local ads')
                return self.local_ads.claim(normal, ident, data)
            if service == ACK_NOTICE and normal and final_journey.claim(normal, self.world, data, now):
                return {}
            # LOCAL_FRIENDS_CLAIM_V2
            lf_gift = None
            if service == ACK_NOTICE and normal:
                lf_id = str(data.get('userNotificationId', ''))
                lf_records = normal.get('localMaterialRequests', [])
                lf_gift = next(
                    (g for g in lf_records if str(g['id']) == lf_id),
                    None
                )
                if _V21_VERBOSE_RPC:
                    print('[Local Friends] Lookup:', lf_id,
                          'Found:', lf_gift is not None, flush=True)
            if service == ACK_NOTICE and lf_gift is not None:
                def grant(state, material_id, quantity):
                    material_id = str(material_id)

                    if int(material_id) <= 0 or material_id in {'7', '323'}:
                        raise ValueError('Invalid gift material')

                    self.materials.defs.item('material_type', int(material_id))

                    if material_id in self.materials.storage_materials:
                        raise ValueError('Invalid storage gift')

                    inventory = state.setdefault('inventory', {})
                    inventory[material_id] = (
                        inventory.get(material_id, 0) + quantity
                    )

                    if _V21_VERBOSE_RPC:
                        print('[Local Friends] Added:', quantity,
                              'material:', material_id,
                              'total:', inventory[material_id], flush=True)

                outcome = self.community.local_friends.accept(
                    normal, lf_gift['id'], now, grant
                )
                items = self.materials.list_items(normal)
                result = {
                    'inventory': items,
                    'userMaterialTypes': items,
                    'result': {
                        'inventory': items,
                        'userMaterialTypes': items
                    }
                }
                if _V21_VERBOSE_RPC:
                    print('[Local Friends] Claim:', outcome, flush=True)
            elif service in ACHIEVEMENT_SERVICES:
                if not normal:
                    if service in {'ClientAchievement/GetUserAchievements',
                                   'ClientAchievement/GetUnReceievedUserGameAchievements'}:
                        result={'result':[]}
                    else:
                        raise ValueError('Normal world required for achievements')
                else:
                    result=self.achievements.operate(normal,service,data,now,self.materials)
            elif service == 'ClientMaterialService/GetUserMaterialTypes':
                result = self._normal_read(save, service, data, ident)
                normal.pop('storageInventoryRefresh', None)
            elif service=='ClientUserService/ProgressArea':
                if save.get('normal'):
                    raise ValueError('Initial bridge transition already completed')
                if save['userHash']['activeSequence']!=217:
                    raise ValueError('Original FTUE checkpoint 217 required')
                save['normal']=self.world.bridge(save,int(time.time()))
                self.materials.restore_starter_tools(save['normal'])
                self.habitats.migrate(save['normal'],int(time.time()))
                self.fun.migrate(save['normal'])
                save['gameSettings']={'activeSequenceId':'410','activeSequence':'410',
                     'lastViewedArea':'1'}
                self.progression.sync_script_assignments(save)
                self.materials.restore_starter_tools(save['normal'])
                self.world.reconcile_authored(save['normal'], 1, now)
                result={'scenarioId':save['normal']['scenarioId'],
                        'areaId':save['normal']['areaId']}
            elif service=='ClientUserService/UnlockArea':
                normal=save.get('normal')
                if not normal:raise ValueError('Normal world required')
                result=self.areas.unlock(normal,data.get('areaId'),int(time.time()))
                self.quests.reconcile_travel(normal, now)
                result['userQuests'] = self.quests.ensure_level_stories(normal, now)
            elif service=='ClientUser/IncreaseLevel':
                normal=save.get('normal')
                if not normal:raise ValueError('Normal world required for level-up')
                rng=save.setdefault('rng',new_state())
                result=self.progression.increase_level(normal,data,operation_key,
                                                       self.economy,rng)
                # RR_ANDROID_V1_4: return the event on level-up, not only after reload.
                river_rescue.ensure(normal, self.defs, self.quests, now)
                river_rescue.attach_event(result, normal, now)
                # Commit alongside level and wheel rewards. The next original
                # GetQuests/area refresh can immediately see the new objective.
                result['userQuests'] = self.quests.ensure_level_stories(normal, now)
            elif service=='ClientUser/CompleteTutorial':
                normal=save.get('normal')
                if not normal:raise ValueError('Normal world required for tutorial completion')
                now=int(time.time())
                normal.setdefault('tutorialCompletedAt',now)
                save.setdefault('gameSettings',{})['isFtueComplete']='1'
                self.progression.sync_script_assignments(save)
                result={}
            elif service in HABITAT_SERVICES:
                normal=save.get('normal')
                if not normal and service=='ClientUserShelterService/ResetHappinessTimer':
                    result,_=self.tutorial.run(save,service,data,ident.player_id)
                elif not normal:
                    raise ValueError('Normal world required for fire and shelter actions')
                else:
                    result,_=self.habitats.operate(normal,service,data,
                                                  int(time.time()),operation_key,legacy_import=legacy_import)
            elif service==INTERACTIVE_SERVICE:
                if not normal:raise ValueError('Normal world required for interactive activities')
                result=self.wants.interactive.perform(normal,data,now)
            elif service=='ClientStartupService/ProcessOfflineConsumption':
                if not normal:raise ValueError('Normal world required for offline consumption')
                result={'OfflineConsumptionMessageModel':normal.pop('offlineConsumption', []),
                        'inventory':self.materials.list_items(normal)}
            elif service in FUN_SERVICES:
                normal=save.get('normal')
                if not normal:raise ValueError('Normal world required for fun activities')
                rng=save.get('rng')
                if rng is None:
                    rng=save['rng']=new_state()
                result=self.fun.perform(normal,data,int(time.time()),operation_key,rng)
            elif service=='ClientUserBundleService/CreateUserBundle':
                normal=save.get('normal')
                if not normal:raise ValueError('Normal world required')
                bundle_id=data.get('bundleId')
                if isinstance(bundle_id,bool) or not isinstance(bundle_id,int):
                    raise ValueError('Bundle identifier required')
                self.defs.item('bundle',bundle_id)
                existing=next((row for row in normal.setdefault('bundles',[])
                               if row.get('bundleTypeId')==bundle_id),None)
                if existing is None:
                    existing={'bundleTypeId':bundle_id,'date':int(time.time()),'ignore':'true'}
                    normal['bundles'].append(existing)
                    normal['revision']=int(normal.get('revision',0))+1
                result={'userBundles':[copy.deepcopy(existing)]}
            elif service=='ClientVillager/ReleaseXp':
                normal=save.get('normal')
                if not normal:raise ValueError('Normal world required for XP collection')
                result=self.wants.release_xp(normal,data)
            elif service=='ClientVillager/Consume':
                normal=save.get('normal')
                if not normal:raise ValueError('Normal world required for consumption')
                result=self.wants.consume(normal,data,int(time.time()),operation_key)
            elif service=='ClientStartupService/GetAreaContent':
                normal=save.get('normal')
                if not normal:raise ValueError('Normal world required')
                # REGIONAL_SERVER_SYNC_V2: compare actual inventory, not projected markers.
                stock_before = dict(normal.get('inventory', {}))
                self.buildings.reconcile_boulder_foundation(normal)
                self.quests.reconcile_travel(normal, now)
                previous_area = normal['areaId']
                result=self.areas.view(normal,data.get('areaId'),now)
                self.quests.ensure_level_stories(normal, now)
                revision_before_rr = normal.get('revision', 0)
                farm_repaired = self.buildings.reconcile_farm_foundations(normal)
                self.wants.clear_foreign_fun_wants(normal, now)
                self.family.prune_child_wants(normal, now)
                rr_existing = isinstance(normal.get(river_rescue.KEY), dict)
                river_rescue.ensure(normal, self.defs, self.quests, now)
                if rr_existing and previous_area != normal['areaId'] and normal['areaId'] == 1:
                    river_rescue.resume_existing(normal, self.defs, self.quests, now)
                river_rescue.recover_adoption(normal, self.defs, now, ident.player_id)
                if farm_repaired or normal.get('revision', 0) != revision_before_rr:
                    result.update(self.world.area_content(normal, normal['areaId'], now))
                if farm_repaired or normal['areaId'] != previous_area:
                    message = 'local-storage-refresh-' + uuid.uuid4().hex
                    normal['storageInventoryRefresh'] = {'id': message, 'areaId': normal['areaId']}
                    normal['storageInventoryMessages'] = [
                        *normal.get('storageInventoryMessages', [])[-7:], message]
                # RIVER_RESCUE_V4_AREA
                river_rescue.attach_event(result, normal, now)
                if river_rescue.KEY in normal:
                    if _V21_VERBOSE_RPC:
                        print('[River Rescue V5] Area event:', result.get('UserStoryEvents'), flush=True)
                area_inventory_audit(stock_before, normal, previous_area)
                # Native InventoryListener handles absolute balances; never feed
                # a full snapshot to V4's additive area parser.
                save.setdefault('gameSettings', {})['lastViewedArea'] = str(normal['areaId'])
                self.wants.daily.project_energy(result['areaJson']['entities'],now)
            elif service == REGIONAL_TASK:
                if not normal:raise ValueError('Normal world required')
                result = start_remote(self.work, normal, data, now)
                self.family.prune_child_wants(normal, now)
                if _V21_VERBOSE_RPC:
                    print('[Cross Area V1] Assigned', 'taskTypeId=', data['taskTypeId'],
                          'workArea=', data['areaId'], flush=True)
            elif service in self.work.TYPES:
                normal=save.get('normal')
                if not normal:raise ValueError('Normal world required')
                river_rescue.guard_work(normal, service, data, now, quests=self.quests)
                result=self.work.start(normal,service,data,now)
                self.family.prune_child_wants(normal, now)
                job = normal['workAreas'][result['workAreaId']]
                if _V21_VERBOSE_RPC:
                    print('[Regional V2] Assigned', 'taskTypeId=', job['taskTypeId'],
                          'viewArea=', normal['areaId'], 'workArea=', job['position']['areaId'],
                          'seconds=', job['completionTime'] - job['createdAt'], flush=True)
            elif service=='ClientTaskService/HarvestTask':
                normal=save.get('normal')
                if not normal:raise ValueError('Normal world required')
                # Log only task identifiers and success/failure, no account tokens.
                try:
                    result=self.work.harvest(normal,data,now)
                    river_rescue.note_harvest(normal, self.defs, data, now)
                except Exception as exc:
                    if _V21_VERBOSE_RPC:
                        print('[Work recovery] Harvest failed:', data.get('taskTypeId'),
                              data.get('workAreaId'), type(exc).__name__, str(exc), flush=True)
                    raise
                if _V21_VERBOSE_RPC:
                    print('[Work recovery] Harvest OK:', data.get('taskTypeId'),
                          data.get('workAreaId'), flush=True)
            elif service=='ClientTaskService/InstantCompleteTaskCurve':
                normal=save.get('normal')
                if not normal:raise ValueError('Normal world required')
                result=self.work.instant_complete(normal,data,now)
            elif service=='ClientVillagerService/MoveVillagers':
                normal=save.get('normal')
                if not normal:raise ValueError('Normal world required')
                result=self.areas.move(normal,data,int(time.time()))
                result['inventory'] = self.materials.list_items(normal)
            elif service in LEARNING_SERVICES:
                normal=save.get('normal')
                if not normal:raise ValueError('Normal world required for material learning')
                result=self.learning.apply(normal,service,data,int(time.time()))
            elif service in CLOTHING_EQUIP_SERVICES:
                if not normal:raise ValueError('Normal world required for clothing')
                from .clothing_equip import apply as change_clothing
                result=change_clothing(self.defs,self.materials,normal,service,data)
            elif service in ECONOMY_SERVICES:
                normal=save.get('normal')
                if not normal:raise ValueError('Normal world required')
                now=int(time.time())
                if service=='ClientMaterialService/BuyMaterialType':
                    result=self.economy.buy_material(normal,data,operation_key)
                elif service=='ClientMaterialService/BuyClothing':
                    from .clothing_shop import buy_clothing
                    result=buy_clothing(self.economy,normal,data,operation_key)
                elif service=='ClientMaterialService/BuyStoreItem':
                    result=self.economy.buy_store_item(normal,data,operation_key)
                    store_id=data.get('storeItemId')
                    if (isinstance(store_id,int) and not isinstance(store_id,bool)
                            and store_id>=GEM_PACK_OFFSET):
                        # The gem dialog is refreshed by the prepared client; the
                        # HUD wallet needs the same pending notice the launcher's
                        # Add Gems path uses so the new balance appears at once.
                        self._queue_inventory_refresh(normal)
                elif service=='ClientMaterialService/SellMaterialType':
                    result=self.economy.sell_material(normal,data,operation_key)
                else:
                    rng=save.get('rng')
                    if rng is None:
                        rng=save['rng']=new_state()
                    result=self.economy.daily_spin(normal,data,now,operation_key,rng)
            elif service in {COLLECT, RECRUIT}:
                if not normal:raise ValueError('Normal world required for the villager collection')
                result = (collect_villager(normal, data) if service == COLLECT else
                          self.baby_charms.recruit_from_collection(normal, data, now, ident.player_id))
            elif service in BUILDING_SERVICES:
                normal=save.get('normal')
                if not normal:raise ValueError('Normal world required')
                if service=='ClientBuildingService/CreateUserBuildingTask':
                    river_rescue.guard_place(normal, data, now)
                    result=river_rescue.place_chapter(normal,self.buildings,data,now)
                elif service=='ClientBuildingService/DeleteUserBuildingTask':
                    result=self.buildings.delete(normal,data)
                elif service=='ClientUserDecorItemService/CreateUserDecorItem':
                    result=self.buildings.place_decor(normal,data)
                elif service=='ClientUserDecorItemService/DeleteUserDecorItem':
                    result=self.buildings.delete_decor(normal,data)
                elif service=='ClientUserMaterialSourceService/DeleteUserMaterialSource':
                    result=self.buildings.delete_material_source(normal,data)
                elif service=='ClientUtilityService/UpdatePosition':
                    result=self.buildings.update_position(normal,data)
                elif service=='ClientFarmingService/PlaceFarmPlot':
                    result=self.buildings.place_farm_plot(normal,data)
                elif service in self.buildings.AREA_EQUIPMENT:
                    result=self.buildings.place_area_equipment(normal,service,data)
                else:
                    result=self.buildings.delete_fun(normal,data)
            elif service == CHOOSE_SKILL:
                if not normal:
                    raise ValueError('Normal world required for coming of age')
                result = self.life_stages.choose_skill(normal, data, now)
            elif service in SKILL_SERVICES:
                normal=save.get('normal')
                if not normal:raise ValueError('Normal world required for skill training')
                result=self.villagers.buy_skills(
                    normal,data,int(time.time()),self.materials,
                    bundle=service=='ClientVillagerService/BuySkillsBundle')
            elif service in {'ClientVillagerService/SetName', 'ClientUserHashService/SetVillagerName'}:
                self.tutorial.rename_villager(save, data, ident.player_id)
                result={}
            elif service in QUEST_SERVICES:
                normal=save.get('normal')
                if not normal:raise ValueError('Normal world required for quest operations')
                if service in river_rescue.SPAWN_SERVICES:
                    # The original Cure Baby post-story sequence can request
                    # the family before the separate FinishStory RPC arrives.
                    rr = normal.get(river_rescue.KEY, {})
                    if (rr.get('stage') == 45 and str(data.get('wanderingVillagerSetId')) == '5'
                            and str(data.get('areaId')) == '1'
                            and river_rescue.verified_harvest(normal, self.defs, 45, now) is not None):
                        river_rescue.commit_chapter(normal, self.defs, self.quests, 45, now)
                    result = river_rescue.spawn(normal, self.defs, data, now, ident.player_id)
                elif service == river_rescue.FINISH:
                    result = river_rescue.finish(normal, self.defs, self.quests, data, now)
                elif service == river_rescue.SERVICE:
                    result = river_rescue.status(normal, self.defs, self.quests, data, now)
                elif service == RETIRE:
                    rng = save.get('rng')
                    if rng is None: rng = save['rng'] = new_state()
                    result = farewell_event.finish(normal, self.world, data, now, ident.player_id, self.economy, rng)
                elif service.endswith('AddQuest') and data.get('questTypeId') == FAREWELL_QUEST:
                    result = farewell_event.begin(normal, self.world, data, now)
                elif service.endswith('AddQuest'):
                    result = river_rescue.add(normal, self.defs, self.quests, data, now)
                else:
                    result = river_rescue.complete(normal, self.defs, self.quests, data, now)
                    self.quests.ensure_level_stories(normal, now)
            elif service in FAMILY_SERVICES | BABY_CHARM_SERVICES:
                if not normal:
                    raise ValueError('Normal world required for family operations')
                rng = save.get('rng')
                if rng is None:
                    rng = save['rng'] = new_state()
                handler = self.family if service in FAMILY_SERVICES else self.baby_charms
                result = handler.operate(normal, service, data, now, ident.player_id, rng)
            elif service in DATING_SERVICES | MARRIAGE_SERVICES:
                if not normal:
                    raise ValueError('Normal world required for relationship operations')
                if service in DATING_SERVICES:
                    rng = save.get('rng')
                    if rng is None:
                        rng = save['rng'] = new_state()
                    result = self.dating.operate(normal, service, data, now, ident.player_id,
                                                 rng, self.marriage)
                else:
                    remaining = (self.life_stages.acknowledge(normal, service, data, ident.player_id, now)
                                 if service in {ACK_MESSAGE, ACK_NOTICE} else data)
                    if service == ACK_MESSAGE and remaining is not None:
                        value = remaining.get('userMessageIds')
                        if isinstance(value, str) and value:
                            other = [message.strip() for message in value.split(',')
                                     if message.strip() not in normal.get('storageInventoryMessages', [])]
                            remaining = {**remaining, 'userMessageIds': ','.join(other)} if other else None
                    result = (self.marriage.operate(normal, service, remaining, now, ident.player_id)
                              if remaining is not None else {})
            elif service in WANT_SERVICES:
                normal=save.get('normal')
                if not normal:raise ValueError('Normal world required for want generation')
                if service == farewell_event.SERVICE:
                    result = farewell_event.generate(normal, self.world, self.wants, int(time.time()))
                else:
                    result=self.wants.generate(normal,service,int(time.time()))
            else:
                result,_=self.tutorial.run(save,service,data,ident.player_id)
                if service=='ClientSettingService/SaveGameSetting' and data.get('key') in {'activeSequence','activeSequenceId','isFtueComplete'}:
                    self.progression.sync_script_assignments(save)
                    if normal:
                        self.materials.restore_starter_tools(normal)
            if isinstance(normal, dict) and service not in ACHIEVEMENT_SERVICES:
                self.achievements.observe(normal, now)
            return result
        request = {'service': service, 'data': data}
        if pending is not None:
            pending.append((operation_key, request, apply))
            return {}
        committed, result, replayed=self.repo.mutate(ident.village_id,operation_key=operation_key,request=request,change=apply)
        diagnostic = getattr(self, 'v13_diagnostic', None)
        if diagnostic is not None:
            try: diagnostic.commit(service, data, result, committed, replayed)
            except Exception: pass  # diagnostic must never mask a committed action
        # SERVER_CONSISTENCY_V1: the repository returns the original receipt
        # on exact retries. Keep reward/operation identity, but never send an
        # outdated absolute inventory or task deadline after later actions.
        if replayed and service in {'ClientTaskService/HarvestTask',
                                    'ClientTaskService/InstantCompleteTaskCurve'}:
            current=(committed.payload.get('originalSave') or {}).get('normal')
            if isinstance(current,dict):
                result={**result, 'inventory':self.materials.list_items(current)}
                if service == 'ClientTaskService/InstantCompleteTaskCurve':
                    job=current.get('workAreas',{}).get(data.get('workAreaId'))
                    if isinstance(job,dict) and 'completionTime' in job:
                        result['completionTime']=job['completionTime']
        if replayed and (service in self.work.TYPES or service == REGIONAL_TASK):
            current=(committed.payload.get('originalSave') or {}).get('normal')
            if isinstance(current,dict):
                job=current.get('workAreas',{}).get(result.get('workAreaId'))
                if isinstance(job,dict) and 'completionTime' in job:
                    result={**result, 'completionTime':job['completionTime']}
                    if (job.get('status') in ('working','ready') and
                            (service == REGIONAL_TASK or job.get('position',{}).get('areaId') != current.get('areaId'))):
                        result['status']=int(int(time.time()) >= job['completionTime'])
        if replayed and service == 'ClientMaterialService/GetUserMaterialTypes':
            current=(committed.payload.get('originalSave') or {}).get('normal')
            if isinstance(current,dict):
                result={**result, 'user':dict(current['user']),
                        'inventory':self.materials.list_items(current)}
        if service in CLOTHING_EQUIP_SERVICES and replayed:
            from .clothing_equip import replay as replay_clothing
            current=(committed.payload.get('originalSave') or {}).get('normal')
            if isinstance(current,dict):
                result=replay_clothing(self.defs,self.materials,current,service,data)
        # V21: receipt replay must not roll absolute inventory back after other
        # purchases/harvests. Do not execute or charge the purchase again.
        if replayed and service in {'ClientMaterialService/BuyMaterialType',
                                    'ClientMaterialService/SellMaterialType',
                                    'ClientMaterialService/BuyStoreItem'}:
            current=(committed.payload.get('originalSave') or {}).get('normal')
            if isinstance(current,dict):
                result=self.economy._inventory_response(current)
        if service=='ClientMaterialService/BuyClothing' and replayed:
            current=(committed.payload.get('originalSave') or {}).get('normal')
            if isinstance(current,dict):
                result={'inventory':self.materials.list_items(current)}
        # SERVER_REGIONAL_SYNC_V1: response-only refresh after commit, including retries.
        if service=='ClientStartupService/GetAreaContent':
            state=(committed.payload.get('originalSave') or {}).get('normal')
            if isinstance(state,dict):
                result=refresh_area_work(result,state,data.get('areaId'),self.work,self.materials,int(time.time()),replayed)
            result=safe_area_reply(result)
        return result

    def _achievement_update(self, state, at, *args, **kwargs):
        # Achievement bookkeeping must not break an otherwise valid gameplay action.
        try:
            self.achievements.observe(state, at)
        except Exception:
            LOG.exception('Achievement progress update failed; gameplay kept')

    def _normal_read(self, save:dict, service:str, data:dict, ident=None)->dict:
        world=save.get('normal')
        if not isinstance(world,dict):raise ValueError('Normal village is not available yet')
        if service=='ClientStartupService/GetStartupInfo':
            now=int(time.time())
            result=self.world.startup(world,now)
            rr = river_rescue.wire(world, now)
            if rr is not None:
                result.setdefault("UserStoryEvents", []).append(rr)
                if _V21_VERBOSE_RPC:
                    print("[River Rescue] Startup:", rr, flush=True)
            self.wants.daily.project_energy(result['world']['entities'],now)
            result['OfflineConsumptionMessageModel']=self._offline_inbox_summary()
            return result
        if service=='ClientBuildingService/GetUserBuildingTasks':
            return self.buildings.list_foundations(world)
        if service=='ClientStartupService/GetAreaContent':
            now=int(time.time())
            return river_rescue.attach_event(self.world.area_content(world,data.get('areaId'),now), world, now)
        if service=='ClientMaterialService/GetUserMaterialTypes':
            return {'user':dict(world['user']),'inventory':self.materials.list_items(world)}
        if service=='ClientVillagerService/GetUserGachaVillagers':
            return read_collection(world)
        if service=='ClientVillagerService/GetVillagerRelations':
            return self.villagers.history(world,data,int(time.time()),ident.player_id)
        if service=='ClientVillagerService/GetVillagerSkills':
            return self.villagers.skills(world,data)
        if service=='ClientQuestService/GetQuests':return {'userQuests':self.quests.wire_quests(world)}
        if service=='ClientUserBundleService/GetUserBundles':return {'userBundles':list(world.get('bundles',[]))}
        if service=='ClientUserService/GetUserPayments':return {'userPayments':list(world.get('payments',[]))}
        if service in MARRIAGE_READS:
            now = int(time.time())
            result = self.marriage.read(world, service, data, now, ident.player_id)
            if service == 'ClientUserService/GetUserNotifications':
                result['userNotifications'].extend(self.life_stages.notifications(world, ident.player_id, now))
                result['userNotifications'].extend(final_journey.notifications(world, self.world, now))
            return result
        if service=='ClientStartupService/GetStartupInfoForExtras':
            return {'OfflineConsumptionMessageModel':self._offline_inbox_summary()}
        if service=='ClientWant/AllWants':return {'result':list(world.get('wants',[]))}
        if service=='ClientData/GetGemSaleData':
            # Every gem pack is free on the local server.  Always serve the
            # non-payer authored set: it is the only GemPurchaseSet that carries
            # the HUDSaleTag/HeaderSubtitleBanner layout keys used by the store
            # HUD.  Local purchases never create Google Play payments, so the
            # payer/non-payer split is meaningless here.
            gem_sets = self.defs.matching('GemPurchaseSet', 'PayerType', '2')
            if not gem_sets:
                gem_sets = self.defs.rows('GemPurchaseSet')
            if not gem_sets:
                return {'result': {'GemSaleBehaviours': []}}
            gem_set = gem_sets[0]
            set_id = gem_set['id']
            # Get all items for this GemPurchaseSet
            items = self.defs.matching('GemPurchaseSetItem', 'GemPurchaseSet', str(set_id))
            # Build GemSaleBehaviours records: GemPurchaseSetId, Priority, StartEpoch, EndEpoch
            behaviours = []
            for item in items:
                start_epoch = max(0, int(item.get('StartEpoch') or 0))
                try:
                    end_epoch = int(item.get('EndEpoch') or GEM_SALE_END_EPOCH)
                except (TypeError, ValueError):
                    end_epoch = GEM_SALE_END_EPOCH
                if end_epoch <= 0:
                    end_epoch = GEM_SALE_END_EPOCH
                behaviours.append({
                    'GemPurchaseSetId': str(item.get('GemPurchaseSet', set_id)),
                    'Priority': str(item.get('Priority', item.get('PanelOrder', '0'))),
                    'StartEpoch': str(start_epoch),
                    'EndEpoch': str(min(end_epoch, GEM_SALE_END_EPOCH)),
                })
            return {'result': {'GemSaleBehaviours': behaviours}}
        raise NotImplementedError(service)

    @staticmethod
    def _offline_inbox_summary() -> dict:
        # Client script 1971 counts a nonzero summary as a request, but its
        # consumption panel (script 3400) is a no-op in this client.
        return {'DrinksQuantity': 0, 'FoodQuantity': 0, 'TotalXp': 0}
