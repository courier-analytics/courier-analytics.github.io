"""Fail-closed, process-wide 1C admission and durable HTTP/task budgets."""
from contextlib import contextmanager
from datetime import datetime
import fcntl,json,os,stat,time
from pathlib import Path
from prepare_openvpn import private_write
POLICY=Path('/etc/courier-onec/policy.json')
ROOT=Path('/opt/courier-analytics/private/onec-load')

class Paused(RuntimeError):pass

def deny_legacy():
    raise Paused("Legacy 1C HTTP probes disabled; use the governed session service")


def policy(path=POLICY,now=None):
    now=time.time() if now is None else now
    try:
        info=path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_mode&0o077 or info.st_uid!=os.geteuid():raise Paused('1C policy permissions invalid')
        p=json.loads(path.read_text())
    except (OSError,ValueError,TypeError):raise Paused('1C access paused: no valid policy') from None
    if p.get('enabled') is not True:raise Paused('1C access paused')
    for key in ('approved_by_owner','approval_reference'):
        if not isinstance(p.get(key),str) or not p[key].strip():raise Paused('1C owner approval missing')
    try:
        expiry=datetime.fromisoformat(p['expires_at'])
        if expiry.tzinfo is None or expiry.timestamp()<=now:raise ValueError()
    except (KeyError,ValueError,TypeError):raise Paused('1C approval expired or absent') from None
    for key in ('requests_per_minute','requests_per_day','requests_per_session','sessions_per_day','tasks_per_hour','max_inflight','session_seconds'):
        if type(p.get(key)) is not int or p[key]<1:raise Paused('1C approved limits incomplete')
    for key in ('min_request_interval','min_task_interval','pool_cache_seconds'):
        if type(p.get(key)) not in (int,float) or not 0<p[key]<float('inf'):raise Paused('1C approved pacing incomplete')
    if p.get('writes_enabled') is True and (type(p.get('writes_per_day')) is not int or p['writes_per_day']<1):raise Paused('1C write budget absent')
    return p


class Governor:
    def __init__(self,root=ROOT,config=POLICY,clock=time.time,sleep=time.sleep):
        self.root=Path(root);self.config=Path(config);self.clock=clock;self.sleep=sleep
        self.root.mkdir(parents=True,mode=0o700,exist_ok=True);self.root.chmod(0o700)
        self.state_path=self.root/'state.json';self.inflight=set();self.session_requests=0
    @contextmanager
    def state(self):
        with (self.root/'budget.lock').open('a') as lock:
            os.chmod(lock.name,0o600);fcntl.flock(lock,fcntl.LOCK_EX)
            value=json.loads(self.state_path.read_text()) if self.state_path.exists() else {}
            try:yield value
            finally:private_write(self.state_path,json.dumps(value))
    def check(self):
        p=policy(self.config,self.clock())
        with self.state() as state:
            if state.get('circuit'):raise Paused('1C circuit open: '+state['circuit'])
        return p
    def trip(self,reason):
        with self.state() as state:
            state['circuit']=reason;state['tripped_at']=self.clock()
        raise Paused('1C circuit open: '+reason)
    def reserve(self,key,window,limit):
        now=self.clock()
        with self.state() as state:
            if state.get('circuit'):raise Paused('1C circuit open')
            values=[t for t in state.get(key,[]) if 0<=now-t<window]
            if any(t>now for t in state.get(key,[])):
                state['circuit']='clock_moved_backwards';raise Paused('1C clock changed; review required')
            if len(values)>=limit:
                state['circuit']=key+'_budget';state['tripped_at']=now
                raise Paused('1C budget exhausted')
            state[key]=values+[now]
    @contextmanager
    def session(self):
        self.check()
        with (self.root/'session.lock').open('a') as lock:
            os.chmod(lock.name,0o600)
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise Paused('Another 1C session is active') from None
            p=self.check();self.reserve('sessions',86400,p['sessions_per_day'])
            self.started=self.clock()
            yield self
    def before_task(self,mode):
        p=self.check()
        if mode=='apply' and p.get('writes_enabled') is not True:raise Paused('1C writes paused')
        with self.state() as state:last=state.get('last_task')
        if last is not None:self.sleep(max(0,p['min_task_interval']-(self.clock()-last)))
        p=self.check();self.reserve('tasks',3600,p['tasks_per_hour'])
        if mode=='apply':self.reserve('writes',86400,p['writes_per_day'])
        with self.state() as state:state['last_task']=self.clock()
    def task_finished(self):
        with self.state() as state:state['last_task']=self.clock()
    def before_request(self,identity):
        if getattr(self,'client_alive',None) is not None and not self.client_alive():self.trip('client_disconnected')
        p=self.check()
        if self.clock()-self.started>=p['session_seconds']:self.trip('session_expired')
        if len(self.inflight)>=p['max_inflight']:self.trip('concurrency_budget')
        if self.session_requests>=p['requests_per_session']:self.trip('session_request_budget')
        with self.state() as state:last=state.get('last_request')
        if last is not None:self.sleep(max(0,p['min_request_interval']-(self.clock()-last)))
        p=self.check();self.reserve('requests',86400,p['requests_per_day'])
        with self.state() as state:
            recent=sum(self.clock()-t<60 for t in state['requests'])
            if recent>p['requests_per_minute']:
                state['circuit']='minute_request_budget';raise Paused('1C minute request budget exhausted')
            state['last_request']=self.clock()
        self.inflight.add(identity);self.session_requests+=1
    def finished(self,identity):self.inflight.discard(identity)
    def response(self,status):
        if status>=400 and (status!=402 or getattr(self,'authenticated',False)):self.trip('http_'+str(status))
