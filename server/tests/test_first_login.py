import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from server.scripts.first_login import run_login


class FirstLoginTests(unittest.TestCase):
    def test_login_uses_visible_persistent_profile_and_saves_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / 'profile'
            output = Path(tmp) / 'state.json'
            page = Mock(url='https://www.chess.com/home')
            context = Mock(pages=[page])
            context.storage_state.side_effect = lambda path: Path(path).write_text('{}')
            playwright = Mock()
            playwright.chromium.launch_persistent_context.return_value = context
            manager = Mock()
            manager.__enter__ = Mock(return_value=playwright)
            manager.__exit__ = Mock(return_value=False)
            with patch('server.scripts.first_login.sync_playwright', return_value=manager), \
                 patch('builtins.input', return_value=''):
                run_login(SimpleNamespace(profile=profile, output=output))
            playwright.chromium.launch_persistent_context.assert_called_once_with(
                user_data_dir=str(profile.resolve()), headless=False, args=['--mute-audio'])
            context.close.assert_called_once()
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
