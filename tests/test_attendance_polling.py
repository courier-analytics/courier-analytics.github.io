import sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from attendance_bot import poll_updates
class Polling(unittest.TestCase):
 def test_temporary_read_failures_do_not_retry_mutating_methods(self):
  for message in ('Telegram request outcome unknown; inspect group before retrying sends','Telegram HTTP 429','Telegram HTTP 502'):
   with patch('attendance_bot.api',side_effect=RuntimeError(message)) as api:
    self.assertIsNone(poll_updates('fixture',123))
    api.assert_called_once_with('fixture','getUpdates',{'offset':123,'timeout':10,'limit':100})
 def test_conflict_and_credentials_errors_are_not_hidden(self):
  for message in ('Telegram HTTP 409','Telegram HTTP 401','Telegram HTTP 403','Unexpected format'):
   with patch('attendance_bot.api',side_effect=RuntimeError(message)):
    with self.assertRaises(RuntimeError):poll_updates('fixture',123)
