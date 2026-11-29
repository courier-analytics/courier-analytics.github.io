"""Prepare three daily tables offline, then explicitly deliver to the selected chat."""
import argparse,csv,hashlib,json,os,sqlite3,subprocess,sys,time
from datetime import datetime,timedelta
from pathlib import Path
from urllib.parse import urlsplit
from services_daily import ROOT,SHOPS,METRICS,TZ,dates
from services_daily_render import render
from prepare_openvpn import private_write


def render_all(folder):
    from playwright.sync_api import sync_playwright
    payload=json.loads((folder/'source.json').read_text())
    if {r['shop'] for r in payload['reports']}!=set(SHOPS):raise ValueError('All three DS required')
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=['--no-sandbox'])
        try:
            for shop in SHOPS:
                content=render(payload,shop)
                private_write(folder/('ds-'+str(shop)+'.html'),content)
                page=browser.new_page(viewport={'width':1200,'height':1000},device_scale_factor=1,service_workers='block')
                page.route('**/*',lambda route:route.abort())
                page.set_content(content,wait_until='load')
                target=folder/('ds-'+str(shop)+'.png');page.screenshot(path=str(target),full_page=True);target.chmod(0o600);page.close()
                rows=next(r['rows'] for r in payload['reports'] if r['shop']==shop)
                with (folder/('ds-'+str(shop)+'.csv')).open('w',encoding='utf-8-sig',newline='') as stream:
                    writer=csv.writer(stream);writer.writerow(['Дата','Доставлено','Курьеров','Сборка, %','Общая просрочка, %','C2E, мин'])
                    for row in rows:writer.writerow([row['date']]+[('' if row[k] is None else row[k]*100 if k.startswith('share_') else row[k]) for k in METRICS])
                print('Daily report rendered: DS '+str(shop),flush=True)
        finally:browser.close()


def deliver(folder,link,replace=False):
    from late_bot_group import chat_from_link,api,load_token
    from send_services_photo import send
    chat=chat_from_link(link);token=load_token();verified=api(token,'getChat',{'chat_id':chat})
    if verified.get('id')!=chat or verified.get('type') not in ('group','supergroup'):raise ValueError('Report recipient not verified')
    parts=urlsplit(link).path.strip('/').split('/')
    thread=int(parts[2]) if len(parts)==4 and verified.get('is_forum') is True else None
    payload=json.loads((folder/'source.json').read_text())
    with sqlite3.connect(ROOT/'delivery.sqlite3') as db:
        db.execute('CREATE TABLE IF NOT EXISTS deliveries(id TEXT PRIMARY KEY,state TEXT,message_id INTEGER)')
        if 'content_hash' not in {r[1] for r in db.execute('PRAGMA table_info(deliveries)')}:db.execute('ALTER TABLE deliveries ADD COLUMN content_hash TEXT')
        db.commit()
        for shop in SHOPS:
            photo=folder/('ds-'+str(shop)+'.png')
            if not photo.exists():raise ValueError('Report image missing')
        for shop in SHOPS:
            identity=hashlib.sha256(json.dumps([payload['from'],payload['to_exclusive'],shop,chat,thread]).encode()).hexdigest()
            digest=hashlib.sha256((folder/('ds-'+str(shop)+'.png')).read_bytes()).hexdigest()
            db.execute('BEGIN IMMEDIATE');previous=db.execute('SELECT state,message_id,content_hash FROM deliveries WHERE id=?',(identity,)).fetchone()
            message_id=None
            if previous:
                if previous[0]!='sent':
                    db.rollback();raise RuntimeError('Prior delivery unknown; inspect target group before any resend')
                if not replace or previous[2]==digest:
                    db.rollback();print('Report already sent: DS '+str(shop),flush=True);continue
                message_id=previous[1]
                if type(message_id) is not int or message_id<1:
                    db.rollback();raise ValueError('Original message not verified')
                db.execute("UPDATE deliveries SET state='updating' WHERE id=?",(identity,))
            else:
                if replace:
                    db.rollback();raise ValueError('No original report to replace; no duplicate sent')
                db.execute('INSERT INTO deliveries(id,state) VALUES(?,?)',(identity,'sending'))
            db.commit()
            first=datetime.fromisoformat(payload['from']).strftime('%d.%m.%Y')
            last=(datetime.fromisoformat(payload['to_exclusive'])-timedelta(days=1)).strftime('%d.%m.%Y')
            try:
                result=send(folder/('ds-'+str(shop)+'.png'),message_id=message_id,chat_id=chat,caption='ДС '+str(shop)+' · '+first+'–'+last+'\nПо дням · Курьеры + Такси · полные сутки МСК',thread_id=thread)
                if message_id is not None and result['message_id']!=message_id:raise RuntimeError('Replacement identity mismatch')
                db.execute("UPDATE deliveries SET state='sent',message_id=?,content_hash=? WHERE id=?",(result['message_id'],digest,identity));db.commit()
            except Exception:
                db.execute("UPDATE deliveries SET state='uncertain' WHERE id=?",(identity,));db.commit();raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--from',dest='first');parser.add_argument('--to-exclusive',dest='end')
    parser.add_argument('--send',action='store_true');parser.add_argument('--chat-link')
    parser.add_argument('--replace',action='store_true',help='Replace confirmed existing report images; never send duplicates')
    parser.add_argument('--saved-source',action='store_true');parser.add_argument('--render-only',action='store_true')
    args=parser.parse_args();os.umask(0o077)
    today=datetime.now(TZ).date();first=args.first or (today-timedelta(days=21)).isoformat();end=args.end or today.isoformat()
    dates(first,end);folder=ROOT/(first+'_'+end)
    if args.send and not args.chat_link:raise ValueError('Explicit report destination required')
    if args.render_only:render_all(folder);return
    if not args.saved_source:
        started=time.time()
        subprocess.run([sys.executable,str(Path(__file__).with_name('probe_superset_vpn.py')),'--check-login','--services-daily',first,end],check=True,timeout=450)
        if not (folder/'source.json').exists() or (folder/'source.json').stat().st_mtime<started:raise ValueError('Fresh report source not confirmed')
    subprocess.run(['/opt/courier-analytics/onec-venv/bin/python',str(Path(__file__).resolve()),'--from',first,'--to-exclusive',end,'--render-only'],check=True,timeout=120)
    print('Prepared three separate reports. 1C and bot receiver were not started.',flush=True)
    if args.send:deliver(folder,args.chat_link,args.replace)

if __name__=='__main__':
    try:main()
    except Exception as error:
        print('Daily reports stopped; no automatic retry. Error category: '+type(error).__name__,flush=True)
        raise SystemExit(1)
