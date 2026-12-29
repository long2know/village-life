"""Wire-only projection of off-map gathering, using real saved IDs and regions.

A remote work record without its resource can be unusable in the native
material dialog. Send the linked resource as an already-persisted model,
just as the regional farm projector does. Never move or create a scene object.
"""
import copy
from collections import Counter
from .work_position import projected_gather_position, gathering_anchor
from .indexes import entities_for_id
from villagelife.persistence.history import active_work


def _linked_gathering(world, defs, job, area, at=None):
    if str(job.get('family',''))!='3' or job.get('status') not in ('working','ready'):
        return None
    if job.get('position',{}).get('areaId')!=area:
        return None
    if not all(isinstance(job.get(k),str) and job[k] for k in ('id','villagerId','sourceId')):
        return None
    sources=entities_for_id(world,job['sourceId'],'material_source')
    actors=entities_for_id(world,job['villagerId'],'villager_type')
    if len(sources)!=1 or len(actors)!=1:
        return None
    source,actor=sources[0],actors[0]
    if (source.get('position',{}).get('areaId')!=area or
            (actor.get('position',{}).get('areaId')!=area and (at is None or at<job['completionTime'])) or
            not source.get('serverPersisted',True) or
            not actor.get('serverPersisted',True) or
            str(actor.get('isCommunityVillager','false')).lower() in ('true','1')):
        return None
    try:
        task=defs.item('task',job['taskTypeId'])
        if str(task.get('taskType'))!='3' or gathering_anchor(defs,source,task) is None:
            return None
    except (KeyError,ValueError,TypeError,StopIteration):
        return None
    return source,actor,task


# All standard work families use the same canonical work record.
SOURCE_TYPES={'1':{'workshop'},'2':{'building_task'},'3':{'material_source'},
              '4':{'farming_plot'},'6':None,'8':{'fishing_boat'},'9':{'HuntingSledType'}}


def _linked_work(world, defs, job, region, at=None):
    family=str(job.get('family',''))
    if family=='3':return _linked_gathering(world,defs,job,region,at)
    if family not in SOURCE_TYPES or job.get('status') not in ('working','ready'):return None
    if job.get('position',{}).get('areaId')!=region:return None
    if not all(isinstance(job.get(k),str) and job[k] for k in ('id','villagerId','sourceId')):return None
    sources=entities_for_id(world,job['sourceId'])
    actors=entities_for_id(world,job['villagerId'],'villager_type')
    if len(sources)!=1 or len(actors)!=1:return None
    source,actor=sources[0],actors[0]
    if SOURCE_TYPES[family] is not None and source.get('templateType') not in SOURCE_TYPES[family]:return None
    if source.get('position',{}).get('areaId')!=region or (actor.get('position',{}).get('areaId')!=region and (at is None or at<job['completionTime'])):return None
    if not source.get('serverPersisted',True) or not actor.get('serverPersisted',True):return None
    if str(actor.get('isCommunityVillager','false')).lower() in ('true','1'):return None
    try:
        task=defs.item('task',job['taskTypeId'])
        if str(task['taskType'])!=family:return None
        from .shared_storage import storage_job_family
        # Shared storage retains its origin-only collection rule. Do not bind a
        # remote upgrade to a local container or return an unusable Collect.
        if storage_job_family(world,job,defs) is not None:return None
    except (KeyError,ValueError,TypeError,StopIteration):return None
    return source,actor,task


def project_remote_work(world, defs, at, area_id, local_entities):
    from .work import OriginalWorkRules
    remaining=max(0,200-sum(e.get('templateType')=='work_area' for e in local_entities))
    if not remaining or area_id not in (1,2,3):return []
    existing={e.get('id') for e in local_entities}
    max_area=min(3,int(world.get('user',{}).get('maxAreaId',area_id)))
    result=[]
    rules=OriginalWorkRules(defs)
    for region in range(1,max_area+1):
        if region==area_id:continue
        canonical={j['id']:j for j in active_work(world) if j.get('position',{}).get('areaId')==region and isinstance(j.get('id'),str)}
        for row in rules.overlay(world,at,region):
            if len(result)>=remaining:return result
            job=canonical.get(row.get('id'))
            if job is None or row['id'] in existing or _linked_work(world,defs,job,region,at) is None:continue
            result.append(row);existing.add(row['id'])
    return result


def project_remote_gathering(world, defs, at, area_id, local_entities):
    # Compatibility for older callers/tests.
    return [r for r in project_remote_work(world,defs,at,area_id,local_entities)
            if str(defs.item('task',r['taskTypeId'])['taskType'])=='3']


def project_remote_sources(world, defs, area_id, entities, jobs):
    if area_id not in (1,2,3):return []
    maximum=min(3,int(world.get('user',{}).get('maxAreaId',area_id)))
    seen={e.get('id') for e in entities}
    people=Counter(e.get('id') for e in entities if e.get('templateType')=='villager_type')
    canonical={j['id']:j for j in active_work(world) if isinstance(j.get('id'),str)}
    result=[]
    for row in jobs:
        region=row.get('position',{}).get('areaId')
        if row.get('templateType')!='work_area' or type(region) is not int or region not in (1,2,3) or region==area_id or region>maximum:continue
        job=canonical.get(row.get('id'))
        if job is None:continue
        linked=_linked_work(world,defs,job,region,job['completionTime'] if row.get('status')==1 else None)
        if linked is None:continue
        source,actor,_=linked
        if (row.get('userMaterialSourceId')!=source['id'] or row.get('villagerId')!=actor['id']
                or people[actor['id']]!=1 or source['id'] in seen):continue
        copy_source=copy.deepcopy(source)
        copy_source['templateId']=int(copy_source['templateId'])
        # V4.12.7: same native registration rule for a source linked to active work.
        copy_source['serverPersisted']=source.get('templateType') not in ('material_source','fishing_hut','fishing_boat')
        copy_source['position']['id']=str(copy_source.get('positionId') or copy_source['position'].get('id') or source['id']+'-position')
        result.append(copy_source);seen.add(source['id'])
    return result


def existing_remote_gathering(world, defs, at, task_id, area, source_id=None, *, actor_id):
    """Resolve stale remote Gather clicks to existing work, never duplicate it.

    If the client names a source, match that exact source or its verified
    authored alias. With no source only the selected resident's own matching uncollected job
    can be treated as a retry. Never return another resident's job.
    """
    if area==world.get('areaId') or area not in (1,2,3) or area>int(world.get('user',{}).get('maxAreaId',0)):
        return None
    pending=[]
    for job in active_work(world):
        if job.get('taskTypeId')!=task_id or job.get('villagerId')!=actor_id:continue
        linked=_linked_gathering(world,defs,job,area,at)
        if linked is None:continue
        source,_,_=linked
        if source_id and source_id != source['id']:
            if source_id != source.get('originalSeedId') or entities_for_id(world,source_id):continue
        pending.append(job)
    if not pending:return None
    job=min(pending,key=lambda j:(j['createdAt'],j['id']))
    reply=copy.deepcopy(job.get('startResponse') or {})
    reply.update(workAreaId=job['id'],createdAt=job['createdAt'],completionTime=job['completionTime'],
                 villager={'id':job['villagerId']},status=int(at>=job['completionTime']))
    return reply


def select_remote_gathering_source(world, defs, actor, task_id, region):
    """Choose nearest free real source, only for an absent off-map source ID."""
    import math
    task = defs.item('task', task_id)
    if str(task.get('taskType')) != '3':
        raise ValueError('Not a gathering task')
    if actor.get('position', {}).get('areaId') != region:
        raise ValueError('Selected villager is in a different village')
    if not actor.get('serverPersisted', True) or str(actor.get('isCommunityVillager','false')).lower() in ('true','1'):
        raise ValueError('Selected villager is not an owned resident')
    occupied = {j.get('sourceId') for j in active_work(world)
                if j.get('status') in ('working','ready')}
    position = actor['position']
    candidates = []
    for source in world['world']['entities']:
        ident = source.get('id')
        if (source.get('templateType') != 'material_source' or
                source.get('position', {}).get('areaId') != region or
                not source.get('serverPersisted', True) or
                not isinstance(ident, str) or not ident or ident in occupied):
            continue
        if len(entities_for_id(world, ident)) != 1:
            continue
        anchor = gathering_anchor(defs, source, task)
        if anchor is None:
            continue
        candidates.append((math.hypot(anchor['x']-position['x'],
                                      anchor['y']-position['y']), ident, source))
    if not candidates:
        raise ValueError('No free compatible source in the task village')
    return min(candidates, key=lambda row: (row[0],row[1]))[2]
