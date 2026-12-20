"""Authored work-site coordinates; preserve native gathering position offsets.

Only confirmed resource sources are used. Wire repair does not edit history,
move residents, award materials, or create work objects in the wrong region.
"""
from copy import deepcopy
import math
from .indexes import entities_for_id


def finite(v):
    return type(v) in (int,float) and math.isfinite(v)


def gathering_anchor(defs, source, task):
    """The native StartTask adds work_area.sourcePosition to the source tile."""
    pos=source.get('position',{})
    if not all(finite(pos.get(k)) for k in ('x','y')):
        return None
    if source.get('templateType')!='material_source' or str(task.get('taskType'))!='3':
        return None
    try:
        if str(defs.item('material_source',source['templateId'])['task'])!=str(task['id']):
            return None
        raw=defs.item('work_area',task['workAreaType']).get('sourcePosition','')
        if raw=='':
            dx=dy=0
        else:
            parts=str(raw).split(',')
            if len(parts)<2:return None
            dx,dy=map(int,parts[:2])
    except (KeyError,ValueError,TypeError,StopIteration,IndexError):
        return None
    return {'x':pos['x']+dx,'y':pos['y']+dy,'rotation':pos.get('rotation',0)}


def projected_gather_position(state, defs, job, task):
    """Repair the visual anchor of active old jobs, without changing the save."""
    position=deepcopy(job['position'])
    if str(job.get('family',task.get('taskType')))!='3':return position
    region=position.get('areaId')
    if region not in (1,2,3):return position
    sources=entities_for_id(state,job.get('sourceId'),'material_source')
    if len(sources)!=1 or sources[0].get('position',{}).get('areaId')!=region:return position
    anchor=gathering_anchor(defs,sources[0],task)
    if anchor is None:return position
    # Native float-to-integer conversions introduce a 1-unit rounding difference.
    if (not all(finite(position.get(k)) for k in ('x','y')) or
            math.hypot(position['x']-anchor['x'],position['y']-anchor['y'])>2):
        position.update(x=anchor['x'],y=anchor['y'])
    return position
