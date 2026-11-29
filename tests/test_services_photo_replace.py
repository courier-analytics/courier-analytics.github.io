import sys,tempfile,json,io,unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import send_services_photo as photo
class Replacement(unittest.TestCase):
 def test_replacement_uses_edit_media_and_original_message_id(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);image=root/'report.png';image.write_bytes(b'\x89PNG\r\n\x1a\nfixture')
   (root/'telegram.json').write_text(json.dumps({'token':'123456:'+('A'*32)}))
   response=Mock();response.__enter__=Mock(return_value=io.BytesIO(b'{"ok":true,"result":{"message_id":17}}'));response.__exit__=Mock(return_value=False)
   opener=Mock();opener.open.return_value=response
   with patch.object(photo,'Path',side_effect=lambda value:root if str(value)=='/etc/superset-telegram' else Path(value)),patch.object(photo.urllib.request,'build_opener',return_value=opener):
    result=photo.send(image,chat_id=-1005610531378,caption='Corrected report',message_id=17)
   request=opener.open.call_args.args[0]
   self.assertTrue(request.full_url.endswith('/editMessageMedia'))
   self.assertIn(b'attach://report',request.data);self.assertIn(b'name="message_id"',request.data)
   self.assertNotIn(b'name="photo"',request.data);self.assertEqual(result['message_id'],17)
