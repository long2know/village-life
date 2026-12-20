"""Original loopback community channel for the private NPC provider."""
from __future__ import annotations

import os as _v7_os
_V21_VERBOSE_RPC = _v7_os.environ.get("VL_VERBOSE_RPC") == "1"

import time
import uuid
import logging
from threading import Lock

from villagelife.support import record_missing, record_original_call, batch_diagnostics
from .randomness import new_state
from .relationships import COMMUNITY_SERVICES
from .sessions import ClientIdentity
from .indexes import entity_scope
from .local_friends import (PersistentFriendsRules, SOCIAL_CALLS, social_read, add_friend, remove_friend, due, advance, request_target, accepted_response, friend_list)

EMPTY_LISTS = {
    'UserMessage/GetInbox': ('UserMessages', 'FriendshipRequests', 'GroupRequests',
                             'GroupInvites', 'ChatroomInvites', 'GlobalMessageDetails'),
    'Friendship/GetByUser': ('Users', 'Groups', 'MasterUsers', 'Friendships'),
    'MaterialRequest/GetReceived': ('MaterialRequests',),
    'Group/GetTop': ('Groups',),
    'User/GetTop': ('Users', 'Groups'),
}


class CommunityRules:
    def __init__(self, repo, sessions, dating):
        self.repo = repo
        self.sessions = sessions
        self.dating = dating
        self.local_friends = PersistentFriendsRules()
        self._identities = {}
        self._identity_lock = Lock()
        self._active_identity = None

    @property
    def active_identity(self):
        return self._active_identity

    @active_identity.setter
    def active_identity(self, identity):
        with self._identity_lock:
            self._active_identity = identity
            if identity is not None:
                if len(self._identities) >= 128 and identity.player_id not in self._identities:
                    self._identities.pop(next(iter(self._identities)))
                self._identities[identity.player_id] = identity

    def identify(self, document):
        owner = str(document.get('UserId', 0))
        if 'sessionId' in document or 'deviceId' in document:
            try:
                identity = self.sessions.authenticate({**document, 'pId': owner})
            except (ValueError, PermissionError):
                return None
            return identity
        # The native community envelope supplies UserId only. The private
        # loopback server binds that envelope to its latest authenticated game
        # session, regardless of how many older devices are in the database.
        # The HTTP adapter requires the prepared APK's private capability before
        # this legacy envelope is admitted. Bind each owner independently, and
        # reject old login identities instead of trusting a mutable latest owner.
        with self._identity_lock:
            active = self._identities.get(owner)
        return active if active is not None and self.sessions.identity_is_current(active) else None

    def dispatch(self, ident, service, data):
        if not isinstance(data, dict):
            raise ValueError('Community action data must be an object')
        state = None
        if ident is not None:
            payload = self.repo.read_village(ident.village_id).payload
            state = (payload.get('originalSave') or {}).get('normal')
        # Only the matching native offline bridge may enable the original chat.
        if (_v7_os.environ.get('VL_ORIGINAL_CHAT_READY') == '1' and
            service in {'Chatroom/GetByUser','Chatroom/Get','Chatroom/GetChatroomUsers',
                        'Chatroom/Subscribe','Chatroom/Unsubscribe','Chatroom/Create','Chatroom/Close','Chatroom/Leave',
                        'User/GetByExternalChatUserId','User/GetByExternalChatUserIds'}):
            if ident is None or state is None:
                raise PermissionError('Local chat session unavailable')
            from .local_friends import native_chat_community
            return native_chat_community(state,ident.player_id,self.dating.world,service,data)

        if service in COMMUNITY_SERVICES:
            if ident is None:
                if service == 'CharacterRequest/GetReceived':
                    return {'CharacterRequests': []}
                raise PermissionError('Community identity unavailable')
            if state is None:
                if service == 'CharacterRequest/GetReceived':
                    return {'CharacterRequests': []}
                raise PermissionError('Community village is not ready for dating')
            at = int(time.time())
            if service == 'CharacterRequest/GetReceived':
                # Persist the generated incoming invitation atomically only
                # when a local adult has an active love wish and an available friend.
                if self.dating.plan_friend_invites(state,at,ident.player_id):
                    def incoming(payload):
                        normal=payload['originalSave']['normal']
                        self.dating.queue_friend_invites(normal,at,ident.player_id)
                        return self.dating.inbox(normal,at,ident.player_id)
                    _, result, _=self.repo.mutate(ident.village_id,
                        operation_key=f'friends-incoming-date:{uuid.uuid4()}',
                        request={'service':'friends-incoming-date'},change=incoming)
                    return result
                return self.dating.inbox(state, at, ident.player_id)

            def apply(payload):
                save = payload['originalSave']
                if service == 'CharacterRequest/Delete':
                    return self.dating.remove(save['normal'], data, at)
                rng = save.get('rng')
                if rng is None:
                    rng = save['rng'] = new_state()
                result = self.dating.create(save['normal'], data, at, ident.player_id, rng)
                update = getattr(self, 'achievement_update', None)
                if update is not None:
                    update(save['normal'], at)
                return result

            _, result, _ = self.repo.mutate(ident.village_id, operation_key=f'community:{uuid.uuid4()}',
                                            request={'service': service, 'data': data}, change=apply)
            return result


        if service in SOCIAL_CALLS and ident is not None and state is not None:
            at = int(time.time())
            world = self.dating.world
            if service in {'FriendshipRequest/Create','Friendship/Unfriend','FriendshipRequest/Accept',
                           'FriendshipRequest/Decline','FriendshipRequest/Delete'}:
                def apply_social(payload):
                    normal = payload['originalSave']['normal']
                    advance(normal,world,at)
                    if service == 'FriendshipRequest/Create':
                        target=request_target(data,ident.player_id)
                        add_friend(normal,ident.player_id,target,world,at)
                        return accepted_response(normal,ident.player_id,target,at,world)
                    elif service == 'Friendship/Unfriend':
                        remove_friend(normal,request_target(data,ident.player_id))
                    return friend_list(normal,ident.player_id,at,world)
                _, result, _ = self.repo.mutate(ident.village_id,operation_key=f'friends:{uuid.uuid4()}',
                    request={'service':service,'data':data},change=apply_social)
                return result
            if due(state,world,at):
                def advance_social(payload):
                    advance(payload['originalSave']['normal'],world,at)
                    return {}
                self.repo.mutate(ident.village_id,operation_key=f'friends-tick:{uuid.uuid4()}',
                    request={'service':'friends-tick'},change=advance_social)
                state=self.repo.read_village(ident.village_id).payload['originalSave']['normal']
            result = social_read(state,ident.player_id,at,world,service,data)
            if (_v7_os.environ.get('VL_ORIGINAL_CHAT_READY') == '1' and service == 'User/Get'
                and isinstance(result.get('User'),dict)
                and str(result['User'].get('Id')) == str(ident.player_id)):
                result['User']['ExternalChatUserId'] = 1
            return result

        if service.startswith('MaterialRequest/') and set(data) == {'ForUserIds', 'MaterialId'}:
            if ident is None or state is None:
                raise PermissionError('Village unavailable')

            at = int(time.time())

            def validate_material(material_id):
                if str(material_id) in {'0', '7', '323'}:
                    return False
                try:
                    self.dating.world.defs.item(
                        'material_type', material_id
                    )
                    return True
                except KeyError:
                    return False

            def apply_material_request(payload):
                normal = payload['originalSave']['normal']

                created = self.local_friends.request(
                    normal,
                    ident.player_id,
                    data['ForUserIds'],
                    data['MaterialId'],
                    at,
                    validate_material
                )

                if _V21_VERBOSE_RPC:
                    print(
                        '[Local Friends] Queued:',
                        len(created),
                        flush=True
                    )

                return {}

            _, result, _ = self.repo.mutate(
                ident.village_id,
                operation_key=f'local-friends:{uuid.uuid4()}',
                request={'service': service, 'data': data},
                change=apply_material_request
            )

            return result


        if service == 'MaterialRequest/GetReceived':
            if ident is None or state is None:
                return {'MaterialRequests': []}

            gifts = self.local_friends.inbox(state, int(time.time()))
            profile = state.get('user', {}) or {}
            player = {
                'id': str(ident.player_id),
                'firstname': str(profile.get('name') or 'Local Village'),
            }
            result = []
            for gift in gifts:
                # The native parser treats this as the response to an
                # outgoing buildable/material request (not a new request).
                npc = {'id': str(gift['npcId']),
                       'firstname': gift['npcName']}
                result.append({
                    'ID': gift['id'],
                    'userRequestId': gift['id'],
                    'requestTypeId': 3,
                    'requestStatusTypeId': 1,
                    'notificationTypeId': 0,
                    'isIncoming': 'false',
                    'createdAt': gift['readyAt'],
                    'sender': {'user': dict(player)},
                    'recipient': {'user': npc},
                    'data': {'materialTypeId': int(gift['materialId']),
                             'amount': gift['quantity']},
                })
            if _V21_VERBOSE_RPC:
                print('[Local Friends] Ready gift responses:', len(result), flush=True)
            return {'MaterialRequests': result}



        if service == 'Friendship/GetByUser':
            logging.getLogger(__name__).warning('Local friend request has no authenticated identity')
        if service in EMPTY_LISTS:
            return {key: [] for key in EMPTY_LISTS[service]}
        if service not in {'User/Get', 'ApplicationSetting/Get'}:
            raise NotImplementedError('Community operation not implemented')
        profile = state.get('user', {}) if state else {}
        result = {'User': {'Id': int(ident.player_id) if ident else 1,
                           'Name': profile.get('name', 'Local Village'), 'GroupId': 0,
                           'IsAcceptingInvites': False, 'XpLevel': profile.get('userLevelID', 1)},
                  'Group': {}}

        if service == 'ApplicationSetting/Get':
            result['ApplicationSettings'] = [
                {'Key': 'ChatEnabled', 'Value': '1' if _v7_os.environ.get('VL_ORIGINAL_CHAT_READY') == '1' else '0'},
                {'Key': 'MaxFriendsPerPlayer', 'Value': '15'},
                {'Key': 'MaxPlayersInPublicChatroom', 'Value': '16' if _v7_os.environ.get('VL_ORIGINAL_CHAT_READY') == '1' else '0'},
                {'Key': 'MaxPlayersInGroupChatroom', 'Value': '0'},
                {'Key': 'MaxPlayersInPrivateChatroom', 'Value': '16' if _v7_os.environ.get('VL_ORIGINAL_CHAT_READY') == '1' else '0'},
                {'Key': 'MaxPrivateChatroomsPerPlayer', 'Value': '4' if _v7_os.environ.get('VL_ORIGINAL_CHAT_READY') == '1' else '0'}
            ]

        return result

    def process(self, document):
        with self.repo.request_scope(), batch_diagnostics(self.repo), entity_scope():
            return self._process(document)

    def _process(self, document):
        calls = document.get('Calls')
        if (not isinstance(calls, list) or not 1 <= len(calls) <= 250
                or any(not isinstance(c, dict) for c in calls)):
            raise ValueError('Community calls array required')
        ident = self.identify(document)
        results = []
        for call in calls:
            service = call.get('Service')
            data = call.get('Data', {})
            code, message, result = 200, '', {}
            try:
                if not isinstance(service, str) or len(service) > 160:
                    raise ValueError('Invalid community service')
                result = self.dispatch(ident, service, data)
            except PermissionError as exc:
                code, message = 403, str(exc)
            except (KeyError, TypeError, ValueError) as exc:
                code, message = 400, str(exc)[:200]
            except NotImplementedError as exc:
                code, message = 501, str(exc)
            if isinstance(service, str):
                try:
                    if code == 501:
                        record_missing(self.repo, 'RPC', service, code)
                    record_original_call(self.repo, service, code, result, data, message)
                except Exception:
                    pass
            response = {'Id': call.get('Id', call.get('Id:')), 'code': code, 'Data': result}
            if message:
                response['message'] = message
            results.append(response)
        return {'code': 200, 'data': results}

