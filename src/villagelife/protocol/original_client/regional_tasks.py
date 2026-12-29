"""Client V1 cross-area orders, using only existing normal work validation."""
from __future__ import annotations
import math
import copy
from villagelife.persistence.history import active_work
from .indexes import entities_for_id

SERVICE = 'ClientTaskService/StartRegionalTask'
SERVICES = {'1': 'ClientTaskService/StartCraftingTask',
            '3': 'ClientTaskService/StartGatheringTask',
            '4': 'ClientTaskService/StartFarmingTask',
            '8': 'ClientTaskService/StartFishingTask',
            '9': 'ClientTaskService/StartHuntingTask'}


def start_remote(rules, state, data, at):
    """Resolve a *real*, free production object and run normal server work rules.

    This is an explicit client extension: the normal StartGatheringTask missing-
    source fallback is not relaxed. No fake entities or inventory are generated.
    """
    if set(data) != {'villagerId', 'taskTypeId', 'areaId'}:
        raise ValueError('Regional task requires a villager, task and region')
    area = data['areaId']
    task_id = data['taskTypeId']
    if type(area) is not int or area not in (1, 2, 3) or area > int(state['user']['maxAreaId']):
        raise ValueError('Regional task village is not unlocked')
    if type(task_id) is not int:
        raise ValueError('Regional task ID must be an integer')
    actor_id = data['villagerId']
    actors = entities_for_id(state, actor_id, 'villager_type')
    if len(actors) != 1 or rules.world._area(actors[0]) != area:
        raise ValueError('Selected villager is not a resident of the requested village')
    actor = actors[0]
    if not actor.get('serverPersisted', True) or str(actor.get('isCommunityVillager','false')).lower() in {'true','1'}:
        raise ValueError('Selected villager is not an owned resident')
    task = rules.defs.item('task', task_id)
    family = task.get('taskType')
    if family not in SERVICES:
        raise ValueError('Unsupported regional production task')
    # Never allocate a second job while the existing one still awaits harvest.
    jobs = [job for job in active_work(state) if job.get('status') in {'working','ready'}]
    # V12.14.10: never reuse another resident's work when a different
    # villager is selected. The per-resident retry below is authoritative.
    existing = [job for job in jobs if job.get('villagerId') == actor_id]
    if existing:
        # A repeated click in the off-map dialog is a retry of the same
        # order, not permission to spend materials/start a second job.
        if len(existing)==1:
            job=existing[0]
            if (job.get('taskTypeId')==task_id and rules.world._area(job)==area
                    and isinstance(job.get('startResponse'),dict)):
                response=copy.deepcopy(job['startResponse'])
                response['completionTime']=job['completionTime']
                response['status']=int(at>=job['completionTime'])
                return response
        raise ValueError('Villager already has an uncollected task')
    if family in ('8','9'):
        # The normal work entry validates region, real parent, source and recipe.
        # This extension may be called only for a remote region.
        if area == state.get('areaId'):
            raise ValueError('Use the native local task order in the current village')
        result=rules.start(state,SERVICES[family],dict(data),at)
        result['status']=int(at>=result['completionTime'])
        return result
    entities = [e for e in state['world']['entities'] if rules.world._area(e) == area]
    if family == '4' and not any(e.get('templateType') == 'farm_building' for e in entities):
        raise ValueError('No farm house in the task village')
    sources=[]
    for e in entities:
        kind=e.get('templateType'); source_id=e.get('id')
        if not isinstance(source_id,str) or not e.get('serverPersisted',True):continue
        pos=e.get('position',{})
        if any(type(pos.get(k)) not in (float,int) or not math.isfinite(pos[k]) for k in ('x','y')):continue
        count=sum(j.get('sourceId')==source_id for j in jobs)
        if family=='3' and kind=='material_source':
            if count or str(rules.defs.item('material_source',e['templateId'])['task'])!=str(task_id):continue
        elif family=='4' and kind=='farming_plot':
            if count:continue
        elif family=='1' and kind=='workshop':
            workshop=rules.defs.item('workshop',e['templateId'])
            if str(task['workAreaType']) not in workshop['tableIDs'].split(',') or count>=int(workshop['tableCount']):continue
        else:continue
        sources.append(e)
    if not sources:raise ValueError('No free compatible source in the task village')
    actor_pos=actor.get('position',{})
    ax=float(actor_pos.get('x',0)); ay=float(actor_pos.get('y',0))
    source=min(sources,key=lambda e:(math.hypot(e['position']['x']-ax,e['position']['y']-ay),e['id']))
    position=source['position']
    # REGIONAL_WORK_POSITION_V1: use the same source-relative site as native StartTask.
    from .work_position import gathering_anchor
    anchor=gathering_anchor(rules.defs,source,task) if family=='3' else None
    request={**data,'x':position['x'],'y':position['y'],'rotation':position.get('rotation',0)}
    if anchor is not None:request.update(anchor)
    request['userFarmPlotId' if family=='4' else 'userMaterialSourceId']=source['id']
    # Work.start remains the authority for age, tools, skill/duration,
    # requirements, existing jobs, source matching, costs and rewards.
    result=rules.start(state,SERVICES[family],request,at)
    result['status']=int(at>=result['completionTime'])
    return result
