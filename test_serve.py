import tempfile
import unittest
from pathlib import Path


class Settings(unittest.TestCase):
    def test_requires_explicit_delivery_and_gateway(self):
        import serve
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sender.yaml"
            path.write_text("gateways: []\n")
            with self.assertRaises(ValueError):
                serve.settings(path)
            path.write_text("gateways: [{channel: local, uid: 1000, key_env: LOCAL_KEY}]\ndefault_agent: Atlas\npython: /bin/python\nmodel: /models\n")
            self.assertTrue(serve.settings(path)["dry_run"])
