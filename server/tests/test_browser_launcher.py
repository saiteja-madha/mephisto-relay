import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from server.browser_launcher import start_local_chromium


class BrowserLauncherTests(unittest.TestCase):
    def test_headless_and_headed_browsers_are_muted(self):
        for headed in (False, True):
            with self.subTest(headed=headed), tempfile.TemporaryDirectory() as tmp:
                executable = Path(tmp) / 'chromium'
                executable.touch()
                process = Mock()
                with patch('server.browser_launcher.subprocess.Popen', return_value=process) as popen, \
                     patch('server.browser_launcher.wait_for_cdp'):
                    result = start_local_chromium(str(executable), 'localhost', 9222,
                                                  Path(tmp) / 'profile', report=lambda _: None,
                                                  headed=headed)
                command = popen.call_args.args[0]
                self.assertIn('--mute-audio', command)
                self.assertIn('--no-startup-window', command)
                self.assertNotIn('about:blank', command)
                self.assertEqual('--headless=new' in command, not headed)
                self.assertIn('--remote-debugging-address=127.0.0.1', command)
                self.assertIs(result, process)
