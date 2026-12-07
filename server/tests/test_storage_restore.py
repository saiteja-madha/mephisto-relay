import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, Mock

from playwright.async_api import Error as PlaywrightError
from server.monitor import PlaywrightMonitor


class StorageRestoreTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'state.json'
        self.state = {
            'cookies': [{'name': 'fixture', 'value': 'fixture', 'domain': '.chess.com', 'path': '/'}],
            'origins': [{'origin': 'https://www.chess.com', 'localStorage': [{'name': 'fixture', 'value': 'fixture'}]}],
        }
        self.path.write_text(json.dumps(self.state))
        self.monitor = PlaywrightMonitor('unused', Mock(), Path('unused'), self.path)
        self.context = Mock(add_cookies=AsyncMock(), add_init_script=AsyncMock())

    async def test_supported_browser_restores_cookies_and_local_storage(self):
        await self.monitor._load_storage_state(self.context)
        self.context.add_cookies.assert_awaited_once_with(self.state['cookies'])
        self.context.add_init_script.assert_awaited_once()

    async def test_restricted_browser_keeps_existing_login_and_connects(self):
        self.context.add_cookies.side_effect = PlaywrightError(
            'Protocol error (Storage.setCookies): Browser context management is not supported.'
        )
        browser = Mock(contexts=[self.context])
        def disconnected(_event, callback):
            self.assertIs(self.monitor._browser, browser)
            self.assertIs(self.monitor._context, self.context)
            self.monitor._shutdown.set()
            callback()
        browser.on.side_effect = disconnected
        playwright = Mock()
        playwright.chromium.connect_over_cdp = AsyncMock(return_value=browser)
        await self.monitor._maintain_connection(playwright)
        playwright.chromium.connect_over_cdp.assert_awaited_once()
        self.context.add_init_script.assert_not_awaited()
        self.assertEqual(self.monitor._attach_failures, 0)

    async def test_other_cookie_errors_are_not_silently_ignored(self):
        self.context.add_cookies.side_effect = PlaywrightError('Connection closed')
        with self.assertRaisesRegex(PlaywrightError, 'Connection closed'):
            await self.monitor._load_storage_state(self.context)
        self.context.add_init_script.assert_not_awaited()
