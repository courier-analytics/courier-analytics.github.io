"""Re-read uncertain case limits; never edit 1C or resolve/retry an attendance write."""
import argparse
from datetime import date,datetime
import fcntl
import json
import re
import shutil
from pathlib import Path
import sqlite3
import subprocess
import time
from attendance_review import TZ
from onec_accounts import pool_account,SECONDARY_LOCK
from prepare_openvpn import private_write
ROOT=Path('/opt/courier-analytics/private')


def comparison(current,before,target):
    if current==target:return 'matches_target_but_write_attribution_not_proven'
    if current==before:return 'matches_previous_limit_no_retry_authorized'
    return 'different_limit_requires_review'


def wait_for_account(lock,seconds):
    deadline=time.monotonic()+seconds;announced=False
    while True:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);return True
        except BlockingIOError:
            remaining=deadline-time.monotonic()
            if remaining<=0:return False
            if not announced:
                print('Secondary account queued; waiting for current read to finish',flush=True)
                announced=True
            time.sleep(min(1,remaining))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--date',help='Case date YYYY-MM-DD; reads show current 1C values, not historical values')
    parser.add_argument('--wait',type=int,default=0,help='Wait 0..600 seconds for secondary account without interrupting its owner')
    parser.add_argument('--state',choices=('uncertain','held'),default='uncertain')
    parser.add_argument('--limit',type=int,default=6,choices=range(1,11))
    args=parser.parse_args()
    if not 0<=args.wait<=600:raise SystemExit('Wait must be between 0 and 600 seconds')
    if pool_account()[0]!='secondary':raise SystemExit('Verified secondary account required; no reads started')
    selected=date.fromisoformat(args.date) if args.date else datetime.now(TZ).date()
    if not date(2026,11,22)<=selected<=datetime.now(TZ).date():raise ValueError('Case date outside attendance window')
    day=selected.isoformat()
    with sqlite3.connect('file:'+str(ROOT/'attendance-bot/cases.sqlite3')+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        rows=[dict(row) for row in db.execute("SELECT id,payload,current_limit,target_limit FROM cases WHERE state=? AND (?='uncertain' OR last_read_error='courier_id_not_found') ORDER BY rowid",(args.state,args.state)) if json.loads(row['payload']).get('date')==day][:args.limit]
    folder=ROOT/'attendance-limit-checks'/datetime.now(TZ).strftime('%Y%m%dT%H%M%S%f')
    folder.mkdir(mode=0o700,parents=True)
    report={'date':day,'selected_state':args.state,'cases':[],'writes_performed':False,'case_states_changed':False}
    with SECONDARY_LOCK.open('a') as lock:
        if not wait_for_account(lock,args.wait):raise SystemExit('Secondary account still busy; no checks started; no running task interrupted')
        for case in rows:
            p=json.loads(case['payload']);identity=p['courier_id']
            if not isinstance(identity,str) or not identity.isdigit() or p['shop_id'] not in (7745,8889,9107,8353):raise ValueError('Invalid case identity')
            start=time.time()
            output={'case_date':p['date'],'courier_id':identity,'shop':p['shop_id'],'previous_limit':case['current_limit'],'target_limit':case['target_limit'],'verified_read':False}
            command=['/opt/courier-analytics/onec-venv/bin/python','/opt/courier-analytics/dashboard-code/tools/probe_powerbi_vpn.py','--address','10.210.254.19','--onec-account','secondary','--onec-login','--onec-courier-shop',str(p['shop_id']),'--onec-courier-name',p['name'],'--onec-pool-id',identity]
            try:
                result=subprocess.run(command,capture_output=True,text=True,timeout=300)
                private_write(folder/(case['id']+'.log'),result.stdout+'\n'+result.stderr)
                study=ROOT/'onec-secondary/onec-courier-study-status.json'
                if study.exists() and study.stat().st_mtime>=start:
                    details=json.loads(study.read_text())
                    stage=details.get('stage_failed') or details.get('stage')
                    if isinstance(stage,str) and re.fullmatch('[a-z_]{1,60}',stage):output['search_stage']=stage
                    reason=details.get('search_failure')
                    if reason in ('courier_id_not_found','courier_id_not_unique','courier_name_id_mismatch','courier_search_unstable'):output['search_failure']=reason
                    private_write(folder/(case['id']+'-study.json'),json.dumps(details,ensure_ascii=False))
                    archive=study.with_name('onec-courier-study.zip')
                    if archive.exists() and archive.stat().st_mtime>=start:shutil.copy2(archive,folder/(case['id']+'-study.zip'))

                cache=json.loads((ROOT/'matryoshka-pools.json').read_text()).get(identity,{})
                observed=datetime.fromisoformat(cache['observed_at']).timestamp() if cache.get('observed_at') else 0
                if result.returncode==0 and cache.get('verified') is True and type(cache.get('limit')) is int and start<=observed<=time.time()+120:
                    output.update(verified_read=True,current_limit=cache['limit'],comparison=comparison(cache['limit'],case['current_limit'],case['target_limit']) if args.state=='uncertain' else 'held_case_read_verified_no_action')
                else:output['reason']='read_not_confirmed'
            except (OSError,ValueError,subprocess.TimeoutExpired):output['reason']='read_failed_details_private'
            output['elapsed_seconds']=round(time.time()-start,2)
            report['cases'].append(output)
            private_write(folder/'report.json',json.dumps(report,ensure_ascii=False,indent=2))
            print(args.state.upper()+' LIMIT CHECK:',json.dumps(output,ensure_ascii=False),flush=True)
    print('Read-only checks finished. Case states and ledger unchanged; no limit decreases performed.',flush=True)


if __name__=='__main__':main()
