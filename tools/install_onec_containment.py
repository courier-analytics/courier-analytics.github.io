"""Offline containment install. Stops 1C clients; never enables network access."""
import json,os,signal,sqlite3,subprocess,time
from pathlib import Path
from prepare_openvpn import private_write
from onec_load_control import POLICY,ROOT
REPO=Path('/opt/courier-analytics/dashboard-code')
UNITS=('courier-attendance-bot.service','courier-onec-roster.timer','courier-onec-roster.service','courier-matryoshka-pools.timer','courier-matryoshka-pools.service','courier-onec-session.service')


def pause_config(previous=None):
    return {**(previous or {}),'enabled':False,'writes_enabled':False}


def installed_policy(previous=None):
    value=pause_config(previous)
    for key in ('approved_by_owner','approval_reference','expires_at','requests_per_minute','requests_per_day','requests_per_session','sessions_per_day','tasks_per_hour','max_inflight','session_seconds','min_request_interval','min_task_interval','pool_cache_seconds','writes_per_day'):
        value.setdefault(key,None)
    return value


def matching_processes(proc=Path('/proc')):
    found=[]
    for directory in proc.iterdir():
        if not directory.name.isdigit():continue
        try:
            args=[part.decode(errors='replace') for part in (directory/'cmdline').read_bytes().split(b'\0') if part]
            cwd=(directory/'cwd').resolve()
            scripts=[part for part in args if Path(part).name in ('probe_powerbi_vpn.py','onec_browser.py','onec_session_service.py')]
            local=any(str(REPO) in part for part in scripts) or cwd==REPO
            onec=any(arg.startswith('--onec-') for arg in args) or any(Path(arg).name in ('onec_browser.py','onec_session_service.py') for arg in scripts)
            if scripts and local and onec:found.append(int(directory.name))
        except (OSError,ValueError):continue
    return found


def main():
    if os.geteuid()!=0:raise SystemExit('Run as root')
    os.umask(0o077);ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
    old=json.loads(POLICY.read_text()) if POLICY.exists() else {}
    if POLICY.exists():private_write(ROOT/('policy-before-pause-'+str(time.time_ns())+'.json'),json.dumps(old))
    POLICY.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    private_write(POLICY,json.dumps(installed_policy(old),indent=2))
    # Future probes fail before opening a VPN or browser. Also stop already
    # running old processes, which did not import the new request governor.
    for unit in UNITS:
        for operation,timeout in (('stop',90),('disable',15)):
            try:subprocess.run(['systemctl',operation,unit],capture_output=True,timeout=timeout)
            except subprocess.TimeoutExpired:pass  # Continue containment and inspect processes below.
        if unit.endswith('.service') and unit!='courier-onec-session.service':
            directory=Path('/etc/systemd/system')/(unit+'.d');directory.mkdir(parents=True,exist_ok=True)
            (directory/'onec-containment.conf').write_text('[Unit]\nConditionPathExists=/etc/courier-onec/legacy-start-approved\n')
    # The installer never creates this opt-in marker and removes a stale one.
    (POLICY.parent/'legacy-start-approved').unlink(missing_ok=True)
    roots=set(matching_processes());targets=set(roots)
    parents={}
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():continue
        try:parents[int(entry.name)]=int((entry/'stat').read_text().rsplit(')',1)[1].split()[1])
        except (OSError,ValueError,IndexError):continue
    while True:
        children={pid for pid,parent in parents.items() if parent in targets}
        expanded=targets|children
        if expanded==targets:break
        targets=expanded
    for pid in targets:
        try:os.kill(pid,signal.SIGTERM)
        except ProcessLookupError:pass
    deadline=time.monotonic()+10
    while any(Path('/proc',str(pid)).exists() for pid in targets) and time.monotonic()<deadline:time.sleep(.2)
    remaining=sorted(set(matching_processes())|{pid for pid in targets if Path('/proc',str(pid)).exists()})
    # Report leftovers instead of claiming that killing only a Python parent
    # necessarily stopped its browser and driver descendants.
    dbpath=Path('/opt/courier-analytics/private/attendance-bot/cases.sqlite3')
    applying=[]
    if dbpath.exists():
        with sqlite3.connect('file:'+str(dbpath)+'?mode=ro',uri=True) as db:
            applying=[row[0] for row in db.execute("SELECT id FROM cases WHERE state IN ('applying','uncertain')")]
    unit=Path('/etc/systemd/system/courier-onec-session.service')
    unit.write_text('[Unit]\nDescription=Single governed 1C session (manual approved pilot only)\nAfter=courier-corporate-vpn.service\nPartOf=courier-attendance-bot.service\n[Service]\nType=simple\nUMask=0077\nWorkingDirectory=/opt/courier-analytics/dashboard-code\nExecStart=/opt/courier-analytics/onec-venv/bin/python -u tools/onec_session_service.py\nRestart=no\nKillMode=control-group\nTimeoutStopSec=15\n')
    subprocess.run(['systemctl','daemon-reload'],check=True,timeout=15)
    states={}
    for name in UNITS:
        try:
            result=subprocess.run(['systemctl','is-active',name],capture_output=True,text=True,timeout=10)
            states[name]=result.stdout.strip()
        except subprocess.TimeoutExpired:states[name]='inspection_failed'
    print(json.dumps({'policy_enabled':False,'writes_enabled':False,'units':states,'remaining_1c_client_pids':remaining,
                      'interrupted_or_uncertain_case_ids':applying,
                      'note':'No 1C/VPN/browser requests issued. No services started. Limits and case states unchanged. Existing uncertain saves require manual verification.'},indent=2))
    if remaining or any(value in ('active','activating','deactivating','inspection_failed') for value in states.values()):raise SystemExit('Containment incomplete; inspect remaining local processes/services')

if __name__=='__main__':main()
