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

    def test_falls_back_to_piece_snapshot_for_invalid_san(self):
        board = PlaywrightMonitor._board_from_snapshot(
            {
                "moves": ["not-a-move"],
                "pieces": [
                    {"color": "w", "type": "k", "square": "e1"},
                    {"color": "b", "type": "k", "square": "e8"},
                    {"color": "b", "type": "q", "square": "a3"},
                ],
                "turn": "white",
            }
        )
        self.assertEqual(board.turn, chess.WHITE)
        self.assertEqual(board.piece_at(chess.A3).symbol(), "q")


class RelayPollingTests(unittest.IsolatedAsyncioTestCase):
    async def test_monitor_attach_preserves_existing_browser_defaults(self):
        from pathlib import Path
        from unittest.mock import AsyncMock, Mock

        monitor = PlaywrightMonitor('http://127.0.0.1:9222', Mock(), Path('unused'))
        browser = Mock(contexts=[Mock()])

        def disconnect(_event, callback):
            monitor._shutdown.set()
            callback()

        browser.on.side_effect = disconnect
        playwright = Mock()
        playwright.chromium.connect_over_cdp = AsyncMock(return_value=browser)
        await monitor._maintain_connection(playwright)
        playwright.chromium.connect_over_cdp.assert_awaited_once_with(
            monitor.cdp_url, no_defaults=True,
        )
        playwright.chromium.connect_over_cdp.assert_awaited_once()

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
        monitor = PlaywrightMonitor('unused', engine, Path('unused'), poll_interval=0)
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

    async def test_retries_when_animation_finishes_on_the_same_position(self):
        from pathlib import Path
        from unittest.mock import AsyncMock, Mock
        from server.domain import normalize_game_target
        from server.monitor import MonitoringSession

        session = MonitoringSession(normalize_game_target('fixture', 'white'))
        engine = Mock()
        engine.analyse.return_value = {'bestmove': 'e2e4', 'threat': 'e7e5'}
        monitor = PlaywrightMonitor('unused', engine, Path('unused'), poll_interval=0)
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
