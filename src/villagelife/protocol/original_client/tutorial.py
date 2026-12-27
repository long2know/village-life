"""Initial original-client FTUE records and deliberately limited RPC rules.

These shapes are derived from the 2.11 observed protocol and authored
seq_state_tablet_ftue/villager_starting_variation tables. Unknown operations
MUST fail, never award currency or claim a task succeeded.
"""
from __future__ import annotations
import json
import time
from villagelife.protocol.original_client.catalog import OriginalDefinitions
from villagelife.protocol.original_client.randomness import new_state, choice

STARTING_GEMS = 1000

# The 2.11 client names the two opening babies by fixed list position, not by
# identifier: position 2 receives the boy's name and position 3 the girl's.
# Authored seq_state_tablet_ftue lists the girl first, so a new-village list
# built in table order would swap the twins' names. Keep the canonical order
# here; existing saves are never reordered.
INTRO_VILLAGER_ORDER = ('steve', 'jill', 'baby male', 'baby female', 'sister', 'brother')


class TutorialRules:
    def __init__(self, definitions: OriginalDefinitions):
        self.defs=definitions
        self._sequences=None

    def fresh(self) -> dict:
        steps=self.defs.rows('seq_state_tablet_ftue')
        required={json.loads(s['dataJSON'])['refId'] for s in steps if s['sequenceType']=='62'}
        sources={}
        for source in self.defs.rows('villager_starting_variation'):
            ref=source['refId']
            if ref=='sister' and (source['villagerType']!='11' or not 5<=int(source['startAge'])<=12):
                continue
            if ref in required and ref not in sources:
                sources[ref]=source
        order=[ref for ref in INTRO_VILLAGER_ORDER if ref in sources]
        order += [ref for ref in sources if ref not in order]
        villagers=[{'id':ref,'refId':ref,'name':sources[ref]['name'],
                    'variationId':int(sources[ref]['id'])} for ref in order]
        # The authored table contains four distinct name, hair and appearance
        # variants for each of the two opening adults. Select once and persist
        # the seed and chosen variation with the account's first tutorial save.
        rng=new_state()
        variations=self.defs.rows('villager_starting_variation')
        for ref in ('steve','jill'):
            candidates=[row for row in variations if row['refId']==ref]
            if candidates:
                selected=choice(rng,candidates)
                person=next((v for v in villagers if v['refId']==ref),None)
                if person is not None:
                    person.update(name=selected['name'],variationId=int(selected['id']))
        if {v['refId'] for v in villagers}!=required:
            raise ValueError('Original FTUE definitions inconsistent: missing villagers')
        return {'version':1,'rng':rng,'userHash':{'activeSequence':0,'segmentId':0,'data':{'villagers':villagers}},
                'gameSettings':{},'shelters':{},'startingGemGrant':STARTING_GEMS}

    def sequences(self) -> set[int]:
        if self._sequences is None:
            rows=self.defs.rows('seq_state_tablet_ftue')
            self._sequences={int(r['id']) for r in rows}|{int(r['persist']) for r in rows if int(r['persist'])>0}
        return self._sequences

    @staticmethod
    def rename_villager(save: dict, data: dict, owner: str | None = None) -> None:
        """Resolve exact durable IDs first; FTUE aliases only for authored roles."""
        ident = data.get('villagerId')
        name = data.get('name')
        if not isinstance(ident, str) or not ident or len(ident)>256:
            raise ValueError('Villager identifier required')
        if (not isinstance(name, str) or not name.strip()
                or len(name.strip().encode('utf-8')) > 64
                or any(ord(char) < 32 for char in name)):
            raise ValueError('Invalid villager name')
        name = name.strip()
        roster = save.get('userHash', {}).get('data', {}).get('villagers', [])
        normal = save.get('normal')
        actors = ([a for a in normal.get('world', {}).get('entities', [])
                   if a.get('templateType') == 'villager_type']
                  if isinstance(normal, dict) else [])
        complete = (str((save.get('gameSettings') or {}).get('isFtueComplete', '')).lower()
                    in {'1','true'} or bool(isinstance(normal, dict) and normal.get('tutorialCompletedAt')))
        roles = {'steve','jill','babymale','babyfemale','brother','sister'}
        def role(value):
            if not isinstance(value, str): return None
            value = value.strip().casefold().replace(' ', '').replace('_', '').replace('-', '')
            return value if value in roles else None
        def single(items, label):
            if len(items)>1: raise ValueError('Ambiguous '+label)
            return items[0] if items else None

        # The normal RPC dispatcher already translates numeric wire IDs.
        # Also resolve them here for calls crossing the bridge in a batch.
        if owner is not None:
            from .native_ids import mappings
            if isinstance(normal, dict):
                _, inward = mappings(normal, str(owner))
            else:
                pseudo = {'world': {'entities': [
                    dict(p, templateType='villager_type') for p in roster]}}
                _, inward = mappings(pseudo, str(owner))
            ident = inward.get(ident, ident)
        person = single([p for p in roster if p.get('id')==ident], 'tutorial ID')
        actor = single([p for p in actors if p.get('id')==ident], 'villager ID')
        # Exact authored references are supported; alternate spellings are
        # restricted to FTUE so normal-world NPC IDs cannot be guessed.
        if not person and not actor:
            person = single([p for p in roster if p.get('refId')==ident], 'tutorial reference')
            actor = single([p for p in actors if p.get('refId')==ident], 'villager reference')
        if not person and not actor and not complete:
            alias = ident
            prefix = 'Villager_'+str(owner)+'_' if owner is not None else None
            if prefix and alias.startswith(prefix): alias=alias[len(prefix):]
            target = role(alias)
            if target:
                person = single([p for p in roster if role(p.get('refId'))==target], 'tutorial role')
                actor = single([p for p in actors if role(p.get('refId'))==target], 'villager role')

        def linked(a,b):
            return a.get('id')==b.get('id') or (bool(a.get('refId')) and a.get('refId')==b.get('refId'))
        if isinstance(normal, dict):
            if person and not actor:
                actor = single([a for a in actors if linked(a,person)], 'world link')
            if not actor:
                raise ValueError('Unknown villager in this village')
            if person and not linked(actor,person):
                raise ValueError('Conflicting tutorial and world identity')
            if not person:
                person = single([p for p in roster if linked(actor,p)], 'tutorial link')
            if actor.get('name')!=name:
                actor['name']=name
                actor['updatedAt']=int(time.time())
                normal['revision']=int(normal.get('revision',0))+1
                normal['updatedAt']=actor['updatedAt']
        elif not person:
            raise ValueError('Unknown tutorial villager')
        if person is not None:
            person['name']=name

    def run(self, save: dict, service: str, data: dict, owner: str | None = None) -> tuple[dict,bool]:
        now=int(time.time()); user_hash=save['userHash']
        if service=='ClientUserHashService/GetUserHash':
            return {'userHash':user_hash},False
        if service=='ClientUserHashService/SetActiveSequence':
            value=data.get('activeSequence')
            if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value)<=9:
                value=int(value)
            if type(value) is not int or value not in self.sequences():
                raise ValueError('Unknown original tutorial checkpoint')
            user_hash['activeSequence']=value
            return {},True
        if service in {'ClientUserHashService/SetVillagerName','ClientVillagerService/SetName'}:
            self.rename_villager(save,data,owner)
            return {},True
        if service=='ClientSettingService/GetUserGameSettings':
            values=dict(save.get('gameSettings') or {})
            if 'activeSequenceId' in values:values['activeSequence']=values['activeSequenceId']
            if isinstance(save.get('normal'), dict):
                values['lastViewedArea'] = str(save['normal']['areaId'])
            return {'gameSettings':[{'key':k,'value':v} for k,v in values.items()]},False
        if service=='ClientSettingService/SaveGameSetting':
            key=data.get('key');value=data.get('value')
            if not isinstance(key,str) or not key or len(key)>128 or not isinstance(value,(str,int,float,bool)) or len(str(value).encode())>65536:
                raise ValueError('Invalid game setting')
            value=str(value).lower() if isinstance(value,bool) else str(value)
            settings=save.setdefault('gameSettings',{});settings[key]=value
            if key in {'activeSequence','activeSequenceId'}:
                settings['activeSequence']=value;settings['activeSequenceId']=value
            return {},True
        if service=='ClientUserShelterService/ResetHappinessTimer':
            ident=data.get('userShelterId')
            if not isinstance(ident,str) or not ident or len(ident)>128 or any(ord(c)<32 for c in ident):
                raise ValueError('Invalid shelter identifier')
            record=save.setdefault('shelters',{}).setdefault(ident,{'id':ident})
            record['happinessCollectedAt']=now
            return {'userShelter':dict(record)},True
        if service=='ClientUser/KeepActive':
            save['lastActiveAt']=now
            return {},True
        raise NotImplementedError(service)
