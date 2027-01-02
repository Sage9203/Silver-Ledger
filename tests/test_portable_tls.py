"""Check distribution-specific TLS resources without running PyInstaller."""
import os
from pathlib import Path
import runpy
import ssl
import tempfile
import unittest
import zipfile
from unittest.mock import patch


class PortableTLS(unittest.TestCase):
    def test_ssl_resource(self):
        script = Path(__file__).resolve().parents[1] / "packaging/portable.py"
        build = runpy.run_path(str(script))
        tls_data = build["tls_data"]
        with tempfile.TemporaryDirectory() as tmp:
            pem = Path(tmp) / "codex-rejected-cas.pem"
            with patch.object(ssl, "__file__", str(Path(tmp) / "ssl.py")), \
                    patch.object(ssl, "SSLContext") as context:
                self.assertEqual(tls_data(), [])
                pem.write_bytes(b"test")
                self.assertEqual(tls_data(), ["--add-data", f"{pem}{os.pathsep}."])
                archive = Path(tmp) / "test.zip"
                for content, error in [(None, KeyError), (b"changed", ValueError), (b"test", None)]:
                    with zipfile.ZipFile(archive, "w") as z:
                        if content is not None:
                            z.writestr(f"{build['NAME']}/_internal/{pem.name}", content)
                    if error:
                        with self.assertRaises(error):
                            build["verify_tls_bundle"](archive)
                    else:
                        build["verify_tls_bundle"](archive)
                context.side_effect = FileNotFoundError
                with self.assertRaises(FileNotFoundError):
                    tls_data()
