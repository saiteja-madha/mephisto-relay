import unittest

import chess

from server.monitor import PlaywrightMonitor


class PositionParsingTests(unittest.TestCase):
    def test_builds_position_from_san_history(self):
        board = PlaywrightMonitor._board_from_snapshot(
            {
                "moves": ["e4", "e5", "Nf3"],
                "pieces": [],
                "turn": "black",
            }
        )
        self.assertEqual(board.turn, chess.BLACK)
        self.assertEqual(board.piece_at(chess.F3).symbol(), "N")
        self.assertEqual(board.piece_at(chess.E5).symbol(), "p")

    def test_rejects_invalid_history_and_mismatched_board(self):
        with self.assertRaises(ValueError):
            PlaywrightMonitor._board_from_snapshot({"moves": ["not-a-move"], "pieces": []})
        with self.assertRaisesRegex(ValueError, "does not match"):
            PlaywrightMonitor._board_from_snapshot({
                "moves": ["e4"],
                "pieces": [{"color": "w", "type": "k", "square": "e1"}],
            })


class RelayPollingTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancel_during_navigation_closes_only_managed_tab(self):
        import asyncio
        from pathlib import Path
        from unittest.mock import AsyncMock, Mock
        from server.domain import normalize_game_target
        from server.monitor import MonitoringSession

        session = MonitoringSession(normalize_game_target('fixture', 'white'))
        entered = asyncio.Event()
        page = Mock()
        page.add_init_script = AsyncMock()
        page.close = AsyncMock()
        async def navigate(*args, **kwargs):
            entered.set()
            await asyncio.Future()
        page.goto = AsyncMock(side_effect=navigate)
        other_page = Mock(close=AsyncMock())
        context = Mock(new_page=AsyncMock(return_value=page), pages=[other_page])
        monitor = PlaywrightMonitor(Mock(), Path('unused'), Path('profile'))
        monitor._acquire_page = context.new_page
        async def release_page(page):
            await page.close()
        monitor._release_page = AsyncMock(side_effect=release_page)
        task = asyncio.create_task(monitor._monitor_session(session))
        await entered.wait()
        session.stopped.set()
        task.cancel()
        await task
        page.close.assert_awaited_once()
        other_page.close.assert_not_awaited()
        self.assertTrue(session.closed.is_set())

    async def test_cancel_while_creating_tab_still_closes_it(self):
        import asyncio
        from pathlib import Path
        from unittest.mock import AsyncMock, Mock
        from server.domain import normalize_game_target
        from server.monitor import MonitoringSession

        session = MonitoringSession(normalize_game_target('fixture', 'white'))
        started, release = asyncio.Event(), asyncio.Event()
        page = Mock(close=AsyncMock())
        async def new_page():
            started.set()
            await release.wait()
            return page
        monitor = PlaywrightMonitor(Mock(), Path('unused'), Path('profile'))
        monitor._acquire_page = AsyncMock(side_effect=new_page)
        async def release_page(page):
            await page.close()
        monitor._release_page = AsyncMock(side_effect=release_page)
        task = asyncio.create_task(monitor._monitor_session(session))
        await started.wait()
        session.stopped.set()
        task.cancel()
        release.set()
        await task
        page.close.assert_awaited_once()
        self.assertTrue(session.closed.is_set())

    async def test_closed_game_tab_stops_instead_of_reopening(self):
        from pathlib import Path
        from unittest.mock import AsyncMock, Mock
        from server.domain import normalize_game_target
        from server.monitor import MonitoringSession

        session = MonitoringSession(normalize_game_target('fixture', 'white'))
        page = Mock(is_closed=Mock(return_value=True))
        page.add_init_script = AsyncMock()
        page.goto = AsyncMock(side_effect=RuntimeError('target closed'))
        page.close = AsyncMock()
        context = Mock(new_page=AsyncMock(return_value=page))
        monitor = PlaywrightMonitor(Mock(), Path('unused'), Path('profile'))
        monitor._acquire_page = context.new_page
        async def release_page(page):
            await page.close()
        monitor._release_page = AsyncMock(side_effect=release_page)
        await monitor._monitor_session(session)
        self.assertTrue(session.stopped.is_set())
        self.assertTrue(session.closed.is_set())
        self.assertEqual(session.latest_event['type'], 'stopped')
        context.new_page.assert_awaited_once()

    async def test_discards_analysis_when_position_changes_during_engine_work(self):
        from pathlib import Path
        from unittest.mock import AsyncMock, Mock
        from server.domain import normalize_game_target
        from server.monitor import MonitoringSession

        session = MonitoringSession(normalize_game_target('fixture', 'white'))
        engine = Mock()
        engine.analyse.side_effect = [
            {'bestmove': 'e2e4', 'threat': 'e7e5'},
            {'bestmove': 'e7e5', 'threat': 'g1f3'},
        ]
        monitor = PlaywrightMonitor(engine, Path('unused'), Path('profile'), poll_interval=0)
        page = Mock()
        page.evaluate = AsyncMock(side_effect=[
            {'moves': [], 'pieces': []},
            {'moves': ['e4'], 'pieces': []},
            {'moves': ['e4'], 'pieces': []},
            {'moves': ['e4'], 'pieces': []},
        ])
        original_publish = session.publish
        events = []

        def publish(event):
            events.append(event)
            original_publish(event)
            session.stopped.set()

        session.publish = publish
        await monitor._poll_page(session, page)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]['primaryMove'], 'e7e5')
        self.assertEqual(events[0]['turn'], 'opponent')
        self.assertEqual(events[0]['fen'], chess.Board(engine.analyse.call_args.args[0]).fen())
        self.assertEqual(session.version, 1)
        self.assertIn(b'<svg', session.latest_svg)

    async def test_polls_during_slow_analysis_and_skips_intermediate_positions(self):
        import asyncio
        import threading
        from pathlib import Path
        from unittest.mock import AsyncMock, Mock
        from server.domain import normalize_game_target
        from server.monitor import MonitoringSession

        session = MonitoringSession(normalize_game_target('fixture', 'white'))
        first_started = threading.Event()
        release_first = threading.Event()
        snapshots = [{'moves': [], 'pieces': []}]
        analysed = []
        def analyse(fen):
            analysed.append(fen)
            if len(analysed) == 1:
                first_started.set()
                if not release_first.wait(3):
                    raise RuntimeError('test timed out')
                return {'bestmove': 'e2e4', 'threat': 'e7e5'}
            return {'bestmove': 'g1f3', 'threat': 'b8c6'}
        engine = Mock(analyse=analyse)
        monitor = PlaywrightMonitor(engine, Path('unused'), Path('profile'), poll_interval=0.005)
        page = Mock(evaluate=AsyncMock(side_effect=lambda *args: snapshots[0]))
        subscriber = session.subscribe()
        subscriber.get_nowait()
        task = asyncio.create_task(monitor._poll_page(session, page))
        try:
            self.assertTrue(await asyncio.to_thread(first_started.wait, 2))
            snapshots[0] = {'moves': ['e4'], 'pieces': []}
            async def wait_for_position(ply):
                while True:
                    event = await asyncio.to_thread(subscriber.get, True, 2)
                    if event['type'] == 'position' and len(event['positions']) == ply:
                        return event
            await asyncio.wait_for(wait_for_position(1), 2)
            snapshots[0] = {'moves': ['e4', 'e5'], 'pieces': []}
            latest = await asyncio.wait_for(wait_for_position(2), 2)
            self.assertEqual(len(analysed), 1, 'should not start parallel engine requests')
            release_first.set()
            async def wait_for_analysis():
                while True:
                    event = await asyncio.to_thread(subscriber.get, True, 2)
                    if event['type'] == 'analysis':
                        return event
            result = await asyncio.wait_for(wait_for_analysis(), 3)
            self.assertEqual(result['fen'], latest['fen'])
            self.assertEqual(result['primaryMove'], 'g1f3')
            self.assertEqual(len(analysed), 2)
            self.assertEqual(analysed[-1], latest['fen'])
        finally:
            release_first.set()
            session.stopped.set()
            await asyncio.wait_for(task, 2)

    async def test_position_published_before_analysis_without_replacing_restorable_event(self):
        from pathlib import Path
        from unittest.mock import AsyncMock, Mock
        from server.domain import normalize_game_target
        from server.monitor import MonitoringSession

        session = MonitoringSession(normalize_game_target('fixture', 'white'))
        subscriber = session.subscribe()
        subscriber.get_nowait()
        engine = Mock()
        def analyse(fen):
            event = subscriber.get_nowait()
            self.assertEqual(event['type'], 'position')
            self.assertEqual(event['fen'], fen)
            self.assertEqual(event['positions'][-1], fen)
            self.assertEqual(session.latest_event['type'], 'connecting')
            return {'bestmove': 'e7e5', 'threat': 'g1f3'}
        engine.analyse.side_effect = analyse
        monitor = PlaywrightMonitor(engine, Path('unused'), Path('profile'), poll_interval=0)
        page = Mock(evaluate=AsyncMock(return_value={'moves': ['e4'], 'pieces': []}))
        publish = session.publish
        def stop_after_analysis(event):
            publish(event)
            session.stopped.set()
        session.publish = stop_after_analysis
        await monitor._poll_page(session, page)
        self.assertEqual(session.latest_event['type'], 'analysis')

    async def test_retries_when_animation_finishes_on_the_same_position(self):
        from pathlib import Path
        from unittest.mock import AsyncMock, Mock
        from server.domain import normalize_game_target
        from server.monitor import MonitoringSession

        session = MonitoringSession(normalize_game_target('fixture', 'white'))
        engine = Mock()
        engine.analyse.return_value = {'bestmove': 'e2e4', 'threat': 'e7e5'}
        monitor = PlaywrightMonitor(engine, Path('unused'), Path('profile'), poll_interval=0)
        snapshot = {'moves': [], 'pieces': []}
        page = Mock(evaluate=AsyncMock(side_effect=[
            snapshot, {**snapshot, 'animating': True}, snapshot, snapshot,
        ]))
        publish = session.publish

        def stop_after_publish(event):
            publish(event)
            session.stopped.set()

        session.publish = stop_after_publish
        await monitor._poll_page(session, page)
        self.assertEqual(engine.analyse.call_count, 2)
        self.assertEqual(session.version, 1)
        self.assertEqual(session.latest_event['primaryMove'], 'e2e4')

    async def test_real_extension_engine_to_mobile_api_without_chesscom(self):
        """Use the extension's HTTP handler and a real UCI engine, with a fixture DOM."""
        import importlib.util
        import shutil
        import sys
        from pathlib import Path
        from unittest.mock import AsyncMock, Mock, patch
        from server.app import create_app

        executable = shutil.which('stockfish')
        if not executable:
            self.skipTest('Stockfish executable is not installed')
        path = Path(__file__).resolve().parents[2] / 'src/scripts/remote-engine.py'
        spec = importlib.util.spec_from_file_location('extension_engine', path)
        module = importlib.util.module_from_spec(spec)
        with patch.object(sys, 'argv', [str(path), executable]):
            spec.loader.exec_module(module)
        module.engine = module.start_engine()
        try:
            engine_client = module.app.test_client()
            app = create_app(start_monitor=False)
            monitor = app.extensions['mephisto_monitor']
            monitor.start_session = Mock()
            client = app.test_client()
            started = client.post('/api/sessions', json={'gameId': 'fixture', 'color': 'black'}).get_json()
            session = app.extensions['mephisto_registry'].get(started['sessionId'])
            monitor.poll_interval = 0

            def analyse(fen):
                response = engine_client.post('/analyse', json={'fen': fen, 'time': 100})
                self.assertEqual(response.status_code, 200, response.get_json())
                return response.get_json()

            monitor.engine = Mock(analyse=analyse)
            page = Mock(evaluate=AsyncMock(return_value={'moves': ['e4'], 'pieces': []}))
            publish = session.publish

            def stop_after_publish(event):
                publish(event)
                session.stopped.set()

            session.publish = stop_after_publish
            await monitor._poll_page(session, page)
            event = client.get(f"/api/sessions/{session.id}/latest").get_json()
            self.assertEqual(event['type'], 'analysis')
            self.assertEqual(event['turn'], 'player')
            board = chess.Board(event['fen'])
            self.assertIn(chess.Move.from_uci(event['primaryMove']), board.legal_moves)
            board.push_uci(event['primaryMove'])
            if event['responseMove'] != '(none)':
                self.assertIn(chess.Move.from_uci(event['responseMove']), board.legal_moves)
            self.assertEqual(client.get(event['imageUrl']).status_code, 200)
            self.assertEqual(client.get(event['playerImageUrl']).status_code, 200)
        finally:
            module.close_engine()


if __name__ == "__main__":
    unittest.main()
