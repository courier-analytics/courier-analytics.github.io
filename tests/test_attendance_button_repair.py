import sys,tempfile,json,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from attendance_cases import connect
from repair_8353_buttons import repair,CHAT
class ButtonRepair(unittest.TestCase):
 def test_only_current_pending_cards_get_buttons_and_no_case_is_approved(self):
  from unittest.mock import Mock
  with tempfile.TemporaryDirectory() as folder:
   with connect(Path(folder)/'cases.db') as db:
    for i,state,day in [(1,'pending_review','2026-11-29'),(2,'skipped','2026-11-29'),(3,'pending_review','2026-11-28')]:
     payload={'shop_id':8353,'date':day,'late_seconds':4000,'proposed_measure':{'operation':'set','value':1}}
     db.execute('INSERT INTO cases(id,event,payload,state,current_limit,target_limit,observed,message_id,message_chat_id,nonce) VALUES(?,?,?,?,?,?,?,?,?,?)',(str(i)*24,str(i)*24,json.dumps(payload),state,5,1,100,i,CHAT,'12345678'))
    db.commit()
    config={'attendance_8353_enabled':True,'chat_id':CHAT,'shop_routes':{'8353':CHAT},'member_approval_shops':[8353]}
    api=Mock(side_effect=lambda token,method,payload:{'reply_markup':payload['reply_markup']})
    result=repair(db,config,'fixture','2026-11-29',api)
    self.assertEqual(result[0]['status'],'buttons_confirmed');self.assertEqual(api.call_count,1)
    self.assertEqual(api.call_args.args[1],'editMessageReplyMarkup')
    self.assertEqual(db.execute("SELECT count(*) FROM cases WHERE state='approved'").fetchone()[0],0)
    def concurrent(token,method,payload):
     db.execute("UPDATE cases SET state='approved' WHERE id=?",('1'*24,));db.commit()
     return {'reply_markup':payload['reply_markup']}
    api=Mock(side_effect=concurrent)
    result=repair(db,config,'fixture','2026-11-29',api)
    self.assertEqual(result[0]['status'],'state_changed_buttons_removed')
    self.assertEqual(api.call_args.args[2]['reply_markup'],{'inline_keyboard':[]})
