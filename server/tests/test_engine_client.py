from io import BytesIO
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from server.engine_client import RemoteEngineClient


class EngineClientTests(unittest.TestCase):
    def test_includes_json_error_detail_from_engine(self):
        error = HTTPError(
            "http://127.0.0.1:9090/analyse",
            500,
            "Internal Server Error",
            {},
            BytesIO(b'{"error":"engine process exited","type":"EngineTerminatedError"}'),
        )
        with patch("server.engine_client.urlopen", side_effect=error):
            with self.assertRaisesRegex(
                RuntimeError,
                "EngineTerminatedError: engine process exited",
            ):
                RemoteEngineClient("http://127.0.0.1:9090").analyse("some fen")


class LocalEngineClientTests(unittest.TestCase):
    def test_selects_local_by_default_and_preserves_configured_remote(self):
        from server.engine_client import LocalEngineClient, create_engine_from_environment
        self.assertIsInstance(create_engine_from_environment({}), LocalEngineClient)
        self.assertIsInstance(create_engine_from_environment({'MEPHISTO_ENGINE_URL': 'http://example.test'}), RemoteEngineClient)
        self.assertIsInstance(create_engine_from_environment({'MEPHISTO_ENGINE_MODE': 'local', 'MEPHISTO_ENGINE_URL': 'http://example.test'}), LocalEngineClient)
        with self.assertRaisesRegex(ValueError, 'MEPHISTO_ENGINE_MODE'):
            create_engine_from_environment({'MEPHISTO_ENGINE_MODE': 'invalid'})

    def test_real_stockfish_produces_legal_moves_and_stops(self):
        import shutil
        import chess
        from server.engine_client import LocalEngineClient
        executable = shutil.which('stockfish')
        if not executable:
            self.skipTest('Stockfish executable is not installed')
        engine = LocalEngineClient(executable, compute_time_ms=100, threads=1, hash_mb=16)
        try:
            board = chess.Board()
            board.push_san('e4')
            result = engine.analyse(board.fen())
            move = chess.Move.from_uci(result['bestmove'])
            self.assertIn(move, board.legal_moves)
            board.push(move)
            if result['threat'] != '(none)':
                self.assertIn(chess.Move.from_uci(result['threat']), board.legal_moves)
            self.assertIn('score', result['lines'][0])
            self.assertIsNotNone(engine._engine)
        finally:
            engine.close()
        with self.assertRaisesRegex(RuntimeError, 'closed'):
            engine.analyse(chess.STARTING_FEN)

    def test_restarts_engine_after_termination(self):
        import chess
        import chess.engine
        from unittest.mock import Mock
        from server.engine_client import LocalEngineClient
        first, second = Mock(), Mock()
        first.analyse.side_effect = chess.engine.EngineTerminatedError('stopped')
        second.analyse.return_value = {'pv': [chess.Move.from_uci('e2e4')], 'score': chess.engine.PovScore(chess.engine.Cp(10), chess.WHITE)}
        client = LocalEngineClient()
        with patch.object(client, '_start', side_effect=[first, second]) as start:
            self.assertEqual(client.analyse(chess.STARTING_FEN)['bestmove'], 'e2e4')
            self.assertEqual(start.call_count, 2)
            first.close.assert_called_once()
            client.close()
            second.quit.assert_called_once()

    def test_missing_executable_reports_remedy(self):
        import chess
        from server.engine_client import LocalEngineClient
        client = LocalEngineClient('/nonexistent/mephisto-stockfish')
        with self.assertRaisesRegex(RuntimeError, 'MEPHISTO_STOCKFISH_PATH'):
            client.analyse(chess.STARTING_FEN)
        client.close()


if __name__ == "__main__":
    unittest.main()
