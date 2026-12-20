"""Transactional original-client work, construction and harvesting."""
from __future__ import annotations
from villagelife.persistence.history import active_work
from .indexes import entities_for_id
import copy
from decimal import Decimal
import math
import time
import uuid
from .catalog import OriginalDefinitions, matching
from .wants import OriginalWantRules
from .world import OriginalWorldRules
from .inventory import OriginalInventoryRules, spend_gems
from .buildings import OriginalBuildingRules
from .birth_skills import skill_type
import struct

class OriginalWorkRules:
    TYPES={'ClientTaskService/StartGatheringTask':'3',
           'ClientTaskService/StartCraftingTask':'1',
           'ClientTaskService/StartFarmingTask':'4',
           'ClientTaskService/StartFishingTask':'8',
           'ClientTaskService/StartHuntingTask':'9',
           'ClientTaskService/StartBuildingTask':'2'}
    EQUIPMENT_TASKS = {
        '8': ('userFishingBoatId', 'fishing_boat', 2, 'fishing_task', 'fishingLocationPosition'),
        '9': ('userHuntingSledId', 'HuntingSledType', 3, 'HuntingTask', 'huntingLocationPosition'),
    }

    def __init__(self,defs:OriginalDefinitions,inventory:OriginalInventoryRules|None=None):
        self.defs=defs
        self.world=OriginalWorldRules(defs)
        self.inventory=inventory or OriginalInventoryRules(defs)
        self.buildings=OriginalBuildingRules(defs,self.inventory)
        self.wants=OriginalWantRules(defs,self.inventory)

    @staticmethod
    def _n(value):
        number=Decimal(str(value))
        if not number.is_finite() or number<0:raise ValueError('Invalid material amount')
        return number

    def _duration(self, task: dict, actor: dict) -> int:
        duration = self._n(task['duration'])
        if duration != int(duration):
            raise NotImplementedError('Nonintegral duration rule not recovered')
        skill = int(task.get('skillId', 0))
        if not skill:
            return int(duration)
        skills = actor.get('skills', [])
        gathering = str(task.get('taskType')) == '3'
        # Script_3253_GetVillagerTaskDuration reads the first 18 native slots.
        # Keep other task families on their existing arithmetic and slot rules.
        if gathering:
            skills = skills[:18]
        ranks = sum(skill_type(row) == skill for row in skills)
        if not ranks:
            return int(duration)
        # Original Script 3253 subtracts the authored multiplier per matching
        # rank, caps the reduction at 75%, then truncates the adjusted seconds.
        reduction = self._n(self.defs.item('villager_skill', skill)['professionMultiplier'])
        if gathering:
            if duration >= 2**31 or reduction > 1:
                raise ValueError('Gathering duration or multiplier outside native range')
            def f32(value):
                return struct.unpack('<f', struct.pack('<f', float(value)))[0]
            factor = f32(1)
            for _ in range(ranks):
                factor = f32(factor - f32(reduction))
            adjusted = f32(f32(duration) * max(f32(0.25), factor))
            if adjusted >= 2**31:
                raise ValueError('Gathering duration outside native integer range')
            return int(adjusted)
        return int(duration * max(Decimal('0.25'), 1 - ranks * reduction))

    def start(self,state:dict,service:str,data:dict,at:int)->dict:
        expected=self.TYPES.get(service)
        if not expected:raise NotImplementedError('Original building task rules are not yet complete')
        task_id=data.get('taskTypeId')
        if type(task_id) is not int:raise ValueError('Task type ID must be integer')
        task=self.defs.item('task',task_id)
        if task.get('taskType')!=expected and not (expected=='2' and task.get('taskType')=='6'):
            raise ValueError('Task family mismatch')
        villager=data.get('villagerId')
        if not isinstance(villager,str):raise ValueError('Villager identifier required')
        equipment = self.EQUIPMENT_TASKS.get(expected)
        source_field = equipment[0] if equipment else ('userFarmPlotId' if expected == '4' else 'userMaterialSourceId')
        source_id = data.get(source_field)
        if (equipment or expected == '4') and not isinstance(source_id, str):
            if expected not in ('4', '8', '9') or source_id not in (None, 0):
                raise ValueError('Source identifier required')
        if expected == '3' and source_id is not None and not isinstance(source_id, str):
            raise ValueError('Source identifier must be a string')
        if expected=='1' and source_id is not None and not isinstance(source_id,str):
            raise ValueError('Source identifier must be a string')
        actors=entities_for_id(state, villager, 'villager_type')
        if len(actors)!=1:raise ValueError('Villager not found in this world')
        actor=actors[0]
        # The client may open a resource dialog from a different map.
        # Resolve the actual task region from the selected resident, never from
        # the camera. Explicit source IDs and all normal checks still apply.
        work_area = self.world._area(actor)
        view_area = int(state['areaId'])
        requested_area = data.get('areaId')
        if expected == '3' and work_area != view_area:
            # Native gathering serializes source IDs as strings. Treat only
            # explicit empty placeholders as missing, never a real unknown ID.
            if source_id in ('0', '(null)', 'null'):
                source_id = None
                data = {**data, 'userMaterialSourceId': None}
            if requested_area is None or (type(requested_area) is int and requested_area == 0):
                requested_area = work_area
        # V4.12.24: off-map hunting can omit the target area just like gathering.
        if expected in ('1','4','8','9') and view_area != work_area:
            if requested_area is None or (type(requested_area) is int and requested_area == 0):
                requested_area = work_area
        if type(requested_area) is not int or requested_area not in (work_area, view_area):
            raise ValueError('Task area does not match the selected villager')
        if work_area not in (1, 2, 3) or work_area > int(state.get('user', {}).get('maxAreaId', view_area)):
            raise ValueError('Task village is not unlocked')
        # Resolve absent equipment/plot only for a remote owned resident.
        # Explicit real IDs remain subject to normal strict source validation.
        if expected in ('4','8','9'):
            missing = source_id is None or (type(source_id) is int and source_id == 0) or source_id in ('', '0', 'null', '(null)')
            kind = {'4':'farming_plot','8':'fishing_boat','9':'HuntingSledType'}[expected]
            parent = {'4':'farm_building','8':'fishing_hut','9':'HuntingLodgeType'}[expected]
            if expected in ('8','9') and work_area != {'8':2,'9':3}[expected]:
                raise ValueError('Task equipment belongs in a different village')
            if missing and work_area == view_area:
                raise ValueError('Source identifier required')
            if work_area != view_area:
                if not actor.get('serverPersisted',True) or str(actor.get('isCommunityVillager','false')).lower() in ('true','1'):
                    raise ValueError('Selected worker is not an owned resident')
                if not any(e.get('templateType') == parent and self.world._area(e) == work_area
                           and e.get('serverPersisted',True) for e in state['world']['entities']):
                    raise ValueError('Required production building is missing in task village')
                jobs = [j for j in active_work(state) if j.get('status') in ('working','ready')]
                for j in jobs:
                    if (str(j.get('family')) == expected and j.get('villagerId') == villager
                            and j.get('taskTypeId') == task_id and j.get('position',{}).get('areaId') == work_area
                            and (missing or source_id == j.get('sourceId'))):
                        linked = entities_for_id(state,j['sourceId'],kind)
                        if len(linked)==1 and self.world._area(linked[0])==work_area and linked[0].get('serverPersisted',True):
                            reply=copy.deepcopy(j.get('startResponse') or {})
                            reply.update(workAreaId=j['id'],createdAt=j['createdAt'],completionTime=j['completionTime'],
                                         villager={'id':villager},status=int(at>=j['completionTime']))
                            return reply
                if missing:
                    occupied = {j.get('sourceId') for j in jobs}
                    choices = [e for e in state['world']['entities']
                               if e.get('templateType') == kind and self.world._area(e) == work_area
                               and e.get('serverPersisted',True) and isinstance(e.get('id'),str)
                               and e['id'] and e['id'] not in occupied and len(entities_for_id(state,e['id'])) == 1]
                    if not choices:
                        raise ValueError('No free production source in the task village')
                    source_id=min(choices,key=lambda e:(math.hypot(float(e['position']['x'])-float(actor['position']['x']),
                                                                float(e['position']['y'])-float(actor['position']['y'])),e['id']))['id']
                    data={**data,source_field:source_id}
        # Remote production is permitted; construction still requires the
        # owner to view its own region (including event-specific gates).
        if expected == '2' and (work_area != view_area or requested_area != work_area):
            raise ValueError('View the building village before starting construction')
        # A stale off-map material dialog can send StartGatheringTask again
        # instead of View. Return the existing real job (no extra costs or
        # replacement worker), for the same source or an unspecified source.
        if expected == '3' and work_area != view_area and actor.get('serverPersisted', True) and str(actor.get('isCommunityVillager','false')).lower() not in ('true','1'):
            from .remote_work_view import existing_remote_gathering
            existing = existing_remote_gathering(state, self.defs, at, task_id, work_area, source_id, actor_id=villager)
            if existing is not None:
                return existing
        # V4.12.4: remote material dialogs may omit the source ID. Choose a
        # real, available source of the exact recipe in the worker's own area.
        # Explicit IDs still go through the original strict validation.
        if expected == '3' and work_area != view_area and not source_id:
            from .remote_work_view import select_remote_gathering_source
            source = select_remote_gathering_source(state, self.defs, actor, task_id, work_area)
            source_id = source['id']
            from .work_position import gathering_anchor
            anchor = gathering_anchor(self.defs, source, task)
            data = {**data, 'userMaterialSourceId':source_id, **anchor}
        # MOUNTAIN_GAMEPLAY_V1: resolve verified sources before coordinate checks.
        from .mountain_gameplay import normalize_gathering, validate_building_region
        if expected == '3' and work_area == 3:
            data, source_id = normalize_gathering(self, state, data, source_id, task_id, work_area)
        actor_type=self.world.current_villager_type(actor,at)
        if actor_type.get('canWork')!='1':raise ValueError('Villager cannot work at this life stage')
        excluded=task.get('excludeVillagerSet','0')
        if excluded!='0' and any(row.get('villagerSet')==excluded and
                                  row.get('villagerType')==str(actor_type.get('id', actor['templateId']))
                                  for row in self.defs.rows('villager_set_item')):
            raise ValueError('Villager is excluded from this task')
        family='6' if expected=='2' and task.get('taskType')=='6' else expected
        upgrade_definition=None
        if family=='2':
            candidates=[v for v in state['world']['entities'] if v.get('templateType')=='building_task'
                        and self.world._area(v)==work_area
                        and str(self.defs.item('building_task',v['templateId']).get('taskId'))==str(task_id)]
            candidates.sort(key=lambda item:math.hypot(float(item['position']['x'])-float(data.get('x',0)),
                                                        float(item['position']['y'])-float(data.get('y',0))))
            if not candidates:raise ValueError('No matching construction foundation')
            source=candidates[0];source_id=source['id']
            self.buildings.completion_definition(source)
        elif family=='6':
            from .shared_storage import effective_template
            candidates=[]
            for upgrade in self.defs.rows('building_task'):
                if str(upgrade.get('taskId'))!=str(task_id) or str(upgrade.get('parentId'))=='-1':continue
                parent=self.defs.item('building_task',upgrade['parentId'])
                previous=self.defs.item('building_type',parent['buildingType'])
                self.buildings.completion_definition({'templateId':int(upgrade['id'])})
                for item in state['world']['entities']:
                    if (item.get('templateType')==previous['entityRef'] and
                        int(effective_template(state, item))==int(previous['entityID']) and
                        self.world._area(item)==work_area):candidates.append((item,upgrade))
            candidates.sort(key=lambda pair:math.hypot(float(pair[0]['position']['x'])-float(data.get('x',0)),
                                                        float(pair[0]['position']['y'])-float(data.get('y',0))))
            if not candidates:raise ValueError('No matching building available to upgrade')
            source,upgrade_definition=candidates[0];source_id=source['id']
        else:
            source_type = equipment[1] if equipment else {'3': 'material_source', '4': 'farming_plot', '1': 'workshop'}[expected]
            sources=[v for v in state['world']['entities'] if v.get('id')==source_id and v.get('templateType')==source_type]
            if expected == '3':
                # Off-map dialogs may have no instantiated source object. Only
                # resolve an absent ID when the selected worker's unlocked village
                # has exactly one authored source of this exact task. Never
                # substitute an arbitrary source for a supplied invalid ID.
                if not source_id:
                    if work_area == view_area:
                        raise ValueError('Source identifier required')
                    sources = [entity for entity in state['world']['entities']
                               if entity.get('templateType') == source_type
                               and self.world._area(entity) == work_area
                               and str(self.defs.item('material_source', entity['templateId'])['task']) == str(task_id)]
                    if len(sources) != 1:
                        raise ValueError('Remote gathering requires an unambiguous resource source')
                    source_id = sources[0]['id']
                elif not sources:
                    # Area seeding may rename a duplicate authored ID. Recover
                    # only its exact stored alias in the worker's own area.
                    sources = [entity for entity in state['world']['entities']
                               if entity.get('templateType') == source_type
                               and entity.get('originalSeedId') == source_id
                               and self.world._area(entity) == work_area]
                    if len(sources) == 1:
                        source_id = sources[0]['id']
            if expected in ('4','8','9') and source_id and not sources and work_area != view_area:
                sources=[entity for entity in state['world']['entities'] if entity.get('templateType')==source_type
                         and entity.get('originalSeedId')==source_id and self.world._area(entity)==work_area]
                if len(sources)==1:
                    source_id=sources[0]['id']
            if expected=='1' and source_id is None:
                sources = [
                    entity for entity in state['world']['entities']
                    if entity.get('templateType') == source_type
                    and self.world._area(entity) == work_area
                    and str(task['workAreaType']) in self.defs.item(
                        'workshop', entity['templateId'])['tableIDs'].split(',')
                ]
                sources.sort(key=lambda item: math.hypot(
                    float(item['position']['x'])-float(data.get('x',0)),
                    float(item['position']['y'])-float(data.get('y',0))))
            if not sources:raise ValueError('Source not found')
            if work_area != view_area and expected == '1' and source_id is None and len(sources) != 1:
                raise ValueError('Remote crafting requires an unambiguous workshop')
            if source_id is not None and len(sources) != 1:
                raise ValueError('Ambiguous task source')
            source=sources[0]
        # SHARED_STORAGE_ALL_REGIONS_V3
        if family in ('2', '6'):
            from .shared_storage import validate_start
            validate_start(state, source, upgrade_definition, self.defs)
        if family in ('2','6'):
            built = self.buildings.completion_definition(
                {'templateId':int(upgrade_definition['id'])} if upgrade_definition else source)
            validate_building_region(self.defs, built, work_area)
        if self.world._area(source)!=work_area:
            raise ValueError('Task source must be in the villager village')
        if family=='3':
            definition=self.defs.item('material_source',source['templateId'])
            if int(definition['task'])!=task_id:raise ValueError('Task does not match resource source')
        target_position = None
        if equipment:
            _, _, area, table, coordinates = equipment
            if work_area != area:
                raise ValueError('Task equipment belongs in a different village')
            target = next((row for row in self.defs.rows(table) if row.get('taskId') == str(task_id)), None)
            if target is None:
                raise ValueError('Unknown original equipment task')
            target_position = tuple(map(float, target[coordinates].split(',')))
        if family=='4' and not any(v.get('taskId')==str(task_id) for v in self.defs.rows('farming_task')):
            raise ValueError('Unknown original farming recipe')
        if family=='1':
            workshop=self.defs.item('workshop',source['templateId'])
            if str(task['workAreaType']) not in workshop['tableIDs'].split(','):
                raise ValueError('Recipe requires another workshop table')
        # Original field coordinates are proximity checks, never authority for creating resources.
        position={k:data.get(k,0) for k in ('x','y','rotation')}
        if any(type(value) not in (int,float) or not math.isfinite(value) for value in position.values()):
            raise ValueError('Invalid task position')
        anchors = [(float(source['position']['x']), float(source['position']['y']))]
        # REGIONAL_WORK_POSITION_V1: authored gathering offsets may exceed 200 units.
        from .work_position import gathering_anchor
        gather_anchor = gathering_anchor(self.defs, source, task) if family == '3' else None
        if gather_anchor is not None:
            anchors.append((gather_anchor['x'], gather_anchor['y']))
        if target_position is not None:
            anchors.append(target_position)
        if all(math.hypot(float(position['x']) - x, float(position['y']) - y) > 200 for x, y in anchors):
            if work_area != view_area and family in {'1', '3', '4', '8', '9'}:
                # A cross-map dialog may send camera-local coordinates. Only
                # a verified source (or unique compatible workshop) can supply
                # the authoritative task position; never teleport a villager.
                position.update(gather_anchor or {'x':source['position']['x'], 'y':source['position']['y'],
                                'rotation':source['position'].get('rotation', 0)})
            else:
                raise ValueError('Task position is not close to the source')
        # Keep the original site even when the off-map camera happens to
        # supply coordinates within the tolerance radius of the actual source.
        if work_area != view_area and family == '3' and gather_anchor is not None:
            position.update(gather_anchor)
        if work_area != view_area and equipment and target_position is not None:
            position.update(x=target_position[0], y=target_position[1],
                            rotation=source['position'].get('rotation',0))
        for previous in active_work(state):
            if previous['status']=='harvested':continue
            if previous['villagerId']==villager and previous['status']=='working' and previous['completionTime']>at:
                raise ValueError('Villager is already working')
            if family!='1' and previous['sourceId']==source['id']:
                raise ValueError('Resource source is already occupied')
        if family=='1':
            concurrent=sum(v['status']!='harvested' and v['sourceId']==source['id']
                           for v in active_work(state))
            if concurrent>=int(workshop['tableCount']):raise ValueError('Workshop is full')
        reward_set=task['rewardSet']
        rewards=matching(self.defs, 'reward_set_item', 'setId', reward_set) if reward_set!='0' else []
        # Authored sets can retain disabled alternatives (zero chance or zero
        # quantity). They cannot be awarded and do not make a deterministic
        # task random, e.g. the original wounded-deer rescue reward set.
        rewards = [row for row in rewards if self._n(row['chance']) > 0
                   and self._n(row['quantity']) > 0]
        if family in {'2','6'}:
            building=self.buildings.completion_definition(
                {'templateId':int(upgrade_definition['id'])} if upgrade_definition else source)
            if not any(str(row['materialType'])==str(building['materialType']) for row in rewards):
                rewards.append({'materialType':str(building['materialType']),'quantity':'1','chance':'1'})
        if not rewards or any(self._n(row['chance'])!=1 for row in rewards):
            raise NotImplementedError('Non-deterministic original reward selection is not recovered')
        level_requirements=[row for row in self.defs.rows('requirement_set_item')
                            if row['requirementSet']==str(task.get('levelRequirement','0'))]
        milestones = self.inventory.milestones(state)
        for requirement in level_requirements:
            key=str(requirement['materialType'])
            if self.inventory.requirement_quantity(state,key,milestones)<self._n(requirement['quantity']):
                raise ValueError('Task unlock requirement is not met: '+key)
        requirements=[row for row in self.defs.rows('requirement_set_item')
                      if row['requirementSet']==task['requirementSet']]
        costs={}
        for requirement in requirements:
            if requirement.get('villagers','undefined') not in ('undefined','0',''):
                raise NotImplementedError('Multi-villager task requirements not recovered')
            key=str(requirement['materialType'])
            cost=self._n(requirement['quantityUsed'])
            available=(self._n(state.get('inventory',{}).get(key,0)) if cost
                       else self.inventory.requirement_quantity(state,key,milestones))
            if available<self._n(requirement['quantity']):raise ValueError('Task material requirements not met')
            costs[key]=costs.get(key,Decimal(0))+cost
        for key,cost in costs.items():
            if self._n(state['inventory'].get(key,0))<cost:raise ValueError('Insufficient material for task')
        duration=self._duration(task,actor)
        # Task 6 is the original 10-second tutorial water action. Riverside's
        # Natural Spring Platform (59) reuses it in the normal world; old saves
        # may also contain Basic River Platform (1). Normal gameplay is 60s.
        # Keep the native task/source IDs, graphics, rewards and well timings.
        if (family == '3' and task_id == 6 and str(source.get('templateId')) in {'1', '59'}
                and str(definition.get('materialType')) == '6'):
            duration = 60
        response={'createdAt':at,'completionTime':at+duration,
                  'workAreaId':'local-work-'+uuid.uuid4().hex,'villager':{'id':villager}}
        for key,cost in costs.items():
            if key not in self.inventory.starter_tools:
                state['inventory'][key]=float(self._n(state['inventory'].get(key,0))-cost)
        if work_area != view_area:
            response['status']=int(at >= response['completionTime'])
        record={'id':response['workAreaId'],'status':'working','family':family,
                'taskTypeId':task_id,'sourceId':source['id'],'villagerId':villager,
                'createdAt':at,'completionTime':response['completionTime'],
                'position':{**position,'areaId':work_area},
                'rewards':[{'materialTypeId':int(row['materialType']),
                            'amount':float(self._n(row['quantity']))} for row in rewards],
                'startResponse':copy.deepcopy(response),
                'sourceRules':'authored task and chance-1 reward_set_item (no random modifiers)'}
        if family in {'2','6'} and source.get('templateType')=='building_task':
            record['sourceSnapshot']=copy.deepcopy(source)
        if upgrade_definition:record['upgradeDefinitionId']=int(upgrade_definition['id'])
        from .shared_storage import upgrade_anchor
        anchor = upgrade_anchor(state, record, self.defs)
        if anchor is not None:
            record['position'] = anchor
        state.setdefault('workAreas',{})[record['id']]=record
        state['revision']=int(state.get('revision',0))+1
        return response

    def harvest(self,state:dict,data:dict,at:int)->dict:
        ident=data.get('workAreaId');job=state.get('workAreas',{}).get(ident)
        if not job:raise ValueError('Unknown work area')
        if data.get('taskTypeId')!=job['taskTypeId']:
            raise ValueError('Harvest task does not match assigned work')
        from .shared_storage import storage_job_family
        if (state.get('areaId') != self.world._area(job)
                and storage_job_family(state, job, self.defs) is not None):
            raise ValueError('Collect the shared storage upgrade in its originating village')
        if job['status']=='cancelled':raise ValueError('Task was cancelled')
        if job['status']=='harvested':
            # A retransmission must never grant the reward a second time or
            # overwrite the client's current inventory with an old snapshot.
            answer=copy.deepcopy(job['harvestResponse'])
            answer['inventory']=self.inventory.list_items(state)
            return answer
        if at<job['completionTime']:raise ValueError('Task is not complete yet')
        for reward in job['rewards']:
            key=str(reward['materialTypeId'])
            state['inventory'][key]=float(self._n(state['inventory'].get(key,0))+
                                         self._n(reward['amount']))
        objects=self.buildings.complete(state,job) if job.get('family') in {'2','6'} else []
        # Crafting portable toys must notify the client immediately, just as
        # building a play structure does. Limit reconciliation to this reward
        # (or the just-completed play structure); never clear unrelated wants.
        acquired = {int(reward['materialTypeId']) for reward in job['rewards']
                    if self._n(reward['amount']) > 0}
        if objects and job.get('family') in {'2', '6'}:
            built = next(entity for entity in state['world']['entities'] if entity['id'] == objects[0]['id'])
            if built['templateType'] == 'fun_building':
                acquired.add(self.wants.fun_building_materials[int(built['templateId'])])
        fun_materials = acquired.intersection(int(row['materialType'])
                                             for row in self.defs.rows('fun_activity'))
        fun_materials.update(acquired.intersection(self.wants.fun_building_materials.values()))
        satisfied = (self.wants.clear_owned_fun_wants(state, at, fun_materials)
                     if fun_materials else [])
        answer={'objects':objects,'inventory':self.inventory.list_items(state),
                'SatisfiedWantModels':satisfied}
        job.update(status='harvested',harvestedAt=at,harvestResponse=copy.deepcopy(answer))
        state['revision']=int(state.get('revision',0))+1
        return answer

    def instant_complete(self,state:dict,data:dict,at:int)->dict:
        ident=data.get('workAreaId');job=state.get('workAreas',{}).get(ident)
        if not isinstance(job,dict):raise ValueError('Unknown work area')
        if job.get('status')=='cancelled':raise ValueError('Task was cancelled')
        if job.get('status')=='harvested' or job.get('instantCompleteReceipt'):
            return {'completionTime':job['completionTime'],'inventory':self.inventory.list_items(state)}
        remaining=max(0,int(job['completionTime'])-at)
        cost=self._instant_price(remaining) if remaining else 0
        spend_gems(state,cost)
        original=job['completionTime'];job['completionTime']=min(at,original)
        job['status']='ready'
        if isinstance(job.get('startResponse'),dict):job['startResponse']['completionTime']=job['completionTime']
        job['instantCompleteReceipt']={'completedAt':at,'gemsSpent':float(cost),
            'originalCompletionTime':original,'rule':'original float32 task-time gem curve'}
        state['revision']=int(state.get('revision',0))+1
        return {'completionTime':job['completionTime'],'inventory':self.inventory.list_items(state)}

    def _instant_price(self,remaining:int)->int:
        def f(value):return struct.unpack('<f',struct.pack('<f',value))[0]
        globals_={row['label']:row['value'] for row in self.defs.rows('global')}
        try:
            xs=[f(float(globals_['gemCurveVariableTaskTime'+key]))
                for key in ('1min','1hour','1day','1week')]
            ys=[f(float(globals_['gemCalcTaskValue'+str(i)])) for i in range(1,5)]
        except (KeyError,ValueError) as exc:
            raise NotImplementedError('Original instant-finish curve is unavailable') from exc
        t=min(f(float(remaining)),xs[-1]);index=0 if t<xs[1] else 1 if t<xs[2] else 2
        scale=f(f(xs[index+1]-xs[index])/f(ys[index+1]-ys[index]))
        return max(1,math.floor(f(ys[index]+f(f(t-xs[index])/scale))))

    def overlay(self, state: dict, at: int, area_id: int) -> list[dict]:
        result=[]
        for job in active_work(state):
            if job.get('status') in {'harvested', 'cancelled'} or self.world._area(job) != area_id:
                continue
            try:
                task=self.defs.item('task',job['taskTypeId'])
            except KeyError:
                continue
            from .work_position import projected_gather_position
            from .shared_storage import upgrade_anchor
            position = upgrade_anchor(state, job, self.defs) or projected_gather_position(state,self.defs,job,task)
            result.append({'id':job['id'],'templateType':'work_area','templateId':int(task['workAreaType']),
                           'taskTypeId':job['taskTypeId'],'serverPersisted':True,
                           'position':position,
                           'status':int(at>=job['completionTime']),
                           'villagerId':job['villagerId'],  # completed task identity for native inbox
                           'userMaterialSourceId':job['sourceId'],
                           'createdAt':job['createdAt'],'completionTime':job['completionTime']})
            # The native work_area parser reads the equipment-specific field
            # for farming, fishing and hunting. Keep the legacy generic alias.
            family=str(job.get('family', task.get('taskType','')))
            source_field={'4':'userFarmPlotId','8':'userFishingBoatId',
                          '9':'userHuntingSledId'}.get(family)
            if source_field:
                result[-1][source_field]=job['sourceId']
        from .shared_storage import project_work
        result.extend(project_work(state, self.defs, at, area_id))
        return result
