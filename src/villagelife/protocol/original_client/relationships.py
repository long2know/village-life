"""Local NPC dating using the original catalogue and community inbox."""
from __future__ import annotations

import os as _v7_os
_V21_VERBOSE_RPC = _v7_os.environ.get("VL_VERBOSE_RPC") == "1"

import copy
import hashlib
import json

from .daily import satisfy_wants
from .native_ids import mappings
from .randomness import randbelow
from .world import OriginalWorldRules
from .indexes import find_entity
from .local_friends import friend_person, friend_world

SERVICES = {
    'ClientVillager/GetCommunityVillagers', 'ClientVillagerService/OptIntoCommunity',
    'ClientRequest/AcceptDatingRequest', 'ClientVillagerService/GetPartnerVillager',
    'ClientVillagerService/Breakup', 'ClientWant/GenerateRelationshipWants',
    'ClientWant/SatisfyRelationshipWant', 'ClientDeviceService/Push',
    'ClientVillager/CommunityDateReceived',
}
COMMUNITY_SERVICES = {'CharacterRequest/Create', 'CharacterRequest/GetReceived',
                      'CharacterRequest/Delete'}


def actors(state):
    return [p for p in state['world']['entities'] if p.get('templateType') == 'villager_type']


def actor(state, ident):
    person = find_entity(state, ident, 'villager_type')
    if person is not None:
        return person
    raise ValueError('Unknown villager in this village')


def partner(person, group):
    return next((r['villagerId'] for r in person.get('relations', []) if int(r['type']) == group), None)


def add_relation(person, other, group):
    link = {'villagerId': other['id'], 'type': group}
    relations = person.setdefault('relations', [])
    if link not in relations:
        relations.append(link)


# LOCAL_DATING_V3
# Derive exclusions from saved relations, not from a permanent sexuality flag.
def prune_relationship_wants(state, at):
    people = {p['id']: p for p in actors(state)}
    known = {**state.get('externalVillagers', {}), **people}
    blocked = {}
    for ident, person in people.items():
        spouse, date = partner(person, 2), partner(person, 4)
        if spouse is None and date is None:
            continue
        excluded = {'340'}
        if spouse is not None:
            excluded.add('342')
        other = known.get(spouse if spouse is not None else date)
        group = 2 if spouse is not None else 4
        if (other is not None and other['id'] != ident
                and partner(other, group) == ident
                and str(person.get('gender')) in {'0', '1'}
                and str(other.get('gender')) == str(person.get('gender'))):
            excluded.add('343')
        blocked[ident] = excluded
    def stale(want, ident=None):
        return (isinstance(want, dict)
                and str(want.get('MaterialID')) in blocked.get(want.get('VillagerStringID', ident), ()))
    changed = False
    if isinstance(state.get('wants'), list):
        before = state['wants']
        kept = [w for w in before if not stale(w)]
        if kept != before:
            state['wants'] = kept
            changed = True
    for ident, person in people.items():
        before = person.get('wants')
        if isinstance(before, list):
            kept = [w for w in before if not stale(w, ident)]
            if kept != before:
                person['wants'] = kept
                changed = True
    if changed:
        touch(state, at)
    return changed


def free_places(state, world, excluding=None):
    population = sum(world.defs.item('villager_type', p['templateId']).get('name') != 'Dog Villager'
                     for p in actors(state))
    reserved = sum(len(p.get('children', [])) or 1 for ident, p in state.get('pregnancies', {}).items()
                   if ident != excluding and p.get('status') == 'pregnant')
    return int(state['user']['populationCap']) - population - reserved


def touch(state, at):
    state['revision'] = int(state.get('revision', 0)) + 1
    state['updatedAt'] = at


def chance(local, target):
    difference = int(target.get('rarity', 0)) - int(local.get('rarity', 0))
    return 100 if difference < 0 else {0: 50, 1: 25}.get(difference, 0)


def candidate(person):
    owner = person['ownerUserId']
    user = {'id': owner, 'name': 'Local NPC Village', 'firstname': 'Local NPC',
            'identifier': {'pId': owner, 'fbId': '0'}, 'IsTablet': 'true', 'Locale': 'en'}
    if person.get('ownerKind') == 'local':
        user.update(name='Your Village', firstname='Your Village')
    elif person.get('ownerKind') == 'friend':
        user.update(name=person['ownerName'], firstname=person['ownerName'])
    villager = {k: copy.deepcopy(person[k]) for k in
                ('id', 'name', 'equipment', 'startAge', 'bornAt', 'gender', 'skills')}
    villager.update(villagerTypeId=person['templateId'], Rarity=person['rarity'],
                    rarity=person['rarity'], pregnant=0)
    # The native community-date list resolves the portrait from the authored
    # genetics/equipment pair; send it even though the parser reads the other
    # fields. Missing genetics makes the client fall back to a default sprite.
    genetics = person.get('genetics')
    if genetics is not None:
        villager['genetics'] = copy.deepcopy(genetics)
    return {'user': user, 'villager': villager, 'skills': copy.deepcopy(person['skills'])}


class OriginalDatingRules:
    def __init__(self, world: OriginalWorldRules, wants):
        self.world = world
        self.wants = wants

    def setting(self, key):
        # The authored global table is authoritative (communityDatesAvailable=4),
        # not a hard-coded list size; sending more rows than authored forces
        # the native client's scroll path and sprite rebind thrash.
        return int(self.world.global_value(key))

    def dateable(self, person, at):
        kind = self.world.current_villager_type(person, at)
        return (kind.get('isDateable') == '1' and partner(person, 2) is None
                and partner(person, 4) is None)

    @staticmethod
    def npc(state, ident):
        for person in state.get('npcDatingPool', []):
            if person['id'] == ident and person.get('ownerKind') == 'npc':
                return person
        raise PermissionError('Unknown private NPC candidate')

    def active(self, request, at):
        return request['status'] == 'pending' and at - request['createdAt'] < self.setting('communityDatesExpiry')

    def available(self, person, at):
        return self.dateable(person, at) and (person.get('ownerKind') == 'friend'
            or at - person['createdAt'] < self.setting('communityDatesExpiry'))


    # LOCAL_DATING_V2

    @staticmethod
    def is_local(person):
        return person.get('templateType') == 'villager_type' and person.get('ownerKind') != 'friend'

    @staticmethod
    def local_identity(person):
        digest = hashlib.sha256(
            ('local-dating:' + str(person['id'])).encode()
        ).hexdigest()
        owner = str(600000000000000 + int(digest[:10], 16))
        suffix = str(int(digest[10:16], 16) or 1)
        return owner, f'Villager_{owner}_{suffix}'

    def local_target(self, state, ident):
        for person in actors(state):
            if ident in (person['id'], self.local_identity(person)[1]):
                return person
        return None

    def target(self, state, ident):
        person = self.local_target(state, ident)
        if person is not None:
            return person
        return friend_person(state, ident) or self.npc(state, ident)

    def local_view(self, person, at, owner, alias=True):
        result = copy.deepcopy(person)
        result['ownerKind'] = 'local'
        result['templateId'] = int(
            self.world.current_villager_type(person, at)['id']
        )
        result.setdefault('skills', [])
        result.setdefault('rarity', 0)
        if alias:
            result['ownerUserId'], result['id'] = self.local_identity(person)
        else:
            result['ownerUserId'] = str(owner)
        return result

    @staticmethod
    def has_love(state, person):
        return any(
            w.get('VillagerStringID') == person['id']
            and str(w.get('MaterialID')) == '340'
            for w in state.get('wants', [])
        )

    @staticmethod
    def related(state, first, second):
        a, b = first['id'], second['id']
        if a == b:
            return True

        people = list(actors(state))
        people += list(state.get('retiredVillagers', {}).values())
        people += list(state.get('externalVillagers', {}).values())

        parents = {}

        for person in people:
            ident = person['id']

            for rel in person.get('relations', []):
                other = rel['villagerId']
                kind = int(rel['type'])

                if kind == 0:
                    parents.setdefault(ident, set()).add(other)
                elif kind == 1:
                    parents.setdefault(other, set()).add(ident)
                elif kind == 3 and {ident, other} == {a, b}:
                    return True

        def ancestors(ident):
            seen = set()
            pending = list(parents.get(ident, ()))

            while pending:
                current = pending.pop()
                if current in seen:
                    continue
                seen.add(current)
                pending.extend(parents.get(current, ()))

            return seen

        aa, bb = ancestors(a), ancestors(b)
        return a in bb or b in aa or bool(aa & bb)

    def local_pair_ok(self, state, first, second, at, single=True):
        if first['id'] == second['id']:
            return False

        if any(str(p.get('gender')) not in {'0', '1'} for p in (first, second)):
            return False

        if self.related(state, first, second):
            return False

        for person in (first, second):
            if self.world.current_age(person, at) < max(
                18, self.setting('minAgeForDating')
            ):
                return False

            if self.world._area(person) != state['areaId']:
                return False

            if self.world.current_villager_type(
                person, at
            ).get('name') == 'Dog Villager':
                return False

            if str(person.get('pregnant', 'false')).lower() in {'true', '1'}:
                return False

            if state.get('pregnancies', {}).get(
                person['id'], {}
            ).get('status') == 'pregnant':
                return False

            if single and not self.dateable(person, at):
                return False

        return True

    def npc_skills(self, state, rng):
        draw = randbelow(rng, 100)
        rarity = 2 if draw < 2 else 1 if draw < 14 else 0
        available = [int(r['id']) for r in self.world.defs.rows('villager_skill')
                     if r['id'] != '0' and int(r.get('area', 0)) <= int(state.get('areaId', 1))]
        if not available or (rarity == 0 and randbelow(rng, 100) >= 15):
            return rarity, []
        result = []
        for _ in range(min(len(available), rarity + 1)):
            skill = available.pop(randbelow(rng, len(available)))
            result.extend({'skilltypeId': skill, 'skillOriginType': 0} for _ in range(rarity + 1))
        return rarity, result

    def catalogue(self, state, data, at, owner, rng):
        # LOCAL_DATING_V3_1
        requester = None
        if 'Actor' in data:
            _, inward = mappings(state, owner)
            wire = data['Actor']
            if not isinstance(wire, str) or not wire:
                raise ValueError('Valid dating requester ID required')
            requester = actor(state, inward.get(wire, wire))
            if (not self.dateable(requester, at)
                    or self.world._area(requester) != state['areaId']):
                raise ValueError('Dating requester is not eligible')
            gender = 1 - int(requester['gender'])
        else:
            gender = str(data.get('Gender'))
            if gender not in {'0', '1'}:
                raise ValueError('Original Gender 0 or 1 required')
            gender = int(gender)
        old_pool = state.get('npcDatingPool', [])
        pending = {r['candidateId'] for r in state.get('npcDateRequests', []) if self.active(r, at)}
        pool = [p for p in old_pool if p['relations'] or p['id'] in pending or self.available(p, at)]
        count = self.setting('communityDatesAvailable')
        serial = int(state.get('nextNpcSerial', 1))
        # Keep a pool of original unique adult appearances, separately by sex.
        # Existing IDs stay valid, including pending invitations and partners.
        for candidate_gender in (gender, 1 - gender):
            seeds = [r for r in self.world.defs.rows('villager_starting_variation')
                     if r.get('SpecialType', '0') == '0' and int(r['Gender']) == candidate_gender
                     and 18 <= int(r['startAge']) <= 39 and r.get('isPregnant', '0') == '0']
            used = {str(p.get('seedId')) for p in pool
                    if int(p['gender']) == candidate_gender and self.available(p, at)}
            remaining = [seed for seed in seeds if str(seed['id']) not in used]
            # One available candidate per original template. No random skin mixing
            # (the original client expects a compatible genetics/equipment pair).
            for _ in range(len(remaining)):
                seed = remaining.pop(randbelow(rng, len(remaining)))
                digest = hashlib.sha256(f'{owner}:npc:{serial}'.encode()).hexdigest()
                npc_owner = str(800000000000000 + int(digest[:12], 16))
                rarity, skills = self.npc_skills(state, rng)
                pool.append({'id': f'Villager_{npc_owner}_{serial}', 'ownerUserId': npc_owner,
                             'ownerKind': 'npc', 'seedId': seed['id'], 'name': seed['name'],
                             'equipment': seed['equipment'], 'genetics': seed['genetics'],
                             'templateId': int(seed['villagerType']), 'startAge': int(seed['startAge']),
                             'bornAt': at, 'gender': candidate_gender, 'rarity': rarity, 'skills': skills,
                             'relations': [], 'pregnant': 'false', 'createdAt': at})
                serial += 1
        if pool != old_pool:
            state['npcDatingPool'] = pool
            state['nextNpcSerial'] = serial
            touch(state, at)
        people = [
            p for p in actors(state)
            if self.has_love(state, p) and self.dateable(p, at)
        ]

        # Only infer the initiating resident when unambiguous. The native
        # request has no villager ID; actual requests always validate the pair.
        # Exact requester with the updated APK. Legacy client: do not show
        # local candidates if its gender-only request is ambiguous.
        possible = [p for p in actors(state)
                    if self.dateable(p, at)
                    and int(p['gender']) == 1 - gender
                    and self.world._area(p) == state['areaId']]
        initiating = requester if requester is not None else (possible[0] if len(possible) == 1 else None)
        if initiating is not None:
            eligible_requesters = [initiating]
        elif getattr(self, 'local_mobile_catalogue', False):
            eligible_requesters = [p for p in possible if self.has_love(state, p)]
        else:
            eligible_requesters = []
        local_people = [self.local_view(p, at, owner) for p in people
                        if any(self.local_pair_ok(state, q, p, at) for q in eligible_requesters)]
        # For a gender-only request, favor candidates of the requested sex,
        # while retaining the existing same-sex option and actual pair checks.
        if getattr(self, 'local_mobile_catalogue', False) and initiating is None:
            local_people.sort(key=lambda p: int(p['gender']) != gender)
        if initiating is not None:
            if _V21_VERBOSE_RPC:
                print('[Local Dating V3.1] Requester:', initiating['name'],
                      '| eligible local candidates:', len(local_people), flush=True)
        else:
            if _V21_VERBOSE_RPC:
                print('[Local Dating V3.8] Legacy catalogue local candidates:', len(local_people), flush=True)
        # Rotate the visible list deterministically every 15 minutes. A retry in
        # the same interval sees the same choices, and off-screen IDs stay valid.
        requester_key = initiating['id'] if initiating is not None else f'gender:{gender}'
        bucket = at // 900
        def rotation_key(person):
            return hashlib.sha256(f'{owner}:{requester_key}:{bucket}:{person["id"]}'.encode()).digest()
        sent = {r['candidateId'] for r in state.get('npcDateRequests', [])
                if self.active(r, at) or (r.get('readyAt', 0) > at)}
        npc_people = sorted((p for p in pool if self.available(p, at) and p['id'] not in sent),
                            key=rotation_key)
        # Old saves may have duplicate seeds; never show two identical NPC
        # appearances within a catalogue.
        distinct = {}
        for person in npc_people:
            key = (int(person['gender']), json.dumps(person.get('equipment'), sort_keys=True), json.dumps(person.get('genetics'), sort_keys=True))
            distinct.setdefault(key, person)
        npc_people = list(distinct.values())
        def mixed(items):
            first = [p for p in items if int(p['gender']) == gender]
            second = [p for p in items if int(p['gender']) == 1 - gender]
            out = []
            while first or second:
                if first: out.append(first.pop(0))
                if second: out.append(second.pop(0))
            return out
        # Keep eligible residents visible, but reserve at least eight of the
        # ten slots for NPCs whenever enough are available.
        local_people, npc_people = mixed(local_people), mixed(npc_people)
        selected = local_people[:2] + npc_people[:count - min(2, len(local_people))]
        seen = {p['id'] for p in selected}
        for p in local_people + npc_people:
            if len(selected) >= count:
                break
            if p['id'] not in seen:
                selected.append(p)
                seen.add(p['id'])
        if count >= 2 and len({int(p['gender']) for p in selected}) == 1:
            missing_gender = 1 - int(selected[0]['gender'])
            alternative = next((p for p in local_people + npc_people if int(p['gender']) == missing_gender), None)
            if alternative is not None:
                selected[-1] = alternative
        selected = mixed(selected)
        if _V21_VERBOSE_RPC:
            print('[Local Dating V3] Candidates:', len(selected), 'gender 0:',
                  sum(int(p['gender']) == 0 for p in selected), 'gender 1:',
                  sum(int(p['gender']) == 1 for p in selected), flush=True)

        return {'result': [
            {'IsTablet': 'true', 'Locale': 'en',
             'data': json.dumps(candidate(p), separators=(',', ':'))}
            for p in selected[:count]
        ]}

    def create(self, state, data, at, owner, rng):
        owners, ids = data.get('ForUserIds'), data.get('CharacterIds')
        if (not isinstance(owners, list) or not isinstance(ids, list)
                or len(owners) != len(ids) or not 1 <= len(ids) <= 25):
            raise ValueError('Matching original recipient lists required')
        _, inward = mappings(state, owner)
        wire = str(data.get('FriendCharacterId'))
        local = actor(state, inward.get(wire, wire))
        if not local.get('communityOptIn') or not self.dateable(local, at):
            raise ValueError('An opted-in single adult is required')
        targets = [
            self.target(state, f'Villager_{user_id}_{suffix}')
            for user_id, suffix in zip(owners, ids)
        ]

        eligible_targets = []
        for target in targets:
            if target.get('ownerKind') == 'friend':
                friend_world(state,target['ownerUserId'])
            if self.is_local(target):
                if not (self.has_love(state, local) and self.has_love(state, target)
                        and self.local_pair_ok(state, local, target, at)):
                    # Gender-only catalogue may include self or a relative.
                    # Ignore invalid selections, but never create such a date.
                    if _V21_VERBOSE_RPC:
                        print('[Local Dating V3] Skipped ineligible local candidate:', target['id'], flush=True)
                    continue
            elif not self.available(target, at):
                raise ValueError('Candidate is not eligible for this date')
            if any(str(p.get('gender')) not in {'0', '1'} for p in (local, target)):
                raise ValueError('Invalid villager gender')
            if str(local['gender']) == str(target['gender']) and any(
                self.world.current_age(p, at) < max(18, self.setting('minAgeForDating'))
                for p in (local, target)
            ):
                raise ValueError('Both villagers must be adults')
            eligible_targets.append(target)
        targets = eligible_targets
        if not targets:
            raise ValueError('No eligible dating candidate selected')
        records = state.setdefault('npcDateRequests', [])
        recent = {r['candidateId'] for r in records if r['localVillagerId'] == local['id']
                  and (self.active(r, at) or at < r['readyAt'])}
        for target in targets:
            if target['id'] in recent:
                continue
            recent.add(target['id'])
            ident = int(state.get('nextNpcDateRequestId', 1000000))
            state['nextNpcDateRequestId'] = ident + 1
            local_pair = self.is_local(target)

            if local_pair and any(
                self.active(other, at)
                and {other['localVillagerId'], other['candidateId']}
                    == {local['id'], target['id']}
                for other in records
            ):
                continue

            replied = local_pair or randbelow(rng, 100) < chance(local, target)
            records.append({'id': str(ident), 'localVillagerId': local['id'],
                            'candidateId': target['id'], 'status': 'pending' if replied else 'declined',
                            'createdAt': at,
                            'readyAt': at + self.setting('date_return_time_seconds'),
                            **({'localPair': True} if local_pair else {})})

            if local_pair:
                if _V21_VERBOSE_RPC:
                    print('[Local Dating] Requested:', local['name'],
                          '+', target['name'], flush=True)
            touch(state, at)
        return {}


    # V21: Friend villagers may initiate dates when a local adult wants love.
    # This uses the existing CharacterRequest inbox and the same accept/marriage
    # path as player-initiated Friends dates. No forced relationship changes.
    def plan_friend_invites(self, state, at, owner):
        from .local_friends import friend_candidates
        if not state.get('offlineFriendsV13', {}).get('members'):
            return []
        records = state.get('npcDateRequests', [])
        active = [r for r in records if self.active(r, at)]
        incoming_limit = 5 - sum(bool(r.get('friendInitiated')) for r in active)
        if incoming_limit <= 0:
            return []
        busy = {r['localVillagerId'] for r in active}
        reserved = {r['candidateId'] for r in active}
        # A declined or expired invitation must not be recreated at every poll.
        cooldown = 6 * 3600
        recent = {r['localVillagerId'] for r in records
                  if r.get('friendInitiated') and at-int(r.get('createdAt', 0)) < cooldown}
        targets = [p for p in friend_candidates(state, owner, at, self.world)
                   if p['id'] not in reserved and self.dateable(p, at)]
        if not targets:
            return []
        locals_ = [p for p in actors(state)
                   if p['id'] not in busy and p['id'] not in recent
                   and self.has_love(state, p) and self.dateable(p, at)
                   and 18 <= self.world.current_age(p, at)
                   and str(p.get('gender')) in ('0','1')]
        def rank(person, salt):
            return hashlib.sha256(f"{owner}:{at//900}:{salt}:{person['id']}".encode()).digest()
        locals_.sort(key=lambda p:rank(p,'local'))
        targets.sort(key=lambda p:rank(p,'friend'))
        return [(p['id'],q['id']) for p,q in zip(locals_[:min(2,incoming_limit)],targets)]

    def queue_friend_invites(self, state, at, owner):
        plan = self.plan_friend_invites(state, at, owner)
        if not plan:
            return False
        records = state.setdefault('npcDateRequests', [])
        for local_id, target_id in plan:
            ident = int(state.get('nextNpcDateRequestId', 1000000))
            state['nextNpcDateRequestId'] = ident+1
            # One to three minutes; existing inbox requests expose only ready dates.
            delay = 60 + int(hashlib.sha256(f'{owner}:{local_id}:{target_id}:{at}'.encode()).hexdigest()[:8],16)%121
            records.append({'id':str(ident),'localVillagerId':local_id,'candidateId':target_id,
                'status':'pending','createdAt':at,'readyAt':at+delay,'friendInitiated':True})
        touch(state,at)
        return True

    def inbox(self, state, at, owner):
        outward, _ = mappings(state, owner)
        results = []
        for record in state.get('npcDateRequests', []):
            if not self.active(record, at) or at < record['readyAt']:
                continue
            try:
                local = actor(state, record['localVillagerId'])
                target = self.target(state, record['candidateId'])
            except (ValueError, PermissionError):
                continue

            if not self.dateable(local, at) or not self.dateable(target, at):
                continue

            if record.get('localPair'):
                if not self.local_pair_ok(state, local, target, at):
                    continue
                target = self.local_view(target, at, owner)

            appearance = {
                **candidate(target)['villager'],
                'stars': int(target.get('rarity', 0)) + 1,
                'SenderUserName': (
                    'Your Village' if record.get('localPair')
                    else target.get('ownerName','Local NPC Village')
                )
            }
            results.append({'ID': record['id'], 'ByUserID': target['ownerUserId'],
                            'ForUserID': str(owner), 'CharacterID': outward[local['id']].rsplit('_', 1)[1],
                            'FriendCharacterID': target['id'].rsplit('_', 1)[1],
                            'FriendCharacterAppearance': json.dumps(appearance, separators=(',', ':')),
                            'createdAt': record['readyAt']})
        return {'CharacterRequests': results}

    @staticmethod
    def request(state, ident):
        for record in state.get('npcDateRequests', []):
            if record['id'] == str(ident):
                return record
        raise PermissionError('Unknown date request in this village')

    def accept(self, state, data, at):
        record = self.request(state, data.get('RequestID'))
        if record['status'] in {'accepted', 'married'}:
            return {}
        if not self.active(record, at) or at < record['readyAt']:
            raise ValueError('Date request is not available')
        local = actor(state, record['localVillagerId'])
        target = self.target(state, record['candidateId'])

        if record.get('localPair') and not self.local_pair_ok(
            state, local, target, at
        ):
            raise ValueError('Local pair is no longer eligible')

        if not self.dateable(local, at) or not self.dateable(target, at):
            raise ValueError('Both villagers must still be eligible')
        if str(local['gender']) == str(target['gender']) and any(
            self.world.current_age(p, at) < max(18, self.setting('minAgeForDating'))
            for p in (local, target)
        ):
            raise ValueError('Both villagers must be adults')
        add_relation(local, target, 4)
        add_relation(target, local, 4)
        if not record.get('localPair'):
            state.setdefault('externalVillagers', {})[target['id']] = copy.deepcopy(target)
        else:
            if _V21_VERBOSE_RPC:
                print('[Local Dating] Accepted:', local['name'],
                      '+', target['name'], flush=True)
        record.update(status='accepted', acceptedAt=at)
        for other in state['npcDateRequests']:
            if other['status'] == 'pending' and (
                {other['localVillagerId'], other['candidateId']}
                & {local['id'], target['id']}
            ):
                other['status'] = 'superseded'
        ids = {local['id'], target['id']} if record.get('localPair') else {local['id']}
        satisfy_wants(state, ids, 5, at)
        prune_relationship_wants(state, at)
        touch(state, at)
        return {}

    def remove(self, state, data, at):
        ids = data.get('CharacterRequestIds')
        if not isinstance(ids, list) or not 1 <= len(ids) <= 100:
            raise ValueError('CharacterRequestIds list required')
        for record in [self.request(state, ident) for ident in ids]:
            if record['status'] == 'pending':
                record['status'] = 'rejected'
                touch(state, at)
        return {}

    def breakup(self, state, data, at):
        local = actor(state, data.get('villagerId'))
        target = self.target(state, data.get('partnerVillagerId'))
        if partner(local, 4) != target['id'] or partner(target, 4) != local['id']:
            raise ValueError('A reciprocal date is required')
        for person in (local, target):
            person['relations'] = [r for r in person['relations'] if int(r['type']) != 4]
        state.get('externalVillagers', {}).pop(target['id'], None)
        for record in state.get('npcDateRequests', []):
            if (
                {record['localVillagerId'], record['candidateId']}
                == {local['id'], target['id']}
                and record['status'] == 'accepted'
            ):
                record.update(status='broken_up', brokenUpAt=at)
        for record in state.get('npcMarriageRequests', []):
            if (
                {record['localVillagerId'], record['candidateId']}
                == {local['id'], target['id']}
                and record['status'] in {'accepted', 'prepared'}
            ):
                record.update(status='cancelled', hidden=True)
        ids = {local['id'], target['id']} if self.is_local(target) else {local['id']}
        satisfy_wants(state, ids, 5, at)
        touch(state, at)
        return {}

    def generate(self, state, at, marriage):
        prune_relationship_wants(state, at)
        wishes = state.setdefault('wants', [])
        active = {w['VillagerStringID']: w for w in wishes if str(w.get('MaterialID')) in {'340', '342'}}
        pending = {r['localVillagerId'] for r in state.get('npcDateRequests', []) if self.active(r, at)}
        interval = int(self.world.global_values.get('WantIntervalRelationship', 28800))
        changed = False
        for person in actors(state):
            ident = person['id']
            if self.world._area(person) != state['areaId']:
                continue
            material = None
            if self.dateable(person, at) and ident not in pending:
                material = 340
            elif marriage.wish_available(state, person, at):
                material = 342
            previous = active.get(ident)
            if previous is not None:
                if str(previous['MaterialID']) == str(material):
                    continue
                wishes.remove(previous)
                changed = True
            if any(w.get('VillagerStringID') == ident and w.get('wantableCategoryType') == 5
                   for w in wishes):
                continue
            # V23: a ready Friends marriage has already passed the authored
            # marriage delay. Do not starve it behind unrelated daily needs.
            ready_friend_wedding = (material == 342 and
                                    friend_person(state, partner(person, 4)) is not None)
            if material is None or (not ready_friend_wedding and
                    at - state.get('needSatisfiedAt', {}).get(f'{ident}:5', -interval) < interval):
                continue
            # Keep the six-wish cap. For an eligible Friends wedding, make
            # room by replacing ONE optional fun/interactive or surplus food
            # wish. Never remove the sole food, water, shelter, fire or story
            # want. Existing relationships and wedding capacity rules remain.
            if not self.wants.has_want_slot(state, ident):
                if not ready_friend_wedding:
                    continue
                own = [w for w in wishes if w.get('VillagerStringID') == ident]
                optional = [w for w in own if str(w.get('wantableCategoryType')) in {'3', '8'}]
                foods = [w for w in own if str(w.get('wantableCategoryType')) == '2']
                if not optional and len(foods) > 1:
                    optional = foods
                if not optional or len(own) > self.wants.MAX_WANTS_PER_PERSON:
                    continue
                victim = min(optional, key=lambda w: (int(w.get('updatedAt', 0)),
                                                       int(w.get('WantId', 0))))
                wishes.remove(victim)
                # Remove the corresponding cached per-villager wish if present.
                if isinstance(person.get('wants'), list):
                    person['wants'] = [w for w in person['wants']
                        if not isinstance(w, dict) or str(w.get('WantId')) != str(victim['WantId'])]
            self.wants._append(state, person, 5, material, at)
            changed = True
        if changed:
            touch(state, at)
        return {'result': copy.deepcopy(wishes)}

    def operate(self, state, service, data, at, owner, rng, marriage):
        method = service.rsplit('/', 1)[1]
        if method == 'GetCommunityVillagers':
            return self.catalogue(state, data, at, owner, rng)
        if method == 'AcceptDatingRequest':
            return self.accept(state, data, at)
        if method == 'Breakup':
            return self.breakup(state, data, at)
        if method == 'GenerateRelationshipWants':
            return self.generate(state, at, marriage)
        if method == 'SatisfyRelationshipWant':
            person = actor(state, data.get('VillagerStringID'))
            removed = satisfy_wants(state, {person['id']}, 5, at)
            if removed:
                touch(state, at)
            return {'result': {'SatisfiedWantModels': removed}}
        if method in {'Push', 'CommunityDateReceived'}:
            field = 'UserIDs' if method == 'Push' else 'VillagerIDs'
            ids = data.get(field)
            allowed = {p['ownerUserId'] if method == 'Push' else p['id'].rsplit('_', 1)[1]
                       for p in state.get('npcDatingPool', [])}
            for record in state.get('offlineFriendsV13',{}).get('worlds',{}).values():
                for p in record['people']:
                    allowed.update({p['ownerUserId']} if method=='Push' else {p['id'],p['id'].rsplit('_',1)[1]})
            outward, _ = mappings(state, owner)

            for local_person in actors(state):
                alias_owner, alias_id = self.local_identity(local_person)

                if method == 'Push':
                    allowed.update({alias_owner, str(owner)})
                else:
                    allowed.update({alias_id, alias_id.rsplit('_', 1)[1]})
                    native = outward.get(local_person['id'])
                    if native:
                        allowed.update({
                            native, native.rsplit('_', 1)[1],
                            local_person['id']
                        })

            if not isinstance(ids, list) or not ids or any(str(i) not in allowed for i in ids):
                raise NotImplementedError('External player notifications are unavailable')
            return {}
        person = actor(state, data.get('villagerId'))
        if method == 'GetPartnerVillager':
            target = self.target(state, partner(person, 4))

            if self.is_local(target):
                target = self.local_view(target, at, owner, alias=False)

            return candidate(target)
        if not self.dateable(person, at):
            raise ValueError('Villager is not eligible to date')
        if not person.get('communityOptIn'):
            person['communityOptIn'] = True
            touch(state, at)
        return {}


