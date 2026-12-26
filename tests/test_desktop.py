import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from webview_window import allowed_navigation, fit

if sys.platform == "win32":
    import desktop
    import ledger_window


class WindowTests(unittest.TestCase):
    def test_monitor_removed_and_negative_coordinates(self):
        self.assertEqual(fit((-1800, 40, 1400, 900), (0, 0, 1280, 720)), (0, 0, 1280, 720))
        self.assertEqual(fit((-1810, 10, 1200, 720), (-1920, 0, 1920, 1080)), (-1810, 10, 1200, 720))

    def test_navigation(self):
        url = "http://127.0.0.1:43210/"
        for uri in (url, url + "#records", url + "api/export?format=csv", "blob:" + url + "uuid"):
            self.assertTrue(allowed_navigation(url, uri))
        for uri in ("https://example.org/", "file:///C:/", "http://127.0.0.1:43211/", url + "api/state"):
            self.assertFalse(allowed_navigation(url, uri))


@unittest.skipUnless(sys.platform == "win32", "Windows desktop")
class DesktopTests(unittest.TestCase):
    def test_unknown_default_does_not_pick_another_browser(self):
        with patch("winreg.OpenKey"), patch("winreg.QueryValueEx", return_value=("FirefoxURL", 1)):
            self.assertEqual(list(ledger_window.browsers()), [])

    def test_app_mode_respects_default(self):
        with patch("winreg.OpenKey"), patch("winreg.QueryValueEx", return_value=("MSEdgeHTM", 1)), \
                patch("winreg.QueryValue", return_value="msedge.exe"), patch.object(Path, "is_file", return_value=True):
            self.assertEqual(list(ledger_window.browsers()), [Path("msedge.exe")])

    def test_normal_tab_owns_service_until_explicit_exit(self):
        with tempfile.TemporaryFile(buffering=0) as lock, patch.object(os, "startfile") as launch, \
                patch.object(ledger_window, "show", return_value=False), patch.object(desktop, "start_native") as host:
            server = Mock(server_port=45000)
            desktop.watch_window(lock, "sl-123", Mock(), server, browser=True)
            host.assert_not_called()
            server.shutdown.assert_not_called()
            launch.assert_called_once_with("http://127.0.0.1:45000/#browser-tab")
            lock.seek(desktop.TAB)
            self.assertEqual(lock.read(1), b"T")

    def test_failed_host_and_browser_do_not_leave_server(self):
        with tempfile.TemporaryFile(buffering=0) as lock, patch.object(os, "startfile", side_effect=OSError), \
                patch.object(ledger_window, "show", return_value=False), patch.object(desktop, "alert") as alert, \
                patch("subprocess.Popen", side_effect=OSError):
            server = Mock(server_port=45000)
            desktop.watch_window(lock, "sl-123", Mock(), server, browser=False)
            server.shutdown.assert_called_once()
            alert.assert_called_once()
