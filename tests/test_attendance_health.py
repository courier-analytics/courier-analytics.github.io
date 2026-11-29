import sys,tempfile,unittest,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from diagnose_attendance_health import coverage,journal_summary
from attendance_review import review_rows
from attendance_cases import connect,ingest
class HealthReport(unittest.TestCase):
 def test_coverage_separates_missing_pending_and_already_handled_cards(self):
  day='2026-11-28'
  slot={'date':day,'slot_id':1,'slot_type':'limited','scope_kind':'shopno','scope_id':8353,'time_from':'08:00','time_to':'18:00',
        'couriers':[{'courier_id':str(i),'name':'PRIVATE COURIER','shift_status':'Опоздал','shift_start':day+'T08:16:00+03:00'} for i in (101,102,103)]}
  observations={'shops':[{'shop_id':8353,'slots':[slot]}]}
  config={'chat_id':-100111,'attendance_8353_enabled':True,'shop_routes':{'8353':-1004365044892},'member_approval_shops':[8353]}
  with tempfile.TemporaryDirectory() as folder:
   with connect(Path(folder)/'cases.db') as db:
    rows=review_rows(observations,day);ingest(db,rows[:2],[])
    for row,state,mid in zip(rows,('pending_review','applied'),(78,79)):
     db.execute('UPDATE cases SET state=?,message_id=?,message_chat_id=? WHERE id=?',(state,mid,-1004365044892,row['event_id'][:24]))
    db.commit();report=coverage(observations,day,db,config)
  self.assertEqual(report['eligible_case_states'],{'pending_review':1,'applied':1,'missing_case':1})
  self.assertTrue(report['cases'][0]['buttons_expected'])
  self.assertFalse(report['cases'][1]['buttons_expected'])
  self.assertEqual(report['cases'][0]['message_link'],'https://t.me/c/4365044892/78')
  self.assertTrue(report['cases'][0]['group_members_allowed_by_route'])
  self.assertNotIn('PRIVATE',json.dumps(report))
 def test_journal_summary_returns_counts_without_raw_data(self):
  text='SECRET NAME\nTelegram HTTP 409\nBackground evidence refresh finished; exit: 0\n1C read deferred: busy'
  report=journal_summary(text)
  self.assertEqual(report['telegram_conflict'],1);self.assertEqual(report['source_ok'],1)
  self.assertNotIn('SECRET',json.dumps(report))
