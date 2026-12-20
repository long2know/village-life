"""Server-only response freshness and minimal, opt-in regional diagnostics."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import os
import json
from threading import Lock
from villagelife.persistence.history import active_work
from .remote_work_view import project_remote_work, project_remote_sources

LOG_PATH = Path(__file__).resolve().parents[4] / 'Cross-Area-Server-Report.jsonl'
_LOCK = Lock()
AREA = 'ClientStartupService/GetAreaContent'
STARTUP = 'ClientStartupService/GetStartupInfo'
MATERIALS = 'ClientMaterialService/GetUserMaterialTypes'

def _short_id(value):
    return hashlib.sha256(str(value).encode()).hexdigest()[:12] if value else None

def _summary(row):
    pos = row.get('position', {})
    return {'idHash':_short_id(row.get('id')), 'task':row.get('taskTypeId'),
            'area':pos.get('areaId'), 'status':row.get('status'),
            'createdAt':row.get('createdAt'), 'completionTime':row.get('completionTime'),
            'hasVillager':bool(row.get('villagerId')),
            'hasSource':bool(row.get('userMaterialSourceId')),
            'workerHash':_short_id(row.get('villagerId')),
            'sourceHash':_short_id(row.get('userMaterialSourceId')),
            'position':{k:pos.get(k) for k in ('x','y','rotation')}}

def _write(record):
    return None

def refresh_area_work(result, state, requested, work_rules, inventory, at, replayed=False):
    # The original operation is already committed; an optional projection must
    # not turn a successful transaction into an apparent failure.
    try:
        return _refresh_area_work(result,state,requested,work_rules,inventory,at,replayed)
    except (ValueError, KeyError, TypeError, AttributeError, StopIteration, NotImplementedError, OSError) as exc:
        _write({'event':'area_refresh_error','errorType':type(exc).__name__})
        return result

def _refresh_area_work(result, state, requested, work_rules, inventory, at, replayed=False):
    """Refresh only the derived work list and shared inventory after commit.

    Never mutate state or re-run an operation. Project only validated remote models.
    Do not merge a historical response for a different map with the active map.
    """
    try:
        area = int(requested)
    except (ValueError, TypeError):
        area = state.get('areaId')
    if area != state.get('areaId') or area not in (1, 2, 3):
        _write({'event':'area_refresh_skipped','requested':area,'active':state.get('areaId'),'replayed':bool(replayed)})
        return result
    if replayed:
        # A receipt is a historical snapshot. Do not resurrect old structures
        # or omit newly completed ones when an area RPC is retransmitted.
        fresh = work_rules.world.area_content(state, area, at)
        result = {**result, **fresh}
        work_rules.wants.daily.project_energy(result['areaJson']['entities'], at)
        from .river_rescue import attach_event
        attach_event(result, state, at)
    entities = result.get('areaJson', {}).get('entities')
    if not isinstance(entities, list):
        return result
    # REGIONAL_STORAGE_REAL_CONTAINERS_V1: refresh the storage presentation
    # even when the previous area response was replayed. Do not send stock.
    from copy import deepcopy
    from .shared_storage import project_decor
    # Remove earlier remote resource projections before rebuilding: an
    # already-harvested job must not leave a stale clickable source model.
    rest = [deepcopy(e) for e in entities if e.get('templateType') != 'work_area'
            and not (e.get('templateType') != 'villager_type'
                     and e.get('position',{}).get('areaId') in (1,2,3) and e.get('position',{}).get('areaId') != area)]
    project_decor(rest, work_rules.defs, state)
    # REGIONAL_WORKER_PROJECTION_V2: local resident coordinates are independent of job coordinates.
    from .worker_projection import project_local_gatherers
    workers = project_local_gatherers(state, work_rules.defs, at, area, rest)
    jobs = work_rules.overlay(state, at, area)
    remote_jobs = project_remote_work(state, work_rules.defs, at, area, rest + jobs)
    rest += project_remote_sources(state, work_rules.defs, area, rest, remote_jobs)
    jobs += remote_jobs
    work_rules.world.project_regional_farms(state,area,rest)
    work_rules.world.project_open_travel_paths(state,rest)
    # Work records retain the original server ID and region (storage has its
    # existing, separately implemented visual mirror). No additional job.
    seen = set()
    unique = []
    for row in jobs:
        if row.get('id') not in seen:
            seen.add(row.get('id'))
            unique.append(row)
    result = {**result, 'areaJson':{**result['areaJson'],'entities':rest+unique}}
    observe_world(state, area, 'post_commit_refresh', rest+unique)
    return result

def audit_wire(service, data, response, code, message=""):
    if not _interesting(service):
        return
    try:
        # Keep rejection categories useful without exporting arbitrary strings.
        reasons=('Task source must be in the villager village','Task does not match resource source',
                 'Area has not been unlocked','Area has not been initialized','Ambiguous area inspection',
                 'Unknown local quest','Quest objective has not been reached',
                 'Mountain gathering source not found or ambiguous','Mountain gathering requires an unambiguous resource source')
        reason=next((v for v in reasons if isinstance(message,str) and message.startswith(v)),None)
        _write({'event':'rpc_wire','service':service,'code':code,'reason':reason,
                'request':_safe_fields(data),'reply':_reply_summary(response)})
    except Exception:
        pass


# REGIONAL_SERVER_SYNC_V2

def safe_area_reply(result):
    """Strip even historical/replayed snapshots before the additive V4 hook."""
    if isinstance(result,dict) and 'inventory' in result:
        return {key:value for key,value in result.items() if key!='inventory'}
    return result

def area_inventory_audit(before, state, previous_area):
    try:
        after=state.get('inventory',{})
        changes={str(k):{'before':before.get(k,0),'after':after.get(k,0)}
                 for k in set(before)|set(after) if before.get(k,0)!=after.get(k,0)}
        _write({'event':'area_inventory_delta','fromArea':previous_area,
                'area':state.get('areaId'),'changes':changes})
    except Exception:
        pass

# V12.14.10-D2: bounded read-only wire observation. No auth, names, chat or raw payloads.
import re as _diag_re
from time import perf_counter as _diag_clock
from itertools import count as _diag_count
_BATCHES = _diag_count(1)
_ID_FIELDS = {
    'id','villagerId','userMaterialSourceId','workAreaId','userFarmPlotId',
    'userFishingBoatId','userHuntingSledId','userBuildingId','userTaskId',
    'buildingId','sourceId','workerId','userVillagerId','userObjectId','userQuestId',
    'userBuildingTaskId','userCraftingStationId','materialSourceId',
    'targetId','objectId','userStructureId','parentId','farmPlotId','fishingBoatId'
}
_NUM_FIELDS = {
    'areaId','inspectArea','taskTypeId','buildingTaskTypeId','materialTypeId',
    'templateId','status','createdAt','completionTime','startTime','endTime',
    'x','y','rotation','quantity','amount','level','buildingTypeId','materialSourceTypeId',
    'userLevel','userLevelID','maxAreaId','taskId','duration','progress','isWorking','isReady',
    'questTypeId','serverPersisted','isUnlocked','storyId','scenarioId'
}
def _safe_fields(obj):
    if not isinstance(obj,dict): return {}
    out = {'fields': sorted(str(k)[:80] for k in obj)[:100]}
    for k in _ID_FIELDS:
        if k in obj:
            value=obj[k]
            if isinstance(value,(int,str)):
                out[k+'Hash']=_short_id(value)
                if value in ('0','(null)','null','',0):out[k+'Placeholder']=True
    for k in _NUM_FIELDS:
        if k in obj:
            value=obj[k]
            if isinstance(value,(int,float,bool)) or value is None:
                out[k]=value
            elif isinstance(value,str) and _diag_re.fullmatch(r'-?[0-9]{1,15}',value):
                out[k]=value
    for k in ('templateType','type'):
        v=obj.get(k)
        if isinstance(v,str) and _diag_re.fullmatch(r'[A-Za-z0-9_]{1,64}',v):
            out[k]=v
    if obj.get('refId') in ('mountain','boulder'):
        out['refId']=obj['refId']
    # Authored numeric story IDs are not account identifiers.
    for k in ('objectId','taskTypeId'):
        v=obj.get(k)
        if isinstance(v,(str,int)) and str(v).isdigit() and len(str(v))<=8:
            out[k]=int(v)
    if isinstance(obj.get('position'),dict):
        out['position']=_safe_fields(obj['position'])
    return out

def _reply_summary(obj):
    if not isinstance(obj,dict):return {'type':type(obj).__name__}
    out=_safe_fields(obj)
    for k in ('villager','workArea','task','userMaterialSource','userFarmPlot','userFishingBoat',
              'building','userBuilding','materialSource','farmPlot','fishingBoat'):
        if isinstance(obj.get(k),dict):out[k]=_safe_fields(obj[k])
    if isinstance(obj.get('user'),dict):
        out['user']=_safe_fields(obj['user'])
    if isinstance(obj.get('userArea'),dict):
        out['userArea']=_safe_fields(obj['userArea'])
    for k in ('userQuests','quests'):
        if isinstance(obj.get(k),list):
            out[k]=[_safe_fields(q) for q in obj[k][:120] if isinstance(q,dict)]
    inv=obj.get('inventory')
    if isinstance(inv,dict):
        out['travelMarkers']={k:inv.get(k,0) for k in ('231','232','1536')}
    elif isinstance(inv,list):
        out['travelMarkers']={str(e.get('materialTypeId')):e.get('amount') for e in inv if isinstance(e,dict) and str(e.get('materialTypeId')) in ('231','232','1536')}
        # Numeric game material IDs and quantities only, not player data/identity.
        out['inventoryPositiveIds']=[e.get('materialTypeId') for e in inv
            if isinstance(e,dict) and type(e.get('materialTypeId')) is int
            and isinstance(e.get('amount'),(int,float)) and e['amount']>0][:2500]
    for key in ('areaJson','world'):
        model=obj.get(key)
        if not isinstance(model,dict):continue
        entities=model.get('entities')
        if not isinstance(entities,list):continue
        counts={}
        rows=[]
        for e in entities:
            if not isinstance(e,dict):continue
            t=e.get('templateType','unknown')
            if not isinstance(t,str):t='unknown'
            a=e.get('position',{}).get('areaId') if isinstance(e.get('position'),dict) else None
            group=str(t)[:80]+':'+str(a)[:20]
            counts[group]=counts.get(group,0)+1
            if len(rows)<700 and (t in ('work_area','villager_type','material_source','story_object','progression_object','quest_item') or
                any(w in t.lower() for w in ('farm','fish','building','boat','hunting'))):
                rows.append(_safe_fields(e))
        out[key]={'entityCount':len(entities),'counts':counts,'rows':rows,
                  'truncated':len(rows)==700}
    return out


def _interesting(service):
    return isinstance(service,str) and bool(_diag_re.fullmatch(r'[A-Za-z0-9_]+/[A-Za-z0-9_]+',service)) and (
        service in (AREA,STARTUP,MATERIALS) or service.startswith(
        ('ClientTaskService/','ClientBuildingService/','ClientHuntingService/',
         'ClientFarmingService/','ClientFishingService/','ClientQuestService/',
         'ClientUserService/','ClientVillagerService/','ClientUserHashService/',
         'ClientSettingService/','ClientStartupService/')))

def observe_batch(request, execute):
    return execute(request)

def observe_world(state, area, phase, entities):
    return None
