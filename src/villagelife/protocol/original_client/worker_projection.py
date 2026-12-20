"""Project active gathering workers at their authored pathing position.

This changes only outgoing scene models, never persisted resident positions.
Native Script_2656_VillagerGetWorkPosition chooses work-area tile plus
collision_component.villagerPathingPosition when collisionComponent is nonzero;
otherwise it uses the bound source tile plus work_area.villagerPosition.
"""
from collections import Counter
from math import isfinite
from villagelife.persistence.history import active_work
from .work_position import gathering_anchor


def area(row):
    return row.get('position', {}).get('areaId')


def pair(raw):
    parts = str(raw).split(',')
    if len(parts) < 2:
        return None
    try:
        x,y = map(float,parts[:2])
    except (ValueError,TypeError):
        return None
    if not isfinite(x) or not isfinite(y):
        return None
    return x,y


def worker_position(defs, source, task):
    work = gathering_anchor(defs, source, task)
    if work is None:
        return None
    try:
        definition = defs.item('work_area',task['workAreaType'])
        component = int(definition.get('collisionComponent',0))
        if component:
            base = work
            offset = pair(defs.item('collision_component',component)['villagerPathingPosition'])
        else:
            base = source['position']
            offset = pair(definition.get('villagerPosition',''))
        if offset is None:
            return None
        x,y = base['x']+offset[0],base['y']+offset[1]
        if not isfinite(x) or not isfinite(y):
            return None
        return {'x':x,'y':y}
    except (KeyError,ValueError,TypeError,AttributeError,StopIteration):
        return None


def project_local_gatherers(state, defs, at, region, entities):
    """Only a uniquely identified, still-working local resident can move in the wire copy."""
    if region not in (1,2,3):
        return []
    canonical = state.get('world',{}).get('entities',[])
    counts = Counter(e.get('id') for e in canonical)
    stored = {e['id']:e for e in canonical if isinstance(e.get('id'),str) and counts[e['id']]==1}
    wire_counts = Counter(e.get('id') for e in entities)
    wire = {e['id']:e for e in entities if isinstance(e.get('id'),str) and wire_counts[e['id']]==1}
    jobs = [j for j in active_work(state) if j.get('status')=='working'
            and type(j.get('completionTime')) in (int,float) and j['completionTime']>at]
    busy = Counter(j.get('villagerId') for j in jobs)
    result=[]
    for j in jobs:
        if area(j)!=region or str(j.get('family'))!='3' or busy[j.get('villagerId')]!=1:
            continue
        actor=stored.get(j.get('villagerId')); visual=wire.get(j.get('villagerId'))
        source=stored.get(j.get('sourceId')); visual_source=wire.get(j.get('sourceId'))
        if not all(isinstance(e,dict) and area(e)==region for e in (actor,visual,source,visual_source)):
            continue
        if actor.get('templateType')!='villager_type' or visual.get('templateType')!='villager_type' or not actor.get('serverPersisted',True):
            continue
        if str(actor.get('isCommunityVillager','false')).lower() in ('true','1'):
            continue
        if source.get('templateType')!='material_source' or visual_source.get('templateType')!='material_source':
            continue
        try:
            task=defs.item('task',j['taskTypeId'])
            pos=worker_position(defs,source,task)
        except (KeyError,TypeError,ValueError,AttributeError,StopIteration):
            continue
        if pos is None:
            continue
        # Never change region, rotation, identity, equipment or canonical state.
        previous=dict(visual['position'])
        visual['position']={**previous,**pos}
        result.append({'job':j['id'],'task':j['taskTypeId'],'worker':actor['id'],
                       'source':source['id'],'old':{k:previous.get(k) for k in ('x','y')},
                       'new':pos,'site':gathering_anchor(defs,source,task)})
    return result
