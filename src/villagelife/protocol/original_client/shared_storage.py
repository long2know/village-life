"""One shared storage level per authored ordinary storage family.

Original material/building_type IDs verified in the local catalog. Other
containers (hidden, object, special) retain their existing rules. The visual
projection follows container_type.dummyDecorId, not invented decor IDs.
"""

# Pairs: (container template ID, material marker ID), in upgrade order.
FAMILIES = (
    ((3, '227'), (23, '237'), (24, '238'), (25, '239'), (26, '240'), (50, '1546')),
    ((0, '226'), (35, '249'), (36, '250'), (37, '251'), (38, '252')),
    ((39, '379'), (40, '380'), (41, '381'), (42, '382'), (43, '383')),
)
TEMPLATES = frozenset(template for family in FAMILIES for template, _ in family)
MATERIALS = frozenset(material for family in FAMILIES for _, material in family)


# SHARED_STORAGE_ALL_REGIONS_V3
REGIONS = (1, 2, 3)


def area(entity):
    return entity.get('position', {}).get('areaId')


def unlocked(state, region):
    return region in REGIONS and region <= int(state.get('user', {}).get('maxAreaId', 3))


def family_for(template):
    return next((family for family in FAMILIES if any(t == template for t, _ in family)), None)


def levels(state):
    """Only completed physical storage, in ANY unlocked region, is evidence."""
    entities = state.get('world', {}).get('entities', [])
    for family in FAMILIES:
        ranks = {template: rank for rank, (template, _) in enumerate(family)}
        yield family, max((ranks[e['templateId']] for e in entities
                           if e.get('templateType') == 'container_type'
                           and e.get('templateId') in ranks and unlocked(state, area(e))), default=-1)


def effective_template(state, entity):
    if entity.get('templateType') != 'container_type' or not unlocked(state, area(entity)):
        return entity.get('templateId')
    family = family_for(entity.get('templateId'))
    if family is None:return entity.get('templateId')
    rank = dict(levels(state))[family]
    return family[rank][0] if rank >= 0 else entity.get('templateId')


def reconcile(state, previous=None):
    """Persist completed tiers, never stock, IDs, positions or new buildings.

    Previous tiers protect against old, already-paid lower-tier jobs.
    Called inside the normal successful construction transaction.
    """
    previous = previous or {}
    targets = {t: family[max(rank, previous.get(family, -1))][0]
               for family, rank in levels(state) if max(rank, previous.get(family, -1)) >= 0
               for t, _ in family}
    for entity in state.get('world', {}).get('entities', []):
        if (entity.get('templateType') == 'container_type' and unlocked(state, area(entity))
                and entity.get('templateId') in targets):
            entity['templateId'] = targets[entity['templateId']]


def validate_start(state, source, upgrade_definition, definitions):
    from villagelife.persistence.history import active_work
    probe = {'family': '6' if upgrade_definition else '2', 'position': source['position'],
             'sourceId': source['id'], 'sourceSnapshot': source}
    if upgrade_definition:probe['upgradeDefinitionId'] = int(upgrade_definition['id'])
    family = storage_job_family(state, probe, definitions)
    if family is None:return
    for job in active_work(state):
        if job.get('status') in ('working', 'ready') and storage_job_family(state, job, definitions) == family:
            raise ValueError('Shared storage already has an upgrade in progress')
    foundation = upgrade_definition or definitions.item('building_task', source['templateId'])
    target = int(definitions.item('building_type', foundation['buildingType'])['entityID'])
    rank = next(i for i, (t, _) in enumerate(family) if t == target)
    current = dict(levels(state))[family]
    if rank > 0 and rank != current + 1:
        raise ValueError('Shared storage upgrade must follow its current global level')
    if rank == 0 and current > 0:
        raise ValueError('Shared storage is already built at a higher level')


def quantities(state):
    return {material: int(rank <= current)
            for family, current in levels(state)
            for rank, (_, material) in enumerate(family)}


# REGIONAL_STORAGE_REAL_CONTAINERS_V1
def project_containers(entities, state):
    """Existing regional containers mirror the highest completed regional tier.

    This is a response projection, not a second upgrade. Preserve IDs,
    positions and canonical state. The client loads the corresponding
    authored container template, including its appearance and capacity.
    """
    if not isinstance(state, dict) or not unlocked(state, state.get('areaId')):
        return
    region = state['areaId']
    target_by_template = {template: family[current][0]
                          for family, current in levels(state) if current >= 0
                          for template, _ in family}
    for entity in entities:
        if (entity.get('templateType') == 'container_type'
                and entity.get('position', {}).get('areaId') == region
                and entity.get('templateId') in target_by_template):
            entity['templateId'] = target_by_template[entity['templateId']]


def project_decor(entities, definitions, state):
    """Use original tier-specific dummy decorations if the catalog has them.

    Only authored storage dummies are touched. No actual extra
    containers are created, so capacity and stock cannot be multiplied.
    """
    if not isinstance(state, dict) or not unlocked(state, state.get('areaId')):
        return
    project_containers(entities, state)
    candidates = [e for e in entities if e.get('templateType') == 'decor_item'
                  and e.get('position', {}).get('areaId') == state['areaId']
                  and not e.get('localCreated')]
    if not candidates:
        return
    if not hasattr(definitions, 'rows'):
        return
    rows = {str(r['id']): r for r in definitions.rows('container_type')}
    valid = {str(r['id']) for r in definitions.rows('decor_item')}
    mappings = {}
    ambiguous = set()
    for family, current in levels(state):
        if current < 0:
            continue
        ids = {str(rows.get(str(t), {}).get('dummyDecorId', '')) for t, _ in family}
        ids &= valid
        ids -= {'', '-1', '0'}
        target = str(rows.get(str(family[current][0]), {}).get('dummyDecorId', ''))
        if target not in ids:
            continue
        for ident in ids:
            if ident in mappings and mappings[ident] != target:
                ambiguous.add(ident)
            mappings[ident] = target
    for e in candidates:
        ident = str(e.get('templateId'))
        if ident in mappings and ident not in ambiguous:
            e['templateId'] = int(mappings[ident])


def storage_job_family(state, job, definitions):
    """Recognize a real regional storage construction/upgrade, never a proxy."""
    if job.get('family') not in ('2', '6') or not unlocked(state, area(job)):
        return None
    # The target tier is decisive even if the original foundation was removed.
    source = next((e for e in state.get('world', {}).get('entities', [])
                   if e.get('id') == job.get('sourceId')), None) or job.get('sourceSnapshot', {})
    foundation_id = job.get('upgradeDefinitionId')
    if foundation_id is None and source.get('templateType') == 'building_task':
        foundation_id = source.get('templateId')
    if foundation_id is None:
        return None
    try:
        foundation = definitions.item('building_task', foundation_id)
        building = definitions.item('building_type', foundation['buildingType'])
        if building['entityRef'] != 'container_type':
            return None
        template = int(building['entityID'])
    except (KeyError, ValueError, TypeError, StopIteration):
        return None
    return next((family for family in FAMILIES if any(t == template for t, _ in family)), None)


def project_work(state, definitions, at, area_id):
    """V7.1: never attach another region's storage job to a local container.

    The native work model keys by job ID and binds userMaterialSourceId to
    a scene object. Reusing an ID with a different source can hide that
    object and leave stale bindings after travelling back. A shared storage
    upgrade is collected in its origin only; other regions keep their
    physical containers and completed tier until the canonical harvest.
    """
    return []

def upgrade_anchor(state, job, definitions):
    """Use the verified physical storage anchor, not stale client coordinates."""
    if job.get('family') != '6' or storage_job_family(state, job, definitions) is None:
        return None
    import math
    matches = [e for e in state.get('world', {}).get('entities', [])
               if e.get('id') == job.get('sourceId') and area(e) == area(job)
               and e.get('templateType') == 'container_type']
    if len(matches) != 1:
        return None
    pos = matches[0]['position']
    if not all(type(pos.get(k)) in (int,float) and math.isfinite(pos[k]) for k in ('x','y')):
        return None
    task = definitions.item('task', job['taskTypeId'])
    if definitions.item('work_area', task['workAreaType']).get('sourcePosition') != '0,0':
        return None
    return {'x':pos['x'], 'y':pos['y'], 'rotation':pos.get('rotation',0), 'areaId':area(job)}
