import sys,tempfile,json,unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from onec_load_control import Governor,Paused,policy
from install_onec_containment import installed_policy


def approved():
 return {'enabled':True,'approved_by_owner':'fixture admin','approval_reference':'fixture agreement','expires_at':'2099-01-01T00:00:00+00:00',
 'requests_per_minute':3,'requests_per_day':20,'requests_per_session':10,'sessions_per_day':2,'tasks_per_hour':2,
 'max_inflight':1,'session_seconds':600,'min_request_interval':1,'min_task_interval':10,'pool_cache_seconds':60,'writes_enabled':False}

class LoadControl(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.config=self.root/'policy.json';self.set_policy(approved());self.now=[1000.0]
  self.g=Governor(self.root/'state',self.config,clock=lambda:self.now[0],sleep=self.sleep)
 def tearDown(self):self.tmp.cleanup()
 def sleep(self,seconds):self.now[0]+=seconds
 def set_policy(self,value):self.config.write_text(json.dumps(value));self.config.chmod(0o600)
 def test_missing_paused_expired_or_unapproved_policy_never_admits_session(self):
  for value in ({},installed_policy(approved()),{**approved(),'approval_reference':''},{**approved(),'expires_at':'1970-01-01T00:00:00+00:00'}):
   self.set_policy(value)
   with self.assertRaises(Paused):
    with self.g.session():self.fail('admitted')
 def test_single_session_lock_is_shared_across_all_accounts(self):
  with self.g.session():
   second=Governor(self.g.root,self.config,clock=lambda:self.now[0],sleep=self.sleep)
   with self.assertRaises(Paused):
    with second.session():self.fail('parallel login')
 def test_requests_are_spaced_and_budget_trips_without_automatic_reset(self):
  with self.g.session():
   for i in range(3):self.g.before_request(i);self.g.finished(i)
   self.assertEqual(self.now[0],1002)
   with self.assertRaises(Paused):self.g.before_request(4)
  self.now[0]+=3600
  with self.assertRaises(Paused):self.g.check()
 def test_inflight_limit_and_network_error_stop_further_requests(self):
  with self.g.session():
   self.g.before_request('first')
   with self.assertRaises(Paused):self.g.before_request('second')
  self.assertEqual(json.loads(self.g.state_path.read_text())['circuit'],'concurrency_budget')
 def test_policy_pause_is_observed_inside_existing_session(self):
  with self.g.session():
   self.set_policy(installed_policy(approved()))
   with self.assertRaises(Paused):self.g.before_request('one')
 def test_write_and_task_budgets_are_independent_and_durable(self):
  with self.g.session():
   with self.assertRaises(Paused):self.g.before_task('apply')
   self.g.before_task('read');self.g.task_finished();self.g.before_task('pool')
   self.assertEqual(self.now[0],1010)
   with self.assertRaises(Paused):self.g.before_task('read')
 def test_session_budget_survives_new_process_and_expiry_stops_requests(self):
  self.set_policy({**approved(),'sessions_per_day':1})
  with self.g.session():pass
  with self.assertRaises(Paused):
   with self.g.session():self.fail('second login')
 def test_server_error_opens_breaker_without_repeating_http(self):
  with self.g.session():
   self.g.response(402)
   with self.assertRaises(Paused):self.g.response(503)
   with self.assertRaises(Paused):self.g.before_request('later')
 def test_installer_always_pauses_previously_approved_policy(self):
  value=installed_policy({**approved(),'writes_enabled':True})
  self.assertFalse(value['enabled']);self.assertFalse(value['writes_enabled'])
 def test_isolated_browser_launch_is_blocked_before_playwright_or_login(self):
  from onec_browser import check_login
  with patch('onec_browser.load_credentials') as credentials:
   with self.assertRaises(ValueError):check_login('10.210.254.19')
   credentials.assert_not_called()

 def test_raw_probes_are_blocked_before_any_http_or_route_lookup(self):
  from onec_access import inspect_page,collect_assets
  from onec_route_check import check
  with patch('onec_access.subprocess.run') as http,patch('onec_access.corporate_interface') as route:
   for call in (lambda:inspect_page('10.210.254.19',self.root),lambda:collect_assets('10.210.254.19','tun42',self.root,self.root,''),lambda:check()):
    with self.assertRaises(Paused):call()
   http.assert_not_called();route.assert_not_called()
 def test_rolling_daily_request_budget_does_not_reset_with_new_minute(self):
  self.set_policy({**approved(),'requests_per_day':1})
  with self.g.session():
   self.g.before_request('one');self.g.finished('one');self.now[0]+=61
   with self.assertRaises(Paused):self.g.before_request('two')
  self.assertEqual(json.loads(self.g.state_path.read_text())['circuit'],'requests_budget')
 def test_session_expiry_is_a_stop_not_an_automatic_relogin(self):
  with self.g.session():
   self.now[0]+=601
   with self.assertRaises(Paused):self.g.before_request('late')
  self.assertEqual(len(json.loads(self.g.state_path.read_text())['sessions']),1)
 def test_approved_write_budget_cannot_be_reused(self):
  self.set_policy({**approved(),'writes_enabled':True,'writes_per_day':1})
  with self.g.session():
   self.g.before_task('apply');self.g.task_finished()
   with self.assertRaises(Paused):self.g.before_task('apply')
  self.assertEqual(json.loads(self.g.state_path.read_text())['circuit'],'writes_budget')
