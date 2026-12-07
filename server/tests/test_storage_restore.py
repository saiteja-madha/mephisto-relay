import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock
from server.monitor import PlaywrightMonitor


class BrowserOwnershipTests(unittest.IsolatedAsyncioTestCase):
    async def test_multiple_pages_share_context_and_last_stop_closes_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            monitor = PlaywrightMonitor(Mock(), Path('adapter'), Path(tmp))
            monitor._context_lock = asyncio.Lock()
            first = Mock(url='about:blank', is_closed=Mock(return_value=False), close=AsyncMock())
            second = Mock(url='about:blank', is_closed=Mock(return_value=False), close=AsyncMock())
            context = Mock(pages=[first], new_page=AsyncMock(return_value=second), close=AsyncMock())
            chromium = Mock(launch_persistent_context=AsyncMock(return_value=context))
            monitor._playwright = Mock(chromium=chromium)
            page1 = await monitor._acquire_page()
            page2 = await monitor._acquire_page()
            self.assertIs(page1, first)
            self.assertIs(page2, second)
            chromium.launch_persistent_context.assert_awaited_once()
            await monitor._release_page(first)
            context.close.assert_not_awaited()
            await monitor._release_page(second)
            context.close.assert_awaited_once()
            self.assertIsNone(monitor._context)


class RealBrowserLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_persistent_context_two_games_stop_and_relaunch(self):
        import time
        from playwright.async_api import async_playwright
        with tempfile.TemporaryDirectory(prefix='mephisto-browser-test-') as tmp:
            profile = Path(tmp) / 'profile'
            monitor = PlaywrightMonitor(Mock(), Path('adapter'), profile, headless=True)
            monitor._context_lock = asyncio.Lock()
            async with async_playwright() as playwright:
                if not Path(playwright.chromium.executable_path).exists():
                    self.skipTest('Playwright Chromium is not installed')
                monitor._playwright = playwright
                first = await monitor._acquire_page()
                await first.goto('data:text/html,<title>Game one</title>')
                context = monitor._context
                await context.add_cookies([{'name':'fixture', 'value':'saved',
                                            'url':'https://example.com', 'expires':time.time()+3600}])
                second = await monitor._acquire_page()
                await second.goto('data:text/html,<title>Game two</title>')
                self.assertIs(monitor._context, context)
                self.assertEqual(len(context.pages), 2)
                await monitor._release_page(first)
                self.assertIs(monitor._context, context)
                self.assertFalse(second.is_closed())
                await monitor._release_page(second)
                self.assertIsNone(monitor._context)
                third = await monitor._acquire_page()
                self.assertIsNot(monitor._context, context)
                cookies = await monitor._context.cookies('https://example.com')
                self.assertTrue(any(c['name'] == 'fixture' and c['value'] == 'saved' for c in cookies))
                self.assertEqual(len(monitor._context.pages), 1)
                await monitor._release_page(third)
