"""Restore physical regional stores from the original scenario's storage dummies.

Use the local catalog's dummyDecorId, not a guessed decor-to-store mapping.
Only materialize missing ordinary stores; never grant resources or upgrades.
"""
from copy import deepcopy
import logging
from . import shared_storage as ss
from villagelife.persistence.history import active_work

LOG = logging.getLogger(__name__)


def _region(e):
    return int(e.get('position', {}).get('areaId', 0))


def ensure_regional_stores(state, definitions, world_rules, region, at):
    if region not in (2, 3):
        return False
    entities = state['world']['entities']
    # Use authored storage decorations only; ignore hidden containers, shrines,
    # and player decorations. The same authored IDs occur in both later maps.
    catalog = {str(r['id']): r for r in definitions.rows('container_type')}
    authored = [e for e in world_rules.authored(region)
                if e.get('templateType') == 'decor_item' and _region(e) == region
                and (e['position'].get('x'), e['position'].get('y')) != (0, 0)]
    dummy_ids = {family: {str(catalog.get(str(t), {}).get('dummyDecorId', ''))
                          for t, _ in family} - {'', '0', '-1', 'None', 'undefined'}
                 for family in ss.FAMILIES}
    levels = dict(ss.levels(state))
    changed = False
    jobs = [job for job in active_work(state) if job.get('status') in ('working', 'ready')]
    for family in ss.FAMILIES:
        templates = {t for t, _ in family}
        if any(e.get('templateType') == 'container_type' and _region(e) == region
               and e.get('templateId') in templates for e in entities):
            continue
        # An already-paid local build must finish normally instead of creating a duplicate.
        if any(_region(j) == region and ss.storage_job_family(state, j, definitions) == family for j in jobs):
            continue
        # Do not place another store while the player has a local foundation.
        foundation_exists = False
        for e in entities:
            if e.get('templateType') != 'building_task' or _region(e) != region:
                continue
            try:
                task = definitions.item('building_task', e['templateId'])
                b = definitions.item('building_type', task['buildingType'])
                if b['entityRef'] == 'container_type' and int(b['entityID']) in templates:
                    foundation_exists = True
                    break
            except (KeyError, ValueError, TypeError, StopIteration):
                continue
        if foundation_exists:
            continue
        rank = levels[family]
        if rank < 0:  # no evidence of any completed store; do not grant one for free
            continue
        unique = dummy_ids[family] - set().union(*(ids for f, ids in dummy_ids.items() if f != family))
        candidates = [e for e in authored if str(e.get('templateId')) in unique]
        if len(candidates) != 1:
            LOG.warning('Shared storage seed: ambiguous/missing authored decor for area=%s base=%s', region, family[0][0])
            continue
        seed = candidates[0]
        saved = [e for e in entities if _region(e) == region and e.get('templateType') == 'decor_item'
                 and not e.get('localCreated') and (e.get('id') == seed['id'] or e.get('originalSeedId') == seed['id'])
                 and str(e.get('templateId')) in unique]
        if len(saved) > 1:
            LOG.warning('Shared storage seed: duplicate authored decor area=%s base=%s', region, family[0][0])
            continue
        if saved and any(j.get('sourceId') == saved[0]['id'] for j in jobs):
            continue
        ident = f'local-building-shared-storage-{region}-{family[0][0]}'
        if any(e.get('id') == ident for e in entities):
            LOG.warning('Shared storage seed: conflicting ID %s', ident)
            continue
        position = deepcopy((saved[0] if saved else seed)['position'])
        # Do not materialize into a player-placed structure if the original
        # dummy has been removed. Scenery and terrain are not considered buildings.
        if not saved and any(_region(e) == region and e.get('templateType') in
                             {'container_type','workshop','fire_type','farm_building','farming_plot','fun_building','shelter','building_task','decor_item'}
                             and (e.get('position',{}).get('x'),e.get('position',{}).get('y')) == (position['x'],position['y'])
                             for e in entities):
            LOG.warning('Shared storage seed: original slot occupied area=%s base=%s', region, family[0][0])
            continue
        obj = {'id': ident, 'templateType': 'container_type', 'templateId': family[rank][0],
               'position': position, 'positionId': ident+'-position',
               'serverPersisted': True, 'localCreated': True, 'sharedStorageSeed': True}
        if saved:
            entities.remove(saved[0])
        entities.append(obj)
        changed = True
    if changed:
        state['revision'] = int(state.get('revision',0)) + 1
    return changed
