"""Mountain gameplay: use actual authored source IDs and regional building rules."""
from copy import deepcopy
import math
from villagelife.persistence.history import active_work

REGION=3
REGIONAL_KINDS={'workshop','HuntingLodgeType','fishing_hut','farm_building','farming_plot','fun_building','shelter'}


def area(entity):
    return int(entity.get('position',{}).get('areaId',0))


def finite(value):
    return type(value) in (int,float) and math.isfinite(value)


def normalize_gathering(rules,state,data,source_id,task_id,work_area):
    """Repair the work-area anchor only after a real source is verified.

    An explicit unknown/foreign source is never substituted. Missing IDs can
    be recovered only for an unambiguous exact task. No worker is moved.
    """
    if work_area != REGION:
        return data,source_id
    local=[e for e in state['world']['entities'] if e.get('templateType')=='material_source'
           and area(e)==REGION and e.get('serverPersisted',True)]
    if source_id:
        candidates=[e for e in local if e.get('id')==source_id]
        if not candidates:
            # Refuse aliases that collide with a real source ID in another area.
            if any(e.get('id')==source_id and area(e)!=REGION for e in state['world']['entities']):
                raise ValueError('Task source must be in the villager village')
            candidates=[e for e in local if e.get('originalSeedId')==source_id]
        if len(candidates)!=1:
            raise ValueError('Mountain gathering source not found or ambiguous')
    else:
        candidates=[e for e in local if str(rules.defs.item('material_source',e['templateId']).get('task'))==str(task_id)]
        if len(candidates)!=1:
            raise ValueError('Mountain gathering requires an unambiguous resource source')
    source=candidates[0]
    if str(rules.defs.item('material_source',source['templateId']).get('task'))!=str(task_id):
        raise ValueError('Task does not match resource source')
    pos=source['position']
    if not all(finite(pos.get(k)) for k in ('x','y')):
        raise ValueError('Mountain source has invalid saved coordinates')
    fixed={**data,'userMaterialSourceId':source['id']}
    # REGIONAL_WORK_POSITION_V1: retain the native authored work site.
    from .work_position import gathering_anchor
    anchor=gathering_anchor(rules.defs,source,rules.defs.item('task',task_id)) or pos
    if (not all(finite(data.get(k)) for k in ('x','y')) or
            (math.hypot(data['x']-pos['x'],data['y']-pos['y'])>200 and
             math.hypot(data['x']-anchor['x'],data['y']-anchor['y'])>200)):
        fixed.update(x=anchor['x'],y=anchor['y'],rotation=anchor.get('rotation',0))
    if not finite(fixed.get('rotation',0)):
        fixed['rotation']=pos.get('rotation',0) if finite(pos.get('rotation',0)) else 0
    return fixed,source['id']


def ensure_sources(state,definitions,world,region,at):
    """Backfill only missing permanent Mountain sources at authored sites."""
    if region!=REGION or int(state.get('user',{}).get('maxAreaId',1))<REGION:
        return False
    entities=state['world']['entities']
    changed=False
    occupied_ids={e.get('id') for e in entities}
    # Do not recreate a removed source while an old work record still owns it.
    pending={j.get('sourceId') for j in active_work(state) if j.get('status') in ('working','ready')}
    for seed in world.authored(REGION):
        if seed.get('templateType')!='material_source' or area(seed)!=REGION:
            continue
        definition=definitions.item('material_source',seed['templateId'])
        if str(definition.get('IsPermanent'))!='1':continue
        ident=seed['id'];pos=seed['position']
        if not all(finite(pos.get(k)) for k in ('x','y')):continue
        if ident in occupied_ids or ident in pending:continue
        if any(area(e)==REGION and e.get('templateType')=='material_source' and
               (e.get('originalSeedId')==ident or (str(e.get('templateId'))==str(seed['templateId']) and
                e.get('position',{}).get('x')==pos['x'] and e.get('position',{}).get('y')==pos['y'])) for e in entities):continue
        if any(area(e)==REGION and e.get('templateType') in REGIONAL_KINDS|{'container_type','building_task','fire_type','material_source','decor_item'} and
               e.get('position',{}).get('x')==pos['x'] and e.get('position',{}).get('y')==pos['y'] for e in entities):continue
        obj=deepcopy(seed);obj['serverPersisted']=True
        entities.append(obj);occupied_ids.add(ident);changed=True
    if changed:state['revision']=int(state.get('revision',0))+1
    return changed


def validate_building_region(definitions,building,region):
    """Validate explicitly area-bound recipes involving Mountain only.

    Shared stores and area-0 materials keep their existing behaviour. Never
    infer a region from the building name or a prerequisite material.
    """
    if building.get('entityRef') not in REGIONAL_KINDS:return
    material=next((m for m in definitions.rows('material_type')
                   if str(m.get('id'))==str(building.get('materialType'))),None)
    if material is None:return
    authored=material.get('area')
    if str(authored) not in ('1','2','3'):return
    authored=int(authored)
    if REGION in (region,authored) and authored!=region:
        raise ValueError('Building recipe belongs in a different village')
