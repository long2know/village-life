"""Local Final Journey: archive on fresh world load, claim the authored inheritance once."""
from .native_ids import mappings, reserve_ids
from villagelife.persistence.history import active_work
from .habitats import OriginalHabitatRules
from .relationships import actors, touch

MIN_AGE = 85
REWARD_SETS = ('366', '368')
PREFIX = 1_100_000_000


def rewards(world):
    result = {}
    for key in REWARD_SETS:
        definition = world.defs.item('reward_set', key)
        if str(definition['primaryMaterialType']) != '481':
            raise ValueError('Unexpected Final Journey reward set')
        rows = [r for r in world.defs.rows('reward_set_item') if str(r['setId']) == key]
        if len(rows) != 1 or float(rows[0]['chance']) != 1:
            raise ValueError('Unexpected Final Journey reward item')
        r = rows[0]
        result[str(r['materialType'])] = int(r['quantity'])
    if result != {'8': 5, '323': 5}:
        raise ValueError('Final Journey rewards do not match this APK version')
    return result


def due(state, world, at):
    archived = state.get('retiredVillagers', {})
    blocked = set()
    for job in active_work(state):
        # Never abandon uncollected or unfinished work, even across areas.
        if job.get('status') not in {'harvested', 'cancelled', 'canceled'}:
            blocked.add(job.get('villagerId'))
    for ident, record in state.get('pregnancies', {}).items():
        if record.get('status') in {'pregnant', 'attempted', 'designed'}:
            blocked.update((ident, record.get('motherId'), record.get('fatherId')))
    for key in ('npcMarriageRequests', 'npcDateRequests'):
        for record in state.get(key, []):
            if record.get('status') in {'accepted', 'prepared', 'pending'}:
                blocked.update((record.get('localVillagerId'), record.get('candidateId'), record.get('movedVillagerId')))
    for person in actors(state):
        ident = person['id']
        if ident in archived or ident in blocked or str(person.get('pregnant', 'false')).lower() in {'true','1'}:
            continue
        if int(person.get('retireAt', 0) or 0) or int(person.get('retireEventID', 0) or 0):
            continue  # keep Farewell separate
        if not {'bornAt','startAge'} <= person.keys():
            continue
        try:
            kind = world.current_villager_type(person, at)
            if str(kind['id']) in {'14', '15'} and world.current_age(person, at) >= MIN_AGE:
                yield person
        except (KeyError, TypeError, ValueError, OverflowError):
            continue


def archive_due(state, world, owner, at):
    people = list(due(state, world, at))
    if not people:
        return []
    rewards(world)  # fail before changing the save if catalogue differs
    owner = str(owner)
    registry = reserve_ids(state, owner, [p['id'] for p in people])
    entities = state['world']['entities']
    archived = state.setdefault('retiredVillagers', {})
    result = []
    for person in people:
        ident = person['id']
        if ident in archived:
            continue
        # Keep the canonical identity, equipment, skills, and every family link.
        kind = world.current_villager_type(person, at)
        for shelter in entities:
            for bed in shelter.get('beds', []):
                if bed.get('villagerId') == ident:
                    OriginalHabitatRules.release_bed(person, shelter, bed)
        person['shelterBedId'] = ''
        state['wants'] = [w for w in state.get('wants', []) if w.get('VillagerStringID') != ident]
        person.update(templateId=int(kind['id']), wants=[], retiredAt=at,
                      finalJourneyAt=at, finalJourneyNoticeId=str(PREFIX+int(registry[ident])))
        archived[ident] = person
        entities.remove(person)
        result.append(ident)
    if result:
        touch(state, at)
    return result


def notifications(state, world, at):
    result = []
    for p in state.get('retiredVillagers', {}).values():
        if not p.get('finalJourneyNoticeId') or p.get('finalJourneyClaimedAt'):
            continue
        result.append({'id': p['finalJourneyNoticeId'], 'notificationTypeId': 6,
                       'createdAt': p['finalJourneyAt'], 'requestStatusTypeId': 1,
                       'isIncoming': 'false', 'data': {'recipient': {'villager': {
                           'id': p['id'], 'name': p['name'], 'equipment': p.get('equipment',''),
                           'villagerTypeId': int(p['templateId']), 'createdAt': p['bornAt'],
                           'startingAge': p['startAge']}}}})
    return result


def claim(state, world, data, at):
    requested = str(data.get('userNotificationId',''))
    for p in state.get('retiredVillagers', {}).values():
        if requested != p.get('finalJourneyNoticeId'):
            continue
        if not p.get('finalJourneyClaimedAt'):
            for material, qty in rewards(world).items():
                inventory = state['inventory']
                inventory[material] = inventory.get(material, 0) + qty
            p['finalJourneyClaimedAt'] = at
            touch(state, at)
        return True
    return False
