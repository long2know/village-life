"""Local-only opt-in video playback and one-time gem awards."""
from pathlib import Path
import math, secrets, struct, time, threading, json
from dataclasses import dataclass

SERVICE = 'ClientAdvertisement/GetVideoRewardGemAmount'
PREFIX = '/local-ads/'
LIMIT = 10
WINDOW = 86400
REWARD = 1
MAX_VIDEO = 64 * 1024 * 1024


def duration(path):
    """Read movie duration from MP4 mvhd; no external dependencies."""
    with path.open('rb') as f:
        def atoms(end):
            while f.tell() + 8 <= end:
                start=f.tell(); size, kind=struct.unpack('>I4s', f.read(8)); header=8
                if size == 1:
                    size=struct.unpack('>Q',f.read(8))[0]; header=16
                elif size == 0: size=end-start
                if size < header or start+size > end: raise ValueError('Invalid MP4 atom')
                yield kind, start+size
                f.seek(start+size)
        for kind, end in atoms(path.stat().st_size):
            if kind != b'moov': continue
            for child, finish in atoms(end):
                if child != b'mvhd': continue
                b=f.read(min(32,finish-f.tell()))
                if len(b)<20: raise ValueError('Short movie header')
                if b[0]==0: scale,ticks=struct.unpack_from('>II',b,12)
                elif b[0]==1 and len(b)>=32: scale,ticks=struct.unpack_from('>IQ',b,20)
                else: raise ValueError('Unsupported movie header')
                if scale and 1 <= ticks/scale <= 300: return ticks/scale
    raise ValueError('No valid movie duration')

@dataclass
class Ticket:
    token: str
    identity: object
    file: Path
    duration: float
    issued: float
    streamed: float | None = None
    completed: bool = False

class LocalAds:
    def __init__(self, game, folder=None, *, clock=time.time, monotonic=time.monotonic):
        self.game=game
        self.folder=Path(folder) if folder is not None else Path(__file__).resolve().parents[4]/'ads'
        self.clock=clock; self.mono=monotonic
        self.lock=threading.RLock()
        self.identities={}; self.tickets={}; self.last_file=None
        # LOCAL_ADS_SERVER_V3
        self._report('server_started', version=3, folder_exists=self.folder.is_dir(), playable=len(self._pool()))

    def _pool(self):
        pool=[]
        for path in sorted(self.folder.glob('*.mp4')):
            try:
                if path.is_symlink() or not 0<path.stat().st_size<=MAX_VIDEO: continue
                pool.append((path,duration(path)))
            except (OSError,ValueError,struct.error): continue
        return pool

    def diagnostic_status(self):
        result={'version':3,'folderExists':self.folder.is_dir(),'playableVideos':len(self._pool()),'dailyCap':LIMIT}
        with self.lock:
            try:
                current=[v for v in self.identities.values() if self.game.sessions.identity_is_current(v)]
                result['activeSessions']=len(current)
                if len(current)==1:
                    snap=self.game.repo.read_village(current[0].village_id)
                    state=(snap.payload.get('originalSave') or {}).get('normal')
                    result['normalWorld']=isinstance(state,dict)
                    if isinstance(state,dict):result['remaining']=max(0,LIMIT-len(self._history(state,int(self.clock()))))
            except Exception:result['sessionCheck']='unavailable'
        return result

    def trace_rpc(self, request, response):
        # Only allowlisted service names and response metadata; no tokens or request values.
        calls=(request.get('data') or {}).get('calls',[])
        rows=(response.get('data') or {}).get('calls',[])
        if not isinstance(calls,list) or not isinstance(rows,list):return
        for call, row in zip(calls,rows):
            if not isinstance(call,dict) or not isinstance(row,dict):continue
            service=call.get('service','')
            if service not in ('ClientAdvertisement/SyncVideoWatchedCount','ClientData/GetEmbedVideoData',SERVICE,'ClientSettingService/GetUserGameSettings','ClientAdvertisement/PuppetShow','ClientStartupService/GetStartupInfo'):continue
            data=row.get('data')
            if not isinstance(data,dict):data={}
            info={'service':service,'code':row.get('code'),'responseKeys':sorted(data)}
            if service=='ClientSettingService/GetUserGameSettings' and row.get('code')==200:
                info['lastWatchPresent']=False
                settings=data.get('gameSettings',[])
                if isinstance(settings,list):
                    for entry in settings:
                        if not isinstance(entry,dict) or entry.get('key')!='videoLastWatch':continue
                        info['lastWatchPresent']=True
                        try:old=int(entry.get('value',''))
                        except (TypeError,ValueError):continue
                        now=int(self.clock())
                        if old>now:
                            # Do not rewrite persisted reward history. Native uses this setting
                            # as a timestamp; a future value would delay its eligibility check.
                            entry['value']=str(now)
                            info['futureLastWatchCorrected']=True
                            info['futureSeconds']=old-now
                        else:info['futureLastWatchCorrected']=False
            if service==SERVICE:
                result=data.get('result',{})
                if isinstance(result,dict):info['reward']=result.get('TotalGems')
            self._report('rpc',**info)

    def _report(self, event, **info):
        import os
        if os.environ.get("VL_VERBOSE_RPC") != "1":
            return
        try:
            with (self.folder.parent/'Local-Ads-Report.jsonl').open('a', encoding='utf-8') as f:
                f.write(json.dumps({'at':int(self.clock()),'event':event,**info},ensure_ascii=False)+'\n')
        except OSError:
            pass

    def note(self, identity):
        with self.lock:
            self.identities[identity.village_id]=identity

    def _identity(self):
        self.identities={k:v for k,v in self.identities.items() if self.game.sessions.identity_is_current(v)}
        if len(self.identities)!=1:
            raise PermissionError('Local ads require exactly one active village')
        return next(iter(self.identities.values()))

    @staticmethod
    def _history(state, at):
        records=state.get('localAdRewardsV1', [])
        # Do not silently accept future timestamps after a system clock rollback.
        return [r for r in records if isinstance(r,dict) and type(r.get('at')) is int and r['at'] > at-WINDOW]

    def prepare(self):
        with self.lock:
            ident=self._identity(); now=int(self.clock())
            snap=self.game.repo.read_village(ident.village_id)
            state=(snap.payload.get('originalSave') or {}).get('normal')
            if not isinstance(state,dict): raise PermissionError('Complete the tutorial first')
            if len(self._history(state,now))>=LIMIT: raise PermissionError('Daily ad limit reached')
            self.tickets.clear() # one film in flight on this single-player local server
            pool=self._pool()
            if not pool: raise ValueError('No playable local MP4 files')
            choices=[p for p in pool if p[0]!=self.last_file] or pool
            path, seconds=secrets.choice(choices); self.last_file=path
            token=secrets.token_hex(24)
            self.tickets[token]=Ticket(token,ident,path,seconds,self.mono())
            self._report("prepared",file=path.name,duration=seconds,watched=len(self._history(state,now)))
            return token

    def _ticket(self, token):
        item=self.tickets.get(token)
        if item is None or self.mono()-item.issued>900 or not self.game.sessions.identity_is_current(item.identity):
            raise PermissionError('Expired local ad')
        return item

    def stream(self, token):
        with self.lock:
            item=self._ticket(token)
            return item.file

    def mark_streamed(self, token):
        with self.lock:
            item=self._ticket(token)
            if item.streamed is None:
                item.streamed=self.mono()
                self._report("stream_started",file=item.file.name)

    def finish(self, token):
        with self.lock:
            item=self._ticket(token)
            if item.streamed is None or self.mono()-item.streamed < item.duration-0.6:
                raise PermissionError('Film has not finished')
            item.completed=True
            self._report("completed",file=item.file.name,elapsed=round(self.mono()-item.streamed,3))

    def claim(self, state, identity, data):
        # Native callback passes VideoRewardTypeID 0 or 1. Its parser expects
        # result.TotalGems as a DELTA, not the current gem balance.
        if type(data.get('VideoRewardTypeID')) is not int or data['VideoRewardTypeID'] not in (0,1):
            return {'result':{'TotalGems':0}}
        with self.lock:
            at=int(self.clock()); records=self._history(state,at)
            item=next((t for t in self.tickets.values() if t.identity==identity and t.completed and self.mono()-t.issued<=900),None)
            if item is None or len(records)>=LIMIT or any(r.get('token')==item.token for r in records):
                self._report('reward_not_granted',reason='no completed ticket, already rewarded, or daily cap')
                return {'result':{'TotalGems':0}}
            old=state.setdefault('inventory',{}).get('323',0)
            if type(old) not in (int,float) or not math.isfinite(old) or old<0: raise ValueError('Invalid gem balance')
            state['inventory']['323']=old+REWARD
            state['localAdRewardsV1']=records+[{'token':item.token,'at':at}]
            state['revision']=int(state.get('revision',0))+1
            self._report('reward_prepared',amount=REWARD,watched=len(records)+1)
            return {'result':{'TotalGems':REWARD}}


def handle(handler,path):
    """Called only after the existing loopback/transport-key checks."""
    if not path.startswith(PREFIX):return False
    try:
        ads=handler.server.original.local_ads
        sub=path[len(PREFIX):]
        if handler.command=='HEAD' and not sub.startswith('video/'):
            handler.send_response(405);handler.send_header('Content-Length','0');handler.end_headers();return True
        if sub=='start':
            ads._report('start_requested',playable=len(ads._pool()))
            handler._binary(200,ads.prepare().encode('ascii'), 'text/plain');return True
        if sub.startswith('complete/'):
            ads.finish(sub[9:]);handler._binary(200,b'OK','text/plain');return True
        if sub.startswith('video/'):
            token=sub[6:]; file=ads.stream(token); size=file.stat().st_size
            import re
            start,end,status=0,size-1,200
            header=handler.headers.get('Range')
            if header:
                m=re.fullmatch(r'bytes=(\d*)-(\d*)',header)
                if not m or not (m[1] or m[2]):raise ValueError('Invalid Range')
                if not m[1]:start=max(0,size-int(m[2]))
                else:start=int(m[1]);end=min(end,int(m[2])) if m[2] else end
                if not 0<=start<=end<size:
                    handler.send_response(416);handler.send_header('Content-Range',f'bytes */{size}');handler.send_header('Content-Length','0');handler.end_headers();return True
                status=206
            with file.open('rb') as f:
                if handler.command!='HEAD':ads.mark_streamed(token)
                handler.send_response(status);handler.send_header('Content-Type','video/mp4');handler.send_header('Accept-Ranges','bytes')
                handler.send_header('Cache-Control','no-store');handler.send_header('Content-Length',str(end-start+1))
                if status==206:handler.send_header('Content-Range',f'bytes {start}-{end}/{size}')
                handler.end_headers()
                if handler.command=='HEAD':return True
                f.seek(start); left=end-start+1
                try:
                    while left:
                        b=f.read(min(left,65536))
                        if not b:break
                        handler.wfile.write(b);left-=len(b)
                except (BrokenPipeError,ConnectionResetError,TimeoutError):pass
            return True
        handler._binary(404,b'Unknown local ad operation','text/plain')
    except (PermissionError,ValueError,OSError) as exc:
        known={'Local ads require exactly one active village','Complete the tutorial first','Daily ad limit reached','No playable local MP4 files','Expired local ad','Film has not finished','Invalid Range'}
        ads._report('request_rejected',operation=sub.split('/',1)[0] if sub.split('/',1)[0] in ('start','video','complete') else 'unknown',reason=str(exc) if str(exc) in known else type(exc).__name__)
        if handler.command=='HEAD':
            handler.send_response(403);handler.send_header('Content-Length','0');handler.end_headers()
        else:handler._binary(403,str(exc).encode('utf-8'),'text/plain')
    return True
