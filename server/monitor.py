import asyncio
from concurrent.futures import Future
from dataclasses import dataclass, field
import json
import logging
from pathlib import Path
from queue import Queue
import threading
import time
from typing import Optional
from uuid import uuid4

import chess
from playwright.async_api import BrowserContext, Page, async_playwright

from .domain import GameTarget, build_analysis_payload
from .engine_client import LocalEngineClient, RemoteEngineClient
from .svg_renderer import render_analysis_svg

LOGGER = logging.getLogger(__name__)

IMAGE_HISTORY_LIMIT = 8


@dataclass
class MonitoringSession:
    target: GameTarget
    id: str = field(default_factory=lambda: uuid4().hex)
    stopped: threading.Event = field(default_factory=threading.Event)
    closed: threading.Event = field(default_factory=threading.Event)
    subscribers: set[Queue] = field(default_factory=set)
    latest_event: dict = field(default_factory=lambda: {"type": "connecting"})
    video_event: dict = field(default_factory=lambda: {"type": "connecting"})
    latest_svg: Optional[bytes] = None
    latest_player_svg: Optional[bytes] = None
    image_history: dict[int, bytes] = field(default_factory=dict)
    player_image_history: dict[int, bytes] = field(default_factory=dict)
    position_history: dict[int, tuple[str, str, str, str]] = field(default_factory=dict)
    version: int = 0
    task: Optional[Future] = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    def publish(self, event: dict):
        event = {**event, "sessionId": self.id, "timestamp": int(time.time() * 1000)}
        with self.lock:
            self.latest_event = event
            self.video_event = event
            subscribers = tuple(self.subscribers)
        LOGGER.debug("Session %s event: %s", self.id, event)
        for subscriber in subscribers:
            subscriber.put(event)

    def publish_position(self, event: dict):
        # Position updates are transient: mobile clients restoring the latest
        # event continue to receive the last complete analysis.
        event = {**event, "sessionId": self.id, "timestamp": int(time.time() * 1000)}
        with self.lock:
            self.video_event = event
            subscribers = tuple(self.subscribers)
        for subscriber in subscribers:
            subscriber.put(event)

    def video_snapshot(self) -> dict:
        with self.lock:
            return dict(self.video_event)

    def subscribe(self) -> Queue:
        subscriber = Queue()
        with self.lock:
            self.subscribers.add(subscriber)
            subscriber.put(self.latest_event)
        return subscriber

    def unsubscribe(self, subscriber: Queue):
        with self.lock:
            self.subscribers.discard(subscriber)

    def set_analysis_images(
        self, image: bytes, player_image: bytes,
        position: Optional[tuple[str, str, str, str]] = None,
    ) -> int:
        with self.lock:
            self.version += 1
            self.latest_svg = image
            self.latest_player_svg = player_image
            if position is not None:
                self.position_history[self.version] = position
            self.image_history[self.version] = image
            self.player_image_history[self.version] = player_image
            while len(self.image_history) > IMAGE_HISTORY_LIMIT:
                oldest_version = next(iter(self.image_history))
                del self.image_history[oldest_version]
                del self.player_image_history[oldest_version]
                self.position_history.pop(oldest_version, None)
            return self.version

    def get_analysis_image(
        self, version: Optional[int], player_only: bool = False, piece_theme: Optional[str] = None
    ) -> Optional[bytes]:
        with self.lock:
            position = self.position_history.get(self.version if version is None else version)
        if piece_theme is not None and position is not None:
            fen, orientation, primary, response = position
            if player_only:
                side = "white" if fen.split()[1] == "w" else "black"
                primary = primary if side == orientation else "(none)"
                response = "(none)"
            return render_analysis_svg(fen, orientation, primary, response, piece_theme)
        with self.lock:
            if version is None:
                return self.latest_player_svg if player_only else self.latest_svg
            history = self.player_image_history if player_only else self.image_history
            return history.get(version)


class SessionRegistry:
    def __init__(self):
        self._sessions: dict[str, MonitoringSession] = {}
        self._lock = threading.Lock()

    def add(self, session: MonitoringSession):
        with self._lock:
            self._sessions[session.id] = session

    def get(self, session_id: str) -> Optional[MonitoringSession]:
        with self._lock:
            return self._sessions.get(session_id)

    def stop(self, session_id: str) -> Optional[MonitoringSession]:
        session = self.get(session_id)
        if session:
            session.stopped.set()
        return session


class PlaywrightMonitor:
    """Share one persistent Chromium profile among active game pages."""

    def __init__(self, engine: LocalEngineClient | RemoteEngineClient, adapter_path: Path,
                 profile_path: Path, headless: bool = True, poll_interval: float = 0.25):
        self.engine = engine
        self.adapter_path = adapter_path
        self.profile_path = profile_path
        self.headless = headless
        self.poll_interval = poll_interval
        self._context: Optional[BrowserContext] = None
        self._playwright = None
        self._context_lock = None
        self._pages = set()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._started = threading.Event()
        self._shutdown = threading.Event()
        self._thread = threading.Thread(target=self._thread_main, name="playwright-monitor", daemon=True)

    def start(self):
        if self._thread.is_alive():
            return
        self._thread.start()
        if not self._started.wait(timeout=5):
            raise RuntimeError("Playwright monitor event loop did not start")

    def start_session(self, session: MonitoringSession):
        self.start()
        session.publish({"type": "connecting", "gameId": session.target.game_id,
                         "message": "Opening the game in Chromium"})
        session.task = asyncio.run_coroutine_threadsafe(self._monitor_session(session), self._loop)

    def stop_session(self, session: MonitoringSession, timeout: float = 10) -> bool:
        session.stopped.set()
        if session.task is None:
            session.closed.set()
            return True
        session.task.cancel()
        return session.closed.wait(timeout)

    def close(self):
        self._shutdown.set()
        if self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=10)
            if self._thread.is_alive():
                LOGGER.warning("Timed out waiting for monitor shutdown")

    def _thread_main(self):
        asyncio.run(self._run())

    async def _run(self):
        self._loop = asyncio.get_running_loop()
        self._context_lock = asyncio.Lock()
        async with async_playwright() as playwright:
            self._playwright = playwright
            self._started.set()
            try:
                while not self._shutdown.is_set():
                    await asyncio.sleep(0.1)
            finally:
                tasks = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                if self._context:
                    await self._context.close()
                self._context = None
                self._playwright = None

    async def _acquire_page(self):
        async with self._context_lock:
            if self._context is None:
                self.profile_path.mkdir(parents=True, exist_ok=True)
                context = await self._playwright.chromium.launch_persistent_context(
                    user_data_dir=str(self.profile_path), headless=self.headless,
                    args=["--mute-audio"],
                )
                self._context = context
                # This dedicated profile only needs login state. Do not keep
                # tabs restored from a previous browser run.
                initial_pages = list(context.pages)
                if initial_pages:
                    anchor = next((page for page in initial_pages if page.url == "about:blank"), initial_pages[0])
                    if anchor.url != "about:blank":
                        await anchor.goto("about:blank")
                    for old_page in initial_pages:
                        if old_page is not anchor:
                            await old_page.close()
                def on_close(*_):
                    if self._context is context:
                        self._context = None
                context.on("close", on_close)
            context = self._context
            # Playwright creates an initial blank page. Reuse it for the first
            # game rather than opening an extra window.
            available = [page for page in context.pages if page not in self._pages and page.url == "about:blank"]
            page = available[0] if available else await context.new_page()
            self._pages.add(page)
            return page

    async def _release_page(self, page):
        async with self._context_lock:
            self._pages.discard(page)
            try:
                if not page.is_closed():
                    await page.close()
            finally:
                if not self._pages and self._context is not None:
                    context, self._context = self._context, None
                    await context.close()

    async def _monitor_session(self, session: MonitoringSession):
        try:
            while not session.stopped.is_set() and not self._shutdown.is_set():
                page = None
                try:
                    # If cancelled mid-launch, finish acquiring the page and
                    # release it; otherwise a browser or page could leak.
                    creation = asyncio.create_task(self._acquire_page())
                    try:
                        page = await asyncio.shield(creation)
                    except asyncio.CancelledError:
                        try:
                            page = await creation
                        except Exception:
                            pass
                        raise
                    LOGGER.info("Session %s opening %s", session.id, session.target.url)
                    await page.add_init_script(path=str(self.adapter_path))
                    await page.goto(session.target.url, wait_until="domcontentloaded", timeout=45_000)
                    await page.wait_for_function(
                        "window.MephistoChessComAdapter && window.MephistoChessComAdapter.getBoard()",
                        timeout=45_000,
                    )
                    session.publish({"type": "monitoring", "gameId": session.target.game_id,
                                     "playerColor": session.target.player_color,
                                     "opponentColor": session.target.opponent_color,
                                     "message": "Game detected; waiting for analysis"})
                    await self._poll_page(session, page)
                except asyncio.CancelledError:
                    break
                except Exception as exc:
                    if page and page.is_closed():
                        session.stopped.set()
                        LOGGER.info("Session %s stopped because its game tab was closed", session.id)
                        break
                    if not session.stopped.is_set():
                        LOGGER.exception("Session %s monitor failed", session.id)
                        session.publish({"type": "reconnecting", "message": f"Browser monitor interrupted: {exc}"})
                        await asyncio.sleep(1)
                finally:
                    if page:
                        try:
                            await self._release_page(page)
                        except Exception:
                            LOGGER.exception("Unable to close page for session %s", session.id)
            session.publish({"type": "stopped", "message": "Monitoring stopped"})
        finally:
            session.closed.set()

    async def _poll_page(self, session: MonitoringSession, page: Page):
        current_board = None
        current_fen = None
        last_submitted = None
        last_failed_at = 0.0
        analysis_task = None
        analysed_fen = None
        snapshot_valid = False
        try:
            while not session.stopped.is_set():
                snapshot = await page.evaluate("window.MephistoChessComAdapter.snapshot()")
                snapshot_valid = False
                if snapshot and not snapshot.get("animating"):
                    try:
                        board = self._board_from_snapshot(snapshot)
                    except ValueError:
                        pass  # Wait for move history and piece DOM to agree.
                    else:
                        fen = board.fen()
                        snapshot_valid = True
                        if fen != current_fen:
                            current_board, current_fen = board, fen
                            last_failed_at = 0.0
                            replay = chess.Board()
                            positions = []
                            for move in board.move_stack:
                                replay.push(move)
                                positions.append(replay.fen())
                            session.publish_position({
                                "type": "position", "gameId": session.target.game_id,
                                "playerColor": session.target.player_color, "fen": fen,
                                "positions": positions if positions and replay.fen() == fen else [],
                            })

                if analysis_task is not None and analysis_task.done():
                    finished, finished_fen = analysis_task, analysed_fen
                    analysis_task = None
                    try:
                        result = finished.result()
                    except Exception as exc:
                        if finished_fen == current_fen and snapshot_valid:
                            last_failed_at = time.monotonic()
                            LOGGER.warning("Session %s analysis failed: %s", session.id, exc)
                            session.publish({"type": "analysis-error", "message": str(exc), "retrying": True})
                        elif finished_fen == current_fen:
                            # Retry when an inconsistent board becomes valid again.
                            last_submitted = None
                    else:
                        if finished_fen == current_fen and snapshot_valid and not session.stopped.is_set():
                            self._publish_analysis(session, current_board, current_fen, result)
                            last_failed_at = 0.0
                        elif finished_fen == current_fen:
                            # A transiently inconsistent snapshot requires a fresh
                            # search once the board is valid again.
                            last_submitted = None

                retry = last_failed_at and time.monotonic() - last_failed_at >= 5
                if (analysis_task is None and snapshot_valid and current_fen is not None
                        and (current_fen != last_submitted or retry)):
                    analysed_fen = current_fen
                    last_submitted = current_fen
                    last_failed_at = 0.0
                    analysis_task = asyncio.create_task(asyncio.to_thread(self.engine.analyse, current_fen))

                await asyncio.sleep(self.poll_interval)
        finally:
            if analysis_task is not None:
                # Cancellation stops publication; the worker thread may finish
                # its current UCI/HTTP request and is not replaced per move.
                analysis_task.cancel()
                await asyncio.gather(analysis_task, return_exceptions=True)

    def _publish_analysis(self, session: MonitoringSession, board: chess.Board, fen: str, result: dict):
        best_move = result.get("bestmove", "(none)")
        response_move = result.get("threat", "(none)")
        side_to_move = "white" if board.turn == chess.WHITE else "black"
        payload = build_analysis_payload(session.target, side_to_move, best_move, response_move)
        svg = render_analysis_svg(fen, session.target.player_color, best_move, response_move)
        player_move = best_move if payload["turn"] == "player" else "(none)"
        player_svg = render_analysis_svg(fen, session.target.player_color, player_move, "(none)")
        version = session.set_analysis_images(
            svg, player_svg, (fen, session.target.player_color, best_move, response_move)
        )
        lines = result.get("lines") or [{}]
        payload.update({
            "fen": fen,
            "imageUrl": f"/api/sessions/{session.id}/latest.svg?v={version}",
            "playerImageUrl": f"/api/sessions/{session.id}/latest-player.svg?v={version}",
            "evaluation": lines[0],
        })
        session.publish(payload)
        LOGGER.info("Session %s: %s to move, %s then %s", session.id, side_to_move, best_move, response_move)

    @staticmethod
    def _board_from_snapshot(snapshot: dict) -> chess.Board:
        board = chess.Board()
        for notation in snapshot.get("moves", []):
            if notation in {"1-0", "0-1", "1/2-1/2", "*"}:
                continue
            board.push_san(notation)
        pieces = snapshot.get("pieces") or []
        if pieces:
            expected = {
                chess.parse_square(item["square"]): (
                    item["type"].upper() if item["color"] == "w" else item["type"].lower()
                )
                for item in pieces
            }
            observed = {square: piece.symbol() for square, piece in board.piece_map().items()}
            if observed != expected:
                raise ValueError("Move history does not match the board")
        return board
