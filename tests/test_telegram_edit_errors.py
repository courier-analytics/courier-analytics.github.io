import sys,unittest,json,io,urllib.error
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from late_bot_group import api,TelegramAPIError
class EditErrors(unittest.TestCase):
 def test_not_modified_is_distinguished_without_exposing_response_body(self):
  for method,reason in [('editMessageReplyMarkup','not_modified'),('sendMessage',None)]:
   error=urllib.error.HTTPError('https://example.invalid',400,'error',{},io.BytesIO(json.dumps({'description':'Bad Request: message is not modified PRIVATE'}).encode()))
   opener=Mock();opener.open.side_effect=error
   with patch('late_bot_group.urllib.request.build_opener',return_value=opener):
    with self.assertRaises(TelegramAPIError) as result:api('fixture',method,{})
   self.assertEqual(result.exception.reason,reason)
   self.assertEqual(str(result.exception),'Telegram HTTP 400')
 def test_unknown_description_is_not_echoed(self):
  error=urllib.error.HTTPError('https://example.invalid',403,'error',{},io.BytesIO(b'{"description":"PRIVATE"}'))
  opener=Mock();opener.open.side_effect=error
  with patch('late_bot_group.urllib.request.build_opener',return_value=opener):
   with self.assertRaises(TelegramAPIError) as result:api('fixture','editMessageReplyMarkup',{})
  self.assertIsNone(result.exception.reason);self.assertNotIn('PRIVATE',str(result.exception))
