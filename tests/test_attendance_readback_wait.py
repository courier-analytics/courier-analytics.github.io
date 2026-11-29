import sys,unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from onec_approved_measure import wait_for_persisted_limit
class Readback(unittest.TestCase):
 def test_waits_for_numeric_fields_and_two_stable_target_reads(self):
  page=Mock()
  with patch('onec_approved_measure.card',side_effect=[ValueError('not rendered'),('form1_',5,'10'),('form1_',4,'10'),('form1_',4,'10')]) as read:
   self.assertEqual(wait_for_persisted_limit(page,'123','Test Name',4,'10'),4)
   self.assertEqual(read.call_count,4)
   page.locator.assert_not_called()
 def test_transient_target_and_wrong_unrelated_field_never_confirm(self):
  page=Mock()
  with patch('onec_approved_measure.card',side_effect=[('form1_',4,'10'),('form1_',4,'11'),('form1_',5,'10')]):
   with self.assertRaises(ValueError):wait_for_persisted_limit(page,'123','Test Name',4,'10',attempts=3)
   page.locator.assert_not_called()
 def test_stable_wrong_value_does_not_trigger_another_save(self):
  page=Mock()
  with patch('onec_approved_measure.card',return_value=('form1_',5,'10')):
   with self.assertRaises(ValueError):wait_for_persisted_limit(page,'123','Test Name',4,'10',attempts=3)
   self.assertEqual(page.wait_for_timeout.call_count,2)
   page.locator.assert_not_called()
class Reopening(unittest.TestCase):
 def test_timed_out_open_reacquires_exact_row_without_saving(self):
  from onec_approved_measure import reopen_for_readback
  page=Mock();grid=page.locator.return_value;grid.is_visible.return_value=True
  click=grid.locator.return_value.nth.return_value.locator.return_value.nth.return_value.dblclick
  click.side_effect=[TimeoutError(),None]
  with patch('onec_approved_measure.wait_for_courier_result',return_value=({'headings':['Name']},{'row_index':0,'courier_id':'123'})) as results,patch('onec_approved_measure.wait_for_card_identity') as verify,patch('onec_approved_measure.save_button') as save:
   reopen_for_readback(page,'123','Test Name')
   self.assertEqual(results.call_count,2);verify.assert_called_once_with(page,'Test Name','123');save.assert_not_called()
 def test_slow_opened_form_is_waited_for_without_second_click(self):
  from onec_approved_measure import reopen_for_readback
  page=Mock();grid=page.locator.return_value;grid.is_visible.side_effect=[True,False]
  click=grid.locator.return_value.nth.return_value.locator.return_value.nth.return_value.dblclick
  with patch('onec_approved_measure.wait_for_courier_result',return_value=({'headings':['Name']},{'row_index':0,'courier_id':'123'})),patch('onec_approved_measure.wait_for_card_identity',side_effect=[TimeoutError(),None]):
   reopen_for_readback(page,'123','Test Name')
   self.assertEqual(click.call_count,1)
 def test_wrong_identity_is_never_opened_and_timeouts_are_bounded(self):
  from onec_approved_measure import reopen_for_readback
  page=Mock();page.locator.return_value.is_visible.return_value=True
  with patch('onec_approved_measure.wait_for_courier_result',return_value=({'headings':['Name']},{'row_index':0,'courier_id':'456'})):
   with self.assertRaises(ValueError):reopen_for_readback(page,'123','Test Name')
  with patch('onec_approved_measure.wait_for_courier_result',side_effect=TimeoutError()) as result:
   with self.assertRaises(TimeoutError):reopen_for_readback(page,'123','Test Name',attempts=3)
   self.assertEqual(result.call_count,3)
