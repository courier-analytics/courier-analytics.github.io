import sys,tempfile,json,unittest,subprocess
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import install_onec_containment as install
class Containment(unittest.TestCase):
 def test_install_never_starts_services_or_preserves_active_policy(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);config=root/'policy.json';config.write_text('{"enabled":true,"writes_enabled":true}')
   (root/'proc').mkdir()
   def path(*parts):
    value=str(Path(*parts))
    return root/value.lstrip('/') if value.startswith('/etc/') else root/'proc' if value=='/proc' else Path(value)
   def run(args,**kwargs):return subprocess.CompletedProcess(args,0,'inactive\n','')
   with patch.object(install,'POLICY',config),patch.object(install,'ROOT',root/'state'),patch.object(install,'Path',side_effect=path),patch.object(install,'matching_processes',return_value=[]),patch.object(install.os,'geteuid',return_value=0),patch.object(install.subprocess,'run',side_effect=run) as commands:
    install.main()
   saved=json.loads(config.read_text());self.assertFalse(saved['enabled']);self.assertFalse(saved['writes_enabled'])
   for call in commands.call_args_list:
    self.assertFalse(any(arg in ('start','restart','enable','--now') for arg in call.args[0]))
   service=root/'etc/systemd/system/courier-onec-session.service'
   self.assertIn('Restart=no',service.read_text())
   self.assertIn('PartOf=courier-attendance-bot.service',service.read_text())
