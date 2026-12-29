"""Authored work-site coordinates; preserve native gathering position offsets.

Only confirmed resource sources are used. Wire repair does not edit history,
move residents, award materials, or create work objects in the wrong region.
"""
from copy import deepcopy
import math
from .indexes import entities_for_id


def finite(v):
    return type(v) in (int,float) and math.isfinite(v)


def _int_pair(raw):
    parts=[p.strip() for p in str(raw).split(',')]
    if len(parts)<2:
        raise ValueError('Expected two integer offsets')
    return int(parts[0]),int(parts[1])


def _quantize_tile(value):
    # Native works in tile units and quantizes to quarter tiles.
    return math.floor(4.0 * value + 0.0625) / 4.0


def _int_or_none(value):
    if value is None or value == '':
        return None
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def native_work_position(defs, source, task):
    """Reproduce native Script_2656_VillagerGetWorkPosition for a gathering source.

    The base is the source tile (pixels / 25). work_area.sourcePosition and
    collision_component.villagerPathingPosition / work_area.villagerPosition
    are centi-tile CSV offsets (divided by 100), the sum is quantized to
    quarter tiles, and the result is scaled back to pixels.
    """
    pos=source.get('position',{})
    if not all(finite(pos.get(k)) for k in ('x','y')):
        return None
    if source.get('templateType')!='material_source':
        return None
    try:
        if str(defs.item('material_source',source['templateId'])['task'])!=str(task['id']):
            return None
        work_area=defs.item('work_area',task['workAreaType'])
        component=int(work_area.get('collisionComponent') or 0)
        if component:
            offset_raw=defs.item('collision_component',component)['villagerPathingPosition']
        else:
            offset_raw=work_area.get('villagerPosition') or ''
        source_raw=work_area.get('sourcePosition') or ''
        if source_raw:
            dx,dy=_int_pair(source_raw)
        else:
            dx=dy=0
        if offset_raw:
            ox,oy=_int_pair(offset_raw)
        else:
            ox=oy=0
        base_x=pos['x']/25.0
        base_y=pos['y']/25.0
        tile_x=base_x+(dx+ox)/100.0
        tile_y=base_y+(dy+oy)/100.0
        task_type_id=_int_or_none(task.get('taskType'))
        work_area_type_id=_int_or_none(task.get('workAreaType'))
        if work_area_type_id==8:
            tile_y+=0.75
        if task_type_id==7 and work_area_type_id==1:
            tile_x-=0.25
        x=_quantize_tile(tile_x)*25.0
        y=_quantize_tile(tile_y)*25.0
    except (KeyError,ValueError,TypeError,StopIteration,IndexError):
        return None
    return {'x':x,'y':y,'rotation':pos.get('rotation',0)}


def gathering_anchor(defs, source, task):
    """The native StartTask work position: source tile plus authored offsets."""
    if source.get('templateType')!='material_source' or str(task.get('taskType'))!='3':
        return None
    return native_work_position(defs, source, task)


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
