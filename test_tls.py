import json,ssl,tempfile,unittest
from pathlib import Path
import distribution as d
import truststore
class TLS(unittest.TestCase):
    def test_native_windows_cryptoapi_and_strict_verification(self):
        context=d.https_context()
        self.assertIsInstance(context,truststore.SSLContext)
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode,ssl.CERT_REQUIRED)
    def test_migrate_only_old_default(self):
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/'settings.json'
            path.write_text(json.dumps({'repo':'https://github.com/Kwerd-u/meridian-distribution','folder':'test'}))
            self.assertEqual(d.utility_settings(path),{'repo':'https://github.com/'+d.DEFAULT_REPO,'folder':'test'})
            path.write_text(json.dumps({'repo':'https://github.com/other/meridian-distribution'}))
            self.assertEqual(d.utility_settings(path)['repo'],'https://github.com/other/meridian-distribution')
