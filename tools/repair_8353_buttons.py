"""Restore inline controls only on current pending DS8353 cards; never send or approve."""
import json,re,sqlite3
from pathlib import Path
from datetime import datetime
from attendance_review import TZ
from attendance_cases import get,case_target,DB
from attendance_bot import buttons
from attendance_routes import case_config
from attendance_shop_policy import enabled
from late_bot_group import api,load_token,TelegramAPIError
CHAT=-1004365044892


def eligible(case,config,day):
    if not enabled(config,8353) or case['payload']['shop_id']!=8353 or case['payload']['date']!=day or case['state']!='pending_review':return False
    if case_config(config,case)['chat_id']!=CHAT or not case.get('message_id') or not case.get('observed'):return False
    if not re.fullmatch('[0-9a-f]{24}',case['id']) or not re.fullmatch('[0-9a-f]{8}',case['nonce']):return False
    return case.get('target_limit') is not None and case_target(case)==case['target_limit']


def repair(db,config,token,day,request=api):
    results=[]
    for record in db.execute("SELECT id FROM cases WHERE state='pending_review'").fetchall():
        case=get(db,record['id'])
        try:
            if not eligible(case,config,day):continue
            markup=buttons(case)
            result=request(token,'editMessageReplyMarkup',{'chat_id':CHAT,'message_id':case['message_id'],'reply_markup':markup})
            current=get(db,case['id'])
            same=current['state']=='pending_review' and all(current.get(k)==case.get(k) for k in ('nonce','message_id','message_chat_id','current_limit','target_limit'))
            if not same:
                request(token,'editMessageReplyMarkup',{'chat_id':CHAT,'message_id':case['message_id'],'reply_markup':{'inline_keyboard':[]}})
                status='state_changed_buttons_removed'
            else:
                status='buttons_confirmed' if isinstance(result,dict) and result.get('reply_markup')==markup else 'edit_not_confirmed'
        except TelegramAPIError as error:
            status='buttons_already_present' if error.reason=='not_modified' else (error.reason or 'telegram_edit_rejected')
        except (RuntimeError,ValueError,KeyError,TypeError):status='edit_unconfirmed'
        results.append({'message_link':'https://t.me/c/4365044892/'+str(case['message_id']),'status':status})
    return results


def main():
    config=json.loads(Path('/etc/superset-telegram/late-group.json').read_text());token=load_token()
    bot=api(token,'getMe');member=api(token,'getChatMember',{'chat_id':CHAT,'user_id':bot['id']})
    if bot.get('id')!=config.get('bot_id') or member.get('status') not in ('administrator','creator'):raise ValueError('Bot/group authority not verified')
    with sqlite3.connect('file:'+str(DB)+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        result=repair(db,config,token,datetime.now(TZ).date().isoformat())
    print(json.dumps({'cards':result,'note':'Only existing pending-card buttons edited. No new messages, decisions, case-state changes or 1C writes.'},ensure_ascii=False,indent=2))

if __name__=='__main__':main()
