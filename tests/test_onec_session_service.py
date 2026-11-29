import sys,unittest,tempfile
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from onec_session_service import execute,validate,close_read_card
from onec_load_control import Paused
class SessionService(unittest.TestCase):
 def test_two_couriers_reuse_same_page_without_browser_launch_or_login(self):
  page=Mock();governor=Mock();governor.trip.side_effect=Paused('stopped')
  with tempfile.TemporaryDirectory() as folder,patch('onec_courier_card.inspect',return_value={'card_opened':True}) as inspect,patch('matryoshka_pools.save_read') as save,patch('onec_session_service.close_read_card') as close,patch('onec_browser.check_login') as login:
   for identity in ('123','456'):
    execute(page,Path(folder),{'kind':'pool','shop':8889,'courier_id':identity,'name':'Test Courier'},governor)
   self.assertEqual(inspect.call_count,2)
   self.assertTrue(all(call.args[0] is page for call in inspect.call_args_list))
   self.assertEqual(save.call_count,2);self.assertEqual(close.call_count,2);login.assert_not_called()
 def test_invalid_modes_and_nonunique_identity_inputs_never_reach_ui(self):
  for value in ({'kind':'legacy'},{'kind':'attendance','case_id':'a'*24,'mode':'retry'},{'kind':'pool','shop':8889,'courier_id':'bad','name':'Test Courier'}):
   with self.assertRaises(ValueError):validate(value)
 def test_failed_lookup_breaks_before_any_save_or_another_courier(self):
  page=Mock();governor=Mock();governor.trip.side_effect=Paused('failed')
  with patch('onec_courier_card.inspect',return_value={'card_opened':False}),patch('matryoshka_pools.save_read') as save:
   with self.assertRaises(Paused):execute(page,Path('/tmp'),{'kind':'pool','shop':8889,'courier_id':'123','name':'Test Courier'},governor)
   save.assert_not_called()
 def test_close_after_read_uses_escape_not_save_and_verifies_grid(self):
  page=Mock()
  with patch('onec_limit_test.card',return_value=('form1_',5,'10')):
   close_read_card(page,'123','Test Courier')
  page.keyboard.press.assert_called_once_with('Escape')
  self.assertEqual(page.locator.call_count,2)
 def test_paused_client_does_not_connect_or_launch_browser(self):
  from onec_session_client import request
  with patch('onec_session_client.policy',side_effect=Paused('stopped')),patch('onec_session_client.socket.socket') as connection:
   with self.assertRaises(Paused):request({'kind':'pool','shop':8889,'courier_id':'123','name':'Test Courier'})
   connection.assert_not_called()
 def test_legacy_cli_is_denied_before_vpn_and_browser(self):
  import probe_powerbi_vpn as probe
  args=['probe_powerbi_vpn.py','--address','10.210.254.19','--onec-login','--onec-courier-shop','8889','--onec-courier-name','Test Courier','--onec-pool-id','123']
  with patch('sys.argv',args),patch('probe_powerbi_vpn.os.geteuid',return_value=0),patch('onec_session_client.request',side_effect=Paused('stopped')),patch('probe_powerbi_vpn.candidate') as vpn,patch('onec_browser.check_login') as browser:
   self.assertEqual(probe.main(),75);vpn.assert_not_called();browser.assert_not_called()
 def test_pool_cache_requires_recent_verified_nonfuture_values(self):
  from datetime import datetime
  from matryoshka_pools import fresh_pool
  now=datetime.fromisoformat('2026-11-29T12:00:00+03:00')
  self.assertTrue(fresh_pool({'verified':True,'limit':5,'observed_at':'2026-11-29T11:59:30+03:00'},now,60))
  for row in ({'verified':True,'limit':5,'observed_at':'2026-11-29T12:01:00+03:00'}, {'verified':True,'limit':5,'observed_at':'2026-11-29T11:00:00+03:00'},{'verified':False,'limit':5,'observed_at':'2026-11-29T11:59:30+03:00'}):
   self.assertFalse(fresh_pool(row,now,60))
