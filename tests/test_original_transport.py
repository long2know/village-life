"""Transport checks for standalone-parity local ads and local NPC chat hooks."""
from __future__ import annotations
import json
import struct
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from test_original_client import fake_tables
from villagelife.persistence.sqlite_store import SqliteSaveRepository
from villagelife.protocol.legacy_codec import encode, decode
from villagelife.protocol.original_client.catalog import OriginalDefinitions
from villagelife.protocol.original_client.services import OriginalClientGame
from villagelife.transport.http_api import ApiServer


def minimal_mp4(seconds: float = 1.0) -> bytes:
    """Smallest accepted movie header (one-second mvhd, no media track)."""
    timescale = 1000
    payload = (b'\x00\x00\x00\x00'           # version 0 + flags
               + b'\x00' * 8                  # creation / modification
               + struct.pack('>II', timescale, int(seconds * timescale))
               + b'\x00' * 80)
    mvhd = struct.pack('>I4s', 8 + len(payload), b'mvhd') + payload
    return struct.pack('>I4s', 8 + len(mvhd), b'moov') + mvhd


class OriginalTransportParityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        fake_tables(self.root / 'tables.sqlite3')
        self.repo = SqliteSaveRepository(self.root / 'new.sqlite3')
        self.game = OriginalClientGame(self.repo, OriginalDefinitions(self.root / 'tables.sqlite3'))
        self.game.local_ads.folder = self.root / 'ads'
        self.server = ApiServer(('127.0.0.1', 0), self.repo, self.game)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)

    def close_server(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=4)

    def request(self, method, path, *, body=None, headers=None):
        req = urllib.request.Request(
            f'http://127.0.0.1:{self.server.server_port}{path}',
            data=body, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as error:
            try:
                return error.code, dict(error.headers), error.read()
            finally:
                error.close()

    def post_original(self, route, record, *, headers=None):
        return self.request('POST', route, body=encode(record, compressed=True), headers=headers)

    def login(self, device, prefix=''):
        status, headers, payload = self.post_original(
            f'{prefix}/web/ClientService/Login', {'deviceId': device})
        self.assertEqual(status, 200)
        return decode(payload)[0]['data']['users'][0], headers

    @staticmethod
    def normal_world(gems=10):
        return {
            'areaId': 1, 'scenarioId': 2, 'revision': 0,
            'user': {'userLevelID': 1, 'userLevel': 1, 'xp': 0,
                     'populationCap': 2, 'maxAreaId': 1},
            'inventory': {'323': gems}, 'world': {'entities': []},
        }

    def test_local_ads_health_head_and_policy_rejections(self):
        status, _, body = self.request('GET', '/health')
        self.assertEqual(status, 200)
        health = json.loads(body)
        self.assertEqual(health['localAds'], {
            'version': 3, 'folderExists': False, 'playableVideos': 0,
            'dailyCap': 10, 'activeSessions': 0})
        status, headers, body = self.request('HEAD', '/local-ads/start')
        self.assertEqual(status, 405)
        self.assertEqual(body, b'')
        # HEAD only reaches the video handler for /local-ads/video/ paths.
        status, _, _ = self.request('HEAD', '/local-ads/video/not-a-ticket')
        self.assertEqual(status, 403)
        # No authenticated village yet: the ad service refuses to prepare one.
        status, _, body = self.request('GET', '/local-ads/start')
        self.assertEqual(status, 403)
        self.assertEqual(body, b'Local ads require exactly one active village')
        status, _, _ = self.request('GET', '/local-ads/start', headers={'Origin': 'http://example'})
        self.assertEqual(status, 403)
        status, _, _ = self.request('GET', '/local-ads/start', headers={'Host': 'evil.example'})
        self.assertEqual(status, 403)

    def test_local_ads_video_flow_and_rpc_reward(self):
        (self.root / 'ads').mkdir()
        (self.root / 'ads' / 'clip.mp4').write_bytes(minimal_mp4(1.0))
        profile, _ = self.login('ads-player')
        identity = self.game.sessions.authenticate(profile)

        def prepare(payload):
            payload['originalSave']['normal'] = self.normal_world(10)
            return {}

        self.repo.mutate(identity.village_id, operation_key='fixture:ads',
                         request={}, change=prepare)
        clock = [1000.0]
        self.game.local_ads.mono = lambda: clock[0]
        status, _, body = self.request('GET', '/local-ads/start')
        self.assertEqual(status, 200)
        token = body.decode('ascii')
        self.assertTrue(token)
        status, headers, body = self.request('HEAD', f'/local-ads/video/{token}')
        self.assertEqual(status, 200)
        self.assertEqual(headers.get('Content-Type'), 'video/mp4')
        self.assertGreater(int(headers.get('Content-Length', '0')), 0)
        status, headers, body = self.request(
            'GET', f'/local-ads/video/{token}', headers={'Range': 'bytes=0-7'})
        self.assertEqual(status, 206)
        self.assertEqual(headers.get('Content-Range', '').split('/')[0], 'bytes 0-7')
        self.assertEqual(len(body), 8)
        status, headers, body = self.request('GET', f'/local-ads/video/{token}')
        self.assertEqual(status, 200)
        self.assertEqual(len(body), (self.root / 'ads' / 'clip.mp4').stat().st_size)
        clock[0] += 0.7
        status, _, body = self.request('GET', f'/local-ads/complete/{token}')
        self.assertEqual(status, 200)
        self.assertEqual(body, b'OK')

        def claim(call_id):
            record = {key: profile[key] for key in ('deviceId', 'sessionId', 'pId')}
            record['data'] = {'calls': [{'id': call_id,
                'service': 'ClientAdvertisement/GetVideoRewardGemAmount',
                'data': {'VideoRewardTypeID': 1}}]}
            status, _, payload = self.post_original('/web/ClientService/Process', record)
            self.assertEqual(status, 200)
            return decode(payload)[0]['data']['calls'][0]

        first = claim('claim-1')
        self.assertEqual(first['code'], 200)
        self.assertEqual(first['data'], {'result': {'TotalGems': 1}})
        state = (self.repo.read_village(identity.village_id).payload
                 .get('originalSave') or {}).get('normal')
        self.assertEqual(state['inventory']['323'], 11)
        self.assertEqual(len(state['localAdRewardsV1']), 1)
        second = claim('claim-2')
        self.assertEqual(second['code'], 200)
        self.assertEqual(second['data'], {'result': {'TotalGems': 0}})

    def test_embedded_transport_key_close_header_and_local_npc_chat(self):
        key = 'AbCdEfGhIjKl'
        self.server.transport_key = key
        self.server.embedded_android = True
        status, _, _ = self.post_original('/web/ClientService/Login', {'deviceId': 'no-key'})
        self.assertEqual(status, 403)
        profile, headers = self.login('embedded-player', prefix=f'/{key}')
        self.assertEqual(headers.get('Connection'), 'close')
        self.assertEqual(profile['deviceId'], 'embedded-player')
        identity = self.game.sessions.authenticate(profile)

        def open_village(payload):
            payload['originalSave']['normal'] = self.normal_world(10)
            return {}

        self.repo.mutate(identity.village_id, operation_key='fixture:chat',
                         request={}, change=open_village)
        chat = {'Content-Type': 'application/json'}
        status, _, body = self.request(
            'POST', f'/{key}/local-npc-chat/send',
            body=json.dumps({'text': 'Hello neighbours', 'room': 'chat1'}).encode('utf-8'),
            headers=chat)
        self.assertEqual(status, 200, body)
        sent = json.loads(body)
        self.assertTrue(sent['npc'])
        self.assertTrue(any(m['text'] == 'Hello neighbours' for m in sent['messages']))
        status, _, body = self.request(
            'POST', f'/{key}/local-npc-chat/poll',
            body=json.dumps({'room': 'chat1'}).encode('utf-8'), headers=chat)
        self.assertEqual(status, 200)
        self.assertIn('messages', json.loads(body))
        status, _, body = self.request(
            'POST', f'/{key}/local-npc-chat/roster',
            body=json.dumps({'room': 'chat1'}).encode('utf-8'), headers=chat)
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(json.loads(body)['users']), 1)
        status, _, body = self.request(
            'POST', f'/{key}/local-npc-chat/reset',
            body=json.dumps({'room': 'chat1'}).encode('utf-8'), headers=chat)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {'messages': [], 'npc': True})
        status, _, _ = self.request(
            'POST', f'/{key}/local-npc-chat/send',
            body=json.dumps({'text': 'Hello', 'room': 'other'}).encode('utf-8'), headers=chat)
        self.assertEqual(status, 400)
        self.server.embedded_android = False
        status, _, body = self.request(
            'POST', f'/{key}/local-npc-chat/poll',
            body=json.dumps({'room': 'chat1'}).encode('utf-8'), headers=chat)
        self.assertEqual(status, 401)
        self.assertEqual(json.loads(body), {'error': 'Local NPC chat unavailable'})


if __name__ == '__main__':
    unittest.main()
