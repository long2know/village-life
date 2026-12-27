"""Local authored population Farewell events (independent of Final Journey)."""
from __future__ import annotations
import copy
import json
import uuid
from .habitats import OriginalHabitatRules
from .native_ids import reserve_ids
from .relationships import actors, partner, touch
from .retirement import active_retirements, QUEST_TYPE
from .randomness import new_state
from .economy import OriginalEconomyRules
from villagelife.persistence.history import active_work

SERVICE = 'ClientWant/GenerateRetirementWants'


def blocked_ids(state, world, at):
    blocked = {j.get('villagerId') for j in active_work(state)
               if j.get('status') not in {'harvested', 'cancelled', 'canceled'}}
    for key, p in state.get('pregnancies', {}).items():
        if p.get('status') in {'pregnant', 'attempted', 'designed'}:
            blocked.update((key, p.get('motherId'), p.get('fatherId')))
    for key in ('npcMarriageRequests', 'npcDateRequests'):
        records = state.get(key, [])
        for p in records.values() if isinstance(records, dict) else records:
            if p.get('status') in {'pending', 'accepted', 'prepared'}:
                blocked.update(p.get(k) for k in ('localVillagerId','candidateId','movedVillagerId','senderVillagerId','recipientVillagerId'))
    for person in actors(state):
        if world.current_age(person, at) < 18:
            blocked.update(r.get('villagerId') for r in person.get('relations', []) if str(r.get('type')) == '0')
        if str(person.get('pregnant', 'false')).lower() in {'true','1'}:
            blocked.add(person['id'])
    return blocked


def expire(state, at):
    expired = set()
    for p in actors(state):
        if int(p.get('retireEventID',0) or 0) and int(p.get('retireAt',0) or 0) <= at:
            p.update(retireAt=0, retireEventID=0)
            expired.add(p['id'])
    if expired:
        state['quests'] = [q for q in state.get('quests',[]) if not (q.get('questTypeId') == QUEST_TYPE and q.get('villagerId') in expired)]
        state['wants'] = [w for w in state.get('wants',[]) if not (w.get('wantableCategoryType') == 9 and w.get('VillagerStringID') in expired)]
        state['farewellLastAt'] = at
        touch(state, at)


def schedule(state, world, at):
    expire(state, at)
    people = actors(state)
    if any(int(p.get('retireEventID',0) or 0) for p in people):
        return []
    cap = int(state.get('user',{}).get('populationCap',0))
    offset = int(world.global_value('PopGoalPopulationCapOffset'))
    population = sum(world.defs.item('villager_type', p['templateId']).get('name') != 'Dog Villager' for p in people)
    if cap <= 0 or population < cap + offset:
        return []
    if at - int(state.get('farewellLastAt',0)) < int(world.global_value('PopGoalRetireInterval')):
        return []
    area = int(state['areaId'])
    if area not in (1,2,3):return []
    age = int(world.global_value('PopGoalAgeThreshhold'))
    existence = int(world.global_value('PopGoalMinExistDuration'))
    blocked = blocked_ids(state, world, at)
    eligible = {p['id']:p for p in people if p['id'] not in blocked and world._area(p) == area
                and world.defs.item('villager_type',p['templateId']).get('name') != 'Dog Villager'
                and age <= world.current_age(p, at) < 85
                and 'bornAt' in p and at-int(p.get('createdAt',p['bornAt'])) >= existence}
    # Never split an existing marriage, engagement or family with minors.
    candidates = []
    for p in eligible.values():
        spouse = partner(p, 2)
        if partner(p,4):continue
        if spouse:
            other = eligible.get(spouse)
            if other and partner(other,2)==p['id'] and not partner(other,4) and p['id'] < other['id']:
                candidates.append([p,other])
        else:
            candidates.append([p])
    if not candidates:return []
    group = max(candidates, key=lambda g:(min(world.current_age(p,at) for p in g),len(g),str(g[0]['id'])))
    events = [r for r in world.defs.rows('TimedEvent') if int(r['area'])==area and int(r['TimedEventType'])==1
              and int(r['unlockedLevel'])<=int(state['user'].get('userLevelID',1))
              and ('retiredVillager2' in r['introEventJson']) == (len(group)==2)]
    if not events:return []
    events.sort(key=lambda e:int(e['id']))
    event=events[int(state.get('farewellEventCount',0)) % len(events)]
    # Validate that the requested gift/task and the declared prize exist.
    world.defs.item('task',event['taskId']);world.defs.item('material_type',event['questObjectId'])
    for p in group:p.update(retireAt=at+int(event['Duration']),retireEventID=int(event['id']))
    state['farewellEventCount']=int(state.get('farewellEventCount',0))+1
    state['farewellLastAt']=at
    touch(state, at)
    return [p['id'] for p in group]


def generate(state, world, wants_rules, at):
    schedule(state,world,at)
    selected=list(active_retirements(state,world.defs,at))
    ids={p['id'] for p,_ in selected}
    area_ids={p['id'] for p in actors(state) if world._area(p)==int(state['areaId'])}
    before=state.setdefault('wants',[])
    kept=[];seen=set()
    for w in before:
        ident=w.get('VillagerStringID')
        if w.get('wantableCategoryType')==9 and ident in area_ids:
            if ident not in ids or ident in seen or int(w.get('MaterialID',0))!=1966:continue
            seen.add(ident)
        kept.append(w)
    changed=kept!=before
    state['wants']=kept
    for p,_ in selected:
        if p['id'] not in seen:
            wants_rules._append(state,p,9,1966,at);changed=True
    if changed:touch(state,at)
    return {'result':{'RetireVillagers':[{'VillagerID':p['id'],'RetireAt':int(p['retireAt']),'RetireEventID':int(e['id'])} for p,e in selected],
                      'RetireWantModels':[copy.deepcopy(w) for w in state['wants'] if w.get('wantableCategoryType')==9 and w.get('VillagerStringID') in ids]}}


def group_for(state,defs,at):
    selected=list(active_retirements(state,defs,at))
    if not selected:return [],None
    event=selected[0][1]
    if any(e['id']!=event['id'] or p['retireAt']!=selected[0][0]['retireAt'] for p,e in selected):
        raise ValueError('Ambiguous Farewell schedule')
    people=[p for p,_ in selected]
    expected=2 if 'retiredVillager2' in event['introEventJson'] else 1
    if len(people)!=expected:raise ValueError('Incomplete Farewell group')
    return people,event


def begin(state,world,data,at):
    if type(data.get('amount')) is not int or data['amount']!=0:raise ValueError('Farewell requires a zero-amount timed quest')
    people,event=group_for(state,world.defs,at)
    if not people or str(data.get('objectId',''))!=event['id'] or data.get('villagerId','') not in ('',*(p['id'] for p in people)):
        raise ValueError('No matching Farewell')
    quests=state.setdefault('quests',[])
    for q in quests:
        if q.get('questTypeId')==QUEST_TYPE and str(q.get('objectId'))==event['id'] and q.get('villagerId') in {p['id'] for p in people}:
            return {'userQuest':copy.deepcopy(q)}
    q={'id':'local-quest-'+uuid.uuid4().hex,'questTypeId':QUEST_TYPE,'objectId':event['id'],'amount':0,'villagerId':people[0]['id'],'createdAt':at,'expiresAt':people[0]['retireAt']}
    quests.append(q);touch(state,at)
    return {'userQuest':copy.deepcopy(q)}


def finish(state,world,data,at,owner,economy=None,rng=None):
    if data:raise ValueError('Farewell takes an empty request')
    result={'RetireVillagerIDs':[],'EmptiedShelterIDs':[],'RemovedMaterialIDs':[],'RemovedUserQuestIDs':[],'RemovedUserTaskIDs':[]}
    people,event=group_for(state,world.defs,at)
    if not people:return {'result':result}
    ids={p['id'] for p in people}
    if blocked_ids(state,world,at)&ids:raise ValueError('Finish active work or family commitments before Farewell')
    material=event['questObjectId'];started=int(people[0]['retireAt'])-int(event['Duration'])
    if state['inventory'].get(material,0)<1:raise ValueError('Craft and collect the Farewell gift first')
    if not any(j.get('status')=='harvested' and str(j.get('taskTypeId'))==event['taskId'] and int(j.get('position',{}).get('areaId',0))==int(state['areaId']) and int(j.get('createdAt',0))>=started for j in state.get('workAreas',{}).values()):
        raise ValueError('Craft and collect the Farewell gift first')
    quests=[q for q in state.get('quests',[]) if q.get('questTypeId')==QUEST_TYPE and str(q.get('objectId'))==event['id'] and q.get('villagerId') in ids]
    if not quests:raise ValueError('Start the Farewell quest first')
    prize=json.loads(event['introEventJson'])['rewards_scroll_open'][0]
    if prize.get('reward_name')!='Free Spin' or int(prize['quantity'])!=3:raise ValueError('Unexpected Farewell reward')
    # The native retirement dialog reads result.WheelOfFortuneModel from
    # RetireVillager itself (Script_0661). It does not send daily-spin RPCs.
    # Authored event text promises three spins; combine three independent
    # original draws into the single native reward model, using the first slot
    # for the animation. Do not emit UserWheelOfFortuneModel, which prevents
    # the native timed-event parser from removing departed villagers.
    economy = economy or OriginalEconomyRules(world.defs)
    rng = rng if rng is not None else new_state()
    draws = [economy._draw_wheel(4,1,rng) for _ in range(int(prize['quantity']))]
    totals = {}
    for draw in draws:
        for reward in draw['MaterialTypes']:
            key=reward['MaterialTypeId'];totals[key]=totals.get(key,0)+reward['Amount']
    model={'ResultIndex':draws[0]['ResultIndex'], 'MaterialTypes':[{'MaterialTypeId':key,'Amount':value} for key,value in totals.items()]}
    reserve_ids(state,str(owner),list(ids))
    for p in people:
        for shelter in state['world']['entities']:
            for bed in shelter.get('beds',[]):
                if bed.get('villagerId')==p['id']:
                    OriginalHabitatRules.release_bed(p,shelter,bed)
                    if shelter['id'] not in result['EmptiedShelterIDs']:result['EmptiedShelterIDs'].append(shelter['id'])
        p.update(templateId=int(world.current_villager_type(p,at)['id']),shelterBedId='',retireAt=0,retireEventID=0,retiredAt=at,farewellAt=at,wants=[])
        state.setdefault('retiredVillagers',{})[p['id']]=p
        state['world']['entities'].remove(p);result['RetireVillagerIDs'].append(p['id'])
    state['inventory'][material]-=1
    if state['inventory'][material]==0:result['RemovedMaterialIDs'].append(int(material))
    for q in quests:state['quests'].remove(q);result['RemovedUserQuestIDs'].append(q['id'])
    state['wants']=[w for w in state.get('wants',[]) if w.get('VillagerStringID') not in ids]
    for key,quantity in totals.items():
        key=str(key);state['inventory'][key]=float(economy._number(state['inventory'].get(key,0))+quantity)
    result['WheelOfFortuneModel']=model
    state.setdefault('farewellRewards',[]).append({'at':at,'villagers':sorted(ids),'eventId':event['id'],'draws':draws})
    state['farewellLastAt']=at
    touch(state,at)
    return {'result':result}

