"""Read-only overnight health and DS8353 coverage; no sends, edits or update consumption."""
import json,sqlite3,subprocess
from collections import Counter
from datetime import datetime,timedelta
from pathlib import Path
from attendance_review import TZ,review_rows
from attendance_cases import get
from attendance_routes import case_config
from attendance_shop_policy import enabled
from diagnose_attendance_reads import inspect,ROOT,SAFE_REASONS


def journal_summary(text):
    signals={'source_ok':'Background evidence refresh finished; exit: 0',
             'source_failed':'Evidence refresh failed:', 'read_deferred':'1C read deferred:',
             'read_failed':'1C worker did not complete:', 'vpn_auth_failed':'Managed VPN authentication rejected',
             'stopped':'Attendance bot stopped:', 'source_timed_out':'Background evidence refresh timed out;',
             'started':'Attendance review bot started.', 'traceback':'Traceback (most recent call last)',
             'telegram_conflict':'Telegram HTTP 409', 'telegram_forbidden':'Telegram HTTP 403',
             'telegram_network_unknown':'Telegram request outcome unknown'}
    return {key:text.count(marker) for key,marker in signals.items()}


def coverage(observations,day,db,config):
    selected={'shops':[s for s in observations['shops'] if s['shop_id']==8353]}
    rows=review_rows(selected,day)
    counts=Counter();ids=set();statuses=Counter()
    for shop in selected['shops']:
        for slot in shop['slots']:
            for person in slot['couriers']:
                ids.add(person['courier_id']);statuses[person.get('shift_status','unknown')]+=1
    expected=[]
    for row in rows:
        identity=row['event_id'][:24]
        found=db.execute('SELECT id FROM cases WHERE id=?',(identity,)).fetchone()
        if found:
            case=get(db,identity);state=case['state'];route=case_config(config,case)
            message_id=case.get('message_id');chat=route['chat_id']
            link='https://t.me/c/'+str(abs(chat))[3:]+'/'+str(message_id) if message_id and str(chat).startswith('-100') else None
            expected.append({'courier_id':row['courier_id'],'late_minutes':round(row['late_seconds']/60,2) if row.get('late_seconds') is not None else None,
                'state':state,'current_limit':case.get('current_limit'),'target_limit':case.get('target_limit'),
                'read_attempts':case.get('read_attempts'),'last_read_error':case.get('last_read_error') if case.get('last_read_error') in SAFE_REASONS else None,
                'message_link':link,'buttons_expected':state=='pending_review',
                'group_members_allowed_by_route':route.get('allow_group_members',False)})
        else:
            state='missing_case';expected.append({'courier_id':row['courier_id'],'state':state})
        counts[state]+=1
    return {'snapshot_unique_couriers':len(ids),'source_status_counts':dict(statuses),'eligible_cases':len(rows),
        'eligible_case_states':dict(counts),'cases':expected,
        'note':'Eligibility uses saved KPС snapshot and configured lateness rules. Pending review means buttons should be available on the original message; Telegram client rendering is not inspected.'}


def main():
    day=datetime.now(TZ).date().isoformat()
    config=json.loads(Path('/etc/superset-telegram/late-group.json').read_text())
    report={'observed_at':datetime.now(TZ).isoformat(),'ds8353_config':{
        'enabled':enabled(config,8353),'route':config.get('shop_routes',{}).get('8353'),
        'group_members_enabled':8353 in config.get('member_approval_shops',[])},
        'services':{},'days':{}}
    for unit in ('courier-attendance-bot.service','courier-corporate-vpn.service','courier-reliability-watch.service'):
        result=subprocess.run(['systemctl','show',unit,'-p','ActiveState','-p','SubState','-p','ExecMainStatus','-p','NRestarts','-p','ExecMainStartTimestamp'],capture_output=True,text=True,timeout=10)
        report['services'][unit]=dict(line.split('=',1) for line in result.stdout.splitlines() if '=' in line)
    result=subprocess.run(['journalctl','-u','courier-attendance-bot.service','-u','courier-corporate-vpn.service','--since','24 hours ago','-n','5000','--no-pager','-o','cat'],capture_output=True,text=True,timeout=20)
    report['journal_last_24h_max_5000_lines']={'available':result.returncode==0,'signals':journal_summary(result.stdout)}
    with sqlite3.connect('file:'+str(ROOT/'cases.sqlite3')+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        report['heartbeat']=dict(db.execute("SELECT key,value FROM meta WHERE key IN ('last_loop','last_source_success','last_source_error')"))
        for date in ((datetime.now(TZ).date()-timedelta(days=1)).isoformat(),day):
            inventory=inspect(day=date)
            snapshot=ROOT/'source'/date/'all-shops-observations.json'
            item={'states_by_shop':inventory['states_by_shop'],'cases':inventory['cases']}
            if snapshot.exists():
                item['snapshot_modified_at']=datetime.fromtimestamp(snapshot.stat().st_mtime,TZ).isoformat()
                try:item['ds8353_coverage']=coverage(json.loads(snapshot.read_text()),date,db,config)
                except (ValueError,KeyError,TypeError):item['coverage_error']='snapshot_format_or_scope_invalid'
            else:item['coverage_error']='snapshot_missing'
            report['days'][date]=item
    from late_bot_group import api,load_token
    try:
        token=load_token();bot=api(token,'getMe');chat_id=config.get('shop_routes',{}).get('8353')
        chat=api(token,'getChat',{'chat_id':chat_id});member=api(token,'getChatMember',{'chat_id':chat_id,'user_id':bot['id']})
        report['telegram_ds8353']={'chat_id_matches':chat.get('id')==chat_id,'chat_type':chat.get('type'),
                                  'bot_identity_matches':bot.get('id')==config.get('bot_id'),'bot_membership':member.get('status')}
    except (OSError,RuntimeError,ValueError,KeyError,TypeError):report['telegram_ds8353']={'check':'unavailable'}
    report['note']='Read-only. No limits, case states, Telegram messages or services changed. Log counts are signals, not unique failed cases. No tokens, names or raw logs included.'
    print(json.dumps(report,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
