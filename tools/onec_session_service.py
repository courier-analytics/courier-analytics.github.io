"""Single governed 1C browser. No reconnection, startup probing or write replay."""
import json,os,re,select,signal,socket,sqlite3,struct,time
from pathlib import Path
from onec_load_control import Governor,Paused,policy
SOCKET=Path('/run/courier-onec/session.sock')
PRIVATE=Path('/opt/courier-analytics/private/onec-session')


def validate(request):
    if not isinstance(request,dict):raise ValueError('Invalid session request')
    kind=request.get('kind')
    if kind=='attendance':
        if not isinstance(request.get('case_id'),str) or not re.fullmatch('[0-9a-f]{24}',request['case_id']) or request.get('mode') not in ('read','apply'):raise ValueError('Invalid attendance task')
    elif kind=='pool':
        if request.get('shop') not in (7745,8889,9107,8353) or not isinstance(request.get('courier_id'),str) or not re.fullmatch('[0-9]{1,20}',request['courier_id']):raise ValueError('Invalid pool task')
        name=request.get('name')
        if not isinstance(name,str) or not 2<=len(name.split()) or len(name)>150 or any(ord(c)<32 for c in name):raise ValueError('Invalid courier name')
    else:raise ValueError('Legacy task unsupported; no isolated browser fallback')
    return request


def close_read_card(page,identity,name):
    from onec_limit_test import card
    prefix,_,_=card(page,identity,name)
    page.keyboard.press('Escape')
    page.locator('[id="'+prefix+'Идентификатор_i0"]').wait_for(state='hidden',timeout=5000)
    page.locator('[id="grid_form0_Список"]').wait_for(state='visible',timeout=5000)


def execute(page,folder,request,governor):
    validate(request)
    if request['kind']=='attendance':
        from onec_approved_measure import load_task,execute as approved
        case=load_task(request['case_id'],request['mode']);p=case['payload']
        mode=request['mode'];identity=p['courier_id'];name=p['name'];shop=p['shop_id']
    else:mode='pool';identity=request['courier_id'];name=request['name'];shop=request['shop']
    governor.before_task(mode)
    from onec_courier_card import inspect
    study=inspect(page,folder,shop,name,expected_id=identity)
    if not study.get('card_opened'):governor.trip('card_lookup_failed')
    if request['kind']=='attendance':
        result=approved(page,folder,request['case_id'],mode,study)
        if mode=='apply' and not result.get('verified'):governor.trip('write_needs_manual_review')
    else:
        from matryoshka_pools import save_read
        save_read(page,identity,name);result={'read':True}
    close_read_card(page,identity,name)
    return result


def mark_interrupted(request):
    if not request or request.get('kind')!='attendance':return
    from attendance_cases import connect
    with connect() as db:
        db.execute("UPDATE cases SET state='uncertain',result='Worker interrupted; verify manually',notified=0 WHERE id=? AND state='applying'",(request['case_id'],));db.commit()


def serve(page,folder,governor,server):
    while True:
        governor.check()
        if governor.clock()-governor.started>=governor.check()['session_seconds']:governor.trip('session_expired')
        if not select.select([server],[],[],0)[0]:
            # Dispatch browser events during idle time too; background requests
            # consume exactly the same durable HTTP budget as foreground tasks.
            page.wait_for_timeout(250);continue
        client,_=server.accept();request=None
        with client:
            client.settimeout(2)
            try:
                if struct.unpack('3i',client.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]!=os.geteuid():raise ValueError('Unexpected local peer')
                data=b''
                while b'\n' not in data and len(data)<=4096:
                    chunk=client.recv(4097-len(data))
                    if not chunk:raise ValueError('Client disconnected')
                    data+=chunk
                if len(data)>4096 or not data.endswith(b'\n'):raise ValueError('Invalid request frame')
                request=validate(json.loads(data))
                def client_alive():
                    try:return client.recv(1,socket.MSG_PEEK|socket.MSG_DONTWAIT)!=b''
                    except BlockingIOError:return True
                    except OSError:return False
                governor.client_alive=client_alive
                result=execute(page,folder,request,governor)
                governor.task_finished()
                client.sendall(json.dumps({'ok':True,'result':result}).encode()+b'\n')
                governor.client_alive=None
            except BaseException as error:
                mark_interrupted(request)
                try:client.sendall(json.dumps({'ok':False,'error':type(error).__name__}).encode()+b'\n')
                except OSError:pass
                # Any uncertain task ends the session and latches a manual reset.
                if isinstance(error,(SystemExit,KeyboardInterrupt)):raise
                governor.trip('task_failed')


def main():
    if os.geteuid()!=0:raise SystemExit('Run as root')
    os.umask(0o077);governor=Governor()
    # Admission precedes socket creation, browser launch and every network call.
    with governor.session():
        from onec_browser import check_login
        from powerbi_access import corporate_interface
        if corporate_interface('10.210.254.19')!='tun42':raise Paused('Managed VPN route required; no temporary tunnel')
        SOCKET.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        if SOCKET.exists():SOCKET.unlink()
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(str(SOCKET));SOCKET.chmod(0o600);server.listen(1)
            def stop(*args):raise SystemExit(0)
            signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
            try:
                success=check_login('10.210.254.19',private=PRIVATE,session_handler=lambda page,folder:serve(page,folder,governor,server),governor=governor)
                if not success:governor.trip('login_failed')
            finally:SOCKET.unlink(missing_ok=True)

if __name__=='__main__':
    try:main()
    except (Exception,) as error:
        print('1C session stopped:',type(error).__name__,flush=True)
        raise SystemExit(78)
