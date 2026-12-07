import json
import logging
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

LOGGER = logging.getLogger(__name__)


class RemoteEngineClient:
    """Small client for the repository's existing remote-engine.py server."""

    def __init__(self, base_url: str, compute_time_ms: int = 1500):
        self.analyse_url = base_url.rstrip("/") + "/analyse"
        self.compute_time_ms = compute_time_ms

    def analyse(self, fen: str) -> dict:
        body = json.dumps({"fen": fen, "time": self.compute_time_ms}).encode("utf-8")
        request = Request(
            self.analyse_url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        LOGGER.debug("Requesting engine analysis for FEN %s", fen)
        try:
            with urlopen(request, timeout=max(10, self.compute_time_ms / 1000 + 5)) as response:
                result = json.loads(response.read())
        except HTTPError as exc:
            response_body = exc.read().decode("utf-8", errors="replace")
            try:
                error_data = json.loads(response_body)
                detail = error_data.get("error") or response_body
                error_type = error_data.get("type")
                if error_type:
                    detail = f"{error_type}: {detail}"
            except json.JSONDecodeError:
                detail = response_body.strip() or str(exc)
            raise RuntimeError(f"engine request failed (HTTP {exc.code}): {detail}") from exc
        except (URLError, TimeoutError) as exc:
            raise RuntimeError(f"engine request failed: {exc}") from exc

        best_move = result.get("bestmove", "(none)")
        response_move = result.get("threat", "(none)")
        return {
            **result,
            "bestmove": best_move,
            "threat": response_move,
        }


class LocalEngineClient:
    """Run a persistent UCI engine locally, serializing access across sessions."""

    def __init__(self, executable='stockfish', compute_time_ms=1500, threads=2, hash_mb=32):
        import threading

        if compute_time_ms <= 0 or threads <= 0 or hash_mb <= 0:
            raise ValueError('Engine time, threads, and hash must be positive')
        self.executable = executable
        self.compute_time_ms = compute_time_ms
        self.threads = threads
        self.hash_mb = hash_mb
        self._engine = None
        self._lock = threading.Lock()
        self._closed = False

    def _start(self):
        import chess.engine

        try:
            engine = chess.engine.SimpleEngine.popen_uci(self.executable)
        except (OSError, chess.engine.EngineError) as exc:
            raise RuntimeError(
                f'Could not start Stockfish at {self.executable!r}: {exc}. '
                'Install Stockfish or set MEPHISTO_STOCKFISH_PATH.'
            ) from exc
        try:
            engine.configure({'Threads': self.threads, 'Hash': self.hash_mb})
        except Exception:
            engine.close()
            raise
        return engine

    def analyse(self, fen: str) -> dict:
        import chess
        import chess.engine

        board = chess.Board(fen)
        with self._lock:
            if self._closed:
                raise RuntimeError('Local engine has been closed')
            for attempt in range(2):
                try:
                    if self._engine is None:
                        self._engine = self._start()
                    info = self._engine.analyse(
                        board, chess.engine.Limit(time=self.compute_time_ms / 1000)
                    )
                    return self._format(info)
                except chess.engine.EngineTerminatedError:
                    LOGGER.warning('Local Stockfish terminated; %s',
                                   'restarting' if attempt == 0 else 'giving up')
                    if self._engine is not None:
                        self._engine.close()
                        self._engine = None
                    if attempt:
                        raise

    @staticmethod
    def _format(info):
        moves = [move.uci() for move in info.get('pv', [])]
        score = info.get('score')
        line = {key: info[key] for key in
                ('depth', 'seldepth', 'multipv', 'nodes', 'nps', 'hashfull', 'tbhits', 'time')
                if key in info}
        line.update({'move': moves[0] if moves else '(none)', 'pv': moves})
        if score is not None:
            white = score.white()
            relative = score.relative
            if white.is_mate():
                line.update({'mate': white.mate(), 'rawScore': f'mate {relative.mate()}'})
            else:
                line.update({'score': white.score(), 'rawScore': f'cp {relative.score()}'})
        return {'bestmove': moves[0] if moves else '(none)',
                'threat': moves[1] if len(moves) > 1 else '(none)', 'lines': [line]}

    def close(self):
        with self._lock:
            self._closed = True
            if self._engine is not None:
                try:
                    self._engine.quit()
                except Exception:
                    LOGGER.debug('Stockfish already stopped', exc_info=True)
                    self._engine.close()
                finally:
                    self._engine = None


def create_engine_from_environment(environ):
    """Keep an explicitly configured legacy URL working; otherwise default local."""
    mode = environ.get('MEPHISTO_ENGINE_MODE', 'remote' if environ.get('MEPHISTO_ENGINE_URL') else 'local').lower()
    compute_time = int(environ.get('MEPHISTO_COMPUTE_TIME_MS', '1500'))
    if compute_time <= 0:
        raise ValueError('MEPHISTO_COMPUTE_TIME_MS must be positive')
    if mode == 'remote':
        return RemoteEngineClient(environ.get('MEPHISTO_ENGINE_URL', 'http://127.0.0.1:9090'), compute_time)
    if mode == 'local':
        return LocalEngineClient(
            environ.get('MEPHISTO_STOCKFISH_PATH', 'stockfish'), compute_time,
            int(environ.get('MEPHISTO_STOCKFISH_THREADS', '2')),
            int(environ.get('MEPHISTO_STOCKFISH_HASH_MB', '32')),
        )
    raise ValueError("MEPHISTO_ENGINE_MODE must be 'local' or 'remote'")
