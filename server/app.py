import atexit
import json
import logging
import os
from pathlib import Path
from queue import Empty

from flask import (
    Flask,
    Response,
    jsonify,
    request,
    send_from_directory,
    stream_with_context,
    url_for,
)

from .domain import normalize_game_target
from .svg_renderer import PIECE_THEMES, validate_piece_theme
from .engine_client import create_engine_from_environment
from .monitor import MonitoringSession, PlaywrightMonitor, SessionRegistry
from .video import register_video_routes

ROOT = Path(__file__).resolve().parents[1]
STATIC_DIR = Path(__file__).resolve().parent / "static"
LOGGER = logging.getLogger(__name__)


def create_app(start_monitor: bool = True) -> Flask:
    app = Flask(__name__, static_folder=str(STATIC_DIR), static_url_path="/static")
    registry = SessionRegistry()
    engine = create_engine_from_environment(os.environ)
    if hasattr(engine, "close"):
        atexit.register(engine.close)
    browser_mode = os.environ.get("MEPHISTO_BROWSER_MODE", "headless").lower()
    if browser_mode not in {"headless", "headed"}:
        raise ValueError("MEPHISTO_BROWSER_MODE must be 'headless' or 'headed'")
    monitor = PlaywrightMonitor(
        engine=engine,
        adapter_path=ROOT / "src" / "scripts" / "chesscom-adapter.js",
        profile_path=Path(os.environ.get(
            "MEPHISTO_BROWSER_PROFILE", ROOT / "server" / ".auth" / "chromium-profile"
        )).expanduser().resolve(),
        headless=browser_mode == "headless",
        poll_interval=float(os.environ.get("MEPHISTO_POLL_INTERVAL", "0.25")),
    )
    if start_monitor:
        atexit.register(monitor.close)
    app.extensions["mephisto_registry"] = registry
    app.extensions["mephisto_monitor"] = monitor
    register_video_routes(app, registry)

    if start_monitor:
        monitor.start()

    @app.after_request
    def add_api_headers(response):
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    def index():
        return send_from_directory(STATIC_DIR, "index.html")

    @app.get("/vendor/<path:filename>")
    def vendor(filename):
        if filename not in {"jquery.min.js", "chessboard/chessboard.min.js", "chessboard/chessboard.min.css"}:
            return "", 404
        return send_from_directory(ROOT / "lib", filename)

    @app.get("/assets/<path:filename>")
    def assets(filename):
        return send_from_directory(ROOT / "res", filename)

    @app.get("/api/piece-themes")
    def piece_themes():
        return jsonify(list(PIECE_THEMES.values()))

    @app.post("/api/sessions")
    def create_session():
        data = request.get_json(silent=True) or {}
        try:
            target = normalize_game_target(data.get("gameId"), data.get("color"))
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        session = MonitoringSession(target=target)
        registry.add(session)
        monitor.start_session(session)
        LOGGER.info(
            "Created session %s for game %s as %s",
            session.id,
            target.game_id,
            target.player_color,
        )
        return (
            jsonify(
                {
                    "sessionId": session.id,
                    "gameId": target.game_id,
                    "playerColor": target.player_color,
                    "opponentColor": target.opponent_color,
                    "eventsUrl": f"/api/sessions/{session.id}/events",
                    "videoUrl": url_for("video_watch", stream_id=session.id),
                }
            ),
            201,
        )

    @app.get("/api/sessions/<session_id>/events")
    def session_events(session_id):
        session = registry.get(session_id)
        if not session:
            return jsonify({"error": "session not found"}), 404
        subscriber = session.subscribe()

        @stream_with_context
        def generate():
            try:
                while True:
                    try:
                        event = subscriber.get(timeout=15)
                        yield f"event: {event.get('type', 'message')}\n"
                        yield f"data: {json.dumps(event, separators=(',', ':'))}\n\n"
                        if event.get("type") == "stopped":
                            break
                    except Empty:
                        yield ": heartbeat\n\n"
            finally:
                session.unsubscribe(subscriber)

        return Response(
            generate(),
            mimetype="text/event-stream",
            headers={
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    @app.get("/api/sessions/<session_id>/latest")
    def latest_analysis(session_id):
        """Return the newest session event for clients waking from suspension."""
        session = registry.get(session_id)
        if not session:
            return jsonify({"error": "session not found"}), 404
        with session.lock:
            event = dict(session.latest_event)
        event.setdefault("sessionId", session.id)
        event.setdefault("gameId", session.target.game_id)
        event.setdefault("playerColor", session.target.player_color)
        event.setdefault("opponentColor", session.target.opponent_color)
        return jsonify(event)

    @app.get("/api/sessions/<session_id>/latest.svg")
    def latest_image(session_id):
        session = registry.get(session_id)
        if not session:
            return jsonify({"error": "session not found"}), 404
        version = request.args.get("v", type=int)
        theme = request.args.get("pieceTheme")
        if theme is not None:
            try:
                validate_piece_theme(theme)
            except ValueError as exc:
                return jsonify({"error": str(exc)}), 400
        image = session.get_analysis_image(version, piece_theme=theme)
        if image is None:
            version_requested = version is not None
            message = (
                "analysis image version is no longer available"
                if version_requested
                else "analysis image is not ready"
            )
            return jsonify({"error": message}), 409 if version_requested else 404
        return Response(image, mimetype="image/svg+xml")

    @app.get("/api/sessions/<session_id>/latest-player.svg")
    def latest_player_image(session_id):
        session = registry.get(session_id)
        if not session:
            return jsonify({"error": "session not found"}), 404
        version = request.args.get("v", type=int)
        theme = request.args.get("pieceTheme")
        if theme is not None:
            try:
                validate_piece_theme(theme)
            except ValueError as exc:
                return jsonify({"error": str(exc)}), 400
        image = session.get_analysis_image(version, player_only=True, piece_theme=theme)
        if image is None:
            version_requested = version is not None
            message = (
                "analysis image version is no longer available"
                if version_requested
                else "analysis image is not ready"
            )
            return jsonify({"error": message}), 409 if version_requested else 404
        return Response(image, mimetype="image/svg+xml")

    @app.delete("/api/sessions/<session_id>")
    def stop_session(session_id):
        session = registry.stop(session_id)
        if not session:
            return jsonify({"error": "session not found"}), 404
        LOGGER.info("Stopping session %s", session_id)
        if not monitor.stop_session(session):
            return jsonify({"error": "Timed out closing the monitored game tab; try Stop again"}), 503
        return "", 204

    return app


if __name__ == "__main__":
    logging.basicConfig(
        level=getattr(
            logging,
            os.environ.get("MEPHISTO_LOG_LEVEL", "DEBUG").upper(),
            logging.DEBUG,
        ),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    create_app().run(
        host=os.environ.get("MEPHISTO_HOST", "127.0.0.1"),
        port=int(os.environ.get("MEPHISTO_PORT", "8080")),
        threaded=True,
        use_reloader=False,
    )
