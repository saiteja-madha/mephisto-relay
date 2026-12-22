"""Server-rendered HLS video for Safari Picture in Picture."""
import atexit
from functools import lru_cache
import logging
import math
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import threading
import time

from flask import Flask, Response, abort, send_from_directory, url_for

from .svg_renderer import _display_square, _pieces_from_fen, validate_piece_theme

STATIC = Path(__file__).parent / "static"
PIECES = Path(__file__).resolve().parents[1] / "mobile" / "assets" / "piece-themes"
SIZE = 480
SQUARE = 56
MARGIN = 16
FPS = 5
IDLE_SECONDS = 90
LOGGER = logging.getLogger(__name__)

# Fixed independent snapshots simulate changing positions without a chess engine.
DEMO_POSITIONS = (
    ("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", "e2e4", "e7e5"),
    ("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1", "e7e5", "g1f3"),
    ("rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2", "g1f3", "b8c6"),
    ("rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2", "b8c6", "f1b5"),
)


def demo_frame():
    tick = int(time.monotonic())
    fen, primary, response = DEMO_POSITIONS[(tick // 3) % len(DEMO_POSITIONS)]
    return {"type": "analysis", "fen": fen, "playerColor": "white", "primaryMove": primary,
            "responseMove": response, "label": f"TEST MODE  |  {time.strftime('%H:%M:%S')}"}


def player_video_event(event):
    if event.get("type") not in {"position", "analysis"} or not event.get("fen"):
        return event
    side_to_move = event["fen"].split()[1]
    if side_to_move != event["playerColor"][0]:
        return {"type": "waiting", "label": "Waiting for opponent…"}
    return {**event, "responseMove": "(none)"}


@lru_cache(maxsize=168)
def piece_image(theme, piece):
    from PIL import Image
    with Image.open(PIECES / theme / f"{piece}.png") as image:
        return image.convert("RGBA").resize((SQUARE - 4, SQUARE - 4), Image.Resampling.LANCZOS)


def render_frame(event, theme="wikipedia"):
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGBA", (SIZE, SIZE + 36), "#1b1c20")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=14)
    title_font = ImageFont.load_default(size=20)
    orientation = event.get("playerColor", "white")
    fen = event.get("fen")
    if not fen or event.get("type") not in {"analysis", "position"}:
        status = {"connecting": "Connecting to game…", "monitoring": "Waiting for position…",
                  "reconnecting": "Reconnecting to game…", "analysis-error": "Analysis unavailable",
                  "stopped": "Monitoring stopped"}.get(event.get("type"), "Waiting for position…")
        draw.text((SIZE // 2, SIZE // 2), event.get("label", status),
                  fill="white", font=title_font, anchor="mm")
        return image.convert("RGB").tobytes()

    for row in range(8):
        for column in range(8):
            x, y = MARGIN + column * SQUARE, MARGIN + row * SQUARE
            draw.rectangle((x, y, x + SQUARE - 1, y + SQUARE - 1),
                           fill="#eed9b5" if (row + column) % 2 == 0 else "#b58863")
        rank = str(row + 1 if orientation == "black" else 8 - row)
        draw.text((8, MARGIN + (row + .5) * SQUARE), rank, anchor="mm", font=font, fill="white")
        file = chr(ord("h") - row if orientation == "black" else ord("a") + row)
        draw.text((MARGIN + (row + .5) * SQUARE, SIZE - 8), file, anchor="mm", font=font, fill="white")

    for piece, column, row in _pieces_from_fen(fen):
        if orientation == "black":
            column, row = 7 - column, 7 - row
        image.alpha_composite(piece_image(theme, piece),
                              (MARGIN + column * SQUARE + 2, MARGIN + row * SQUARE + 2))

    arrows = Image.new("RGBA", image.size)
    arrow_draw = ImageDraw.Draw(arrows)
    for move, color in ((event.get("responseMove"), (191, 0, 0, 145)),
                        (event.get("primaryMove"), (0, 77, 184, 160))):
        if not move or not re.fullmatch(r"[a-h][1-8][a-h][1-8][qrbn]?", move) or move[:2] == move[2:4]:
            continue
        start, end = [_display_square(square, orientation) for square in (move[:2], move[2:4])]
        x1, y1 = (MARGIN + (coordinate + .5) * SQUARE for coordinate in start)
        x2, y2 = (MARGIN + (coordinate + .5) * SQUARE for coordinate in end)
        distance = math.hypot(x2 - x1, y2 - y1)
        ux, uy = (x2 - x1) / distance, (y2 - y1) / distance
        bx, by = x2 - ux * 19, y2 - uy * 19
        arrow_draw.line((x1, y1, bx, by), fill=color, width=10)
        arrow_draw.polygon([(x2, y2), (bx - uy * 13, by + ux * 13),
                            (bx + uy * 13, by - ux * 13)], fill=color)
    image.alpha_composite(arrows)
    draw = ImageDraw.Draw(image)
    label = event.get("label") or ("Analyzing…" if event["type"] == "position" else "Live analysis")
    moves = "  ".join(move for move in (event.get("primaryMove"), event.get("responseMove"))
                      if move and move != "(none)")
    draw.text((10, SIZE + 18), label, font=font, fill="white", anchor="lm")
    draw.text((SIZE - 10, SIZE + 18), moves, font=title_font, fill="white", anchor="rm")
    return image.convert("RGB").tobytes()


class VideoStream:
    def __init__(self, source, theme, ended):
        self.source = source
        self.theme = theme
        self.ended = ended
        self.directory = TemporaryDirectory(prefix="mephisto-hls-")
        self.path = Path(self.directory.name)
        self.last_access = time.monotonic()
        self.stop = threading.Event()
        self.error = None
        self.thread = threading.Thread(target=self.run, daemon=True, name="mephisto-video")
        self.thread.start()

    def run(self):
        process = None
        try:
            import imageio_ffmpeg
            process = subprocess.Popen([
                imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error",
                "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{SIZE}x{SIZE + 36}",
                "-r", str(FPS), "-i", "pipe:0", "-an", "-c:v", "libx264",
                "-preset", "ultrafast", "-tune", "zerolatency", "-pix_fmt", "yuv420p",
                "-profile:v", "baseline", "-g", str(FPS), "-sc_threshold", "0",
                "-f", "hls", "-hls_time", "1", "-hls_list_size", "8",
                "-hls_segment_type", "fmp4", "-hls_fmp4_init_filename", "init.mp4",
                "-hls_flags", "delete_segments+independent_segments+temp_file+omit_endlist",
                "-hls_start_number_source", "epoch", "-hls_segment_filename", str(self.path / "segment-%d.m4s"),
                str(self.path / "index.m3u8"),
            ], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
            last_event = None
            next_frame = time.monotonic()
            while not self.stop.is_set() and not self.ended() and time.monotonic() - self.last_access < IDLE_SECONDS:
                event = self.source()
                if event != last_event:
                    frame = render_frame(event, self.theme)
                    last_event = event
                process.stdin.write(frame)
                next_frame += 1 / FPS
                self.stop.wait(max(0, next_frame - time.monotonic()))
        except Exception as exc:
            self.error = str(exc)
            LOGGER.exception("Video encoder failed")
        finally:
            if process is not None:
                try:
                    process.stdin.close()
                except OSError:
                    pass
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            self.stop.set()
            self.directory.cleanup()


class VideoStreams:
    def __init__(self):
        self.lock = threading.Lock()
        self.streams = {}

    def get(self, stream_id, theme, source, ended, start, player_only=False):
        with self.lock:
            self.streams = {key: stream for key, stream in self.streams.items()
                            if not stream.stop.is_set()}
            key = (stream_id, theme, player_only)
            stream = self.streams.get(key)
            if stream is None and start and not ended():
                stream = VideoStream(source, theme, ended)
                self.streams[key] = stream
            if stream:
                stream.last_access = time.monotonic()
            return stream

    def close(self):
        with self.lock:
            streams = list(self.streams.values())
            self.streams.clear()
        for stream in streams:
            stream.stop.set()
        for stream in streams:
            stream.thread.join(timeout=5)


def register_video_routes(app, registry=None):
    streams = VideoStreams()
    app.extensions["mephisto_video"] = streams
    atexit.register(streams.close)

    def source_for(stream_id):
        if stream_id == "test":
            return demo_frame, lambda: False
        session = registry.get(stream_id) if registry else None
        if session is None:
            abort(404)
        return session.video_snapshot, session.stopped.is_set

    @app.get("/watch/<stream_id>")
    def video_watch(stream_id):
        source_for(stream_id)
        return send_from_directory(STATIC, "watch.html")

    @app.get("/stream/<stream_id>/<theme>/<filename>", defaults={"player_only": False})
    @app.get("/stream/<stream_id>/<theme>/player/<filename>", defaults={"player_only": True})
    def video_media(stream_id, theme, filename, player_only):
        if filename not in {"index.m3u8", "init.mp4"} and not re.fullmatch(r"segment-\d+\.m4s", filename):
            abort(404)
        try:
            validate_piece_theme(theme)
        except ValueError:
            abort(400)
        source, ended = source_for(stream_id)
        if player_only:
            snapshot = source
            source = lambda: player_video_event(snapshot())
        playlist = filename == "index.m3u8"
        stream = streams.get(stream_id, theme, source, ended, playlist, player_only)
        if stream is None:
            abort(404)
        file = stream.path / filename
        if playlist:
            deadline = time.monotonic() + 12
            while not stream.stop.is_set() and time.monotonic() < deadline:
                if file.exists() and file.read_bytes().count(b"#EXTINF:") >= 3:
                    break
                time.sleep(.1)
        try:
            data = file.read_bytes()
        except FileNotFoundError:
            if playlist:
                return Response(stream.error or "Video stream is not ready", status=503)
            abort(404)
        return Response(data, mimetype="application/vnd.apple.mpegurl" if playlist else "video/mp4",
                        headers={"Cache-Control": "no-store"})


def create_test_app():
    app = Flask(__name__, static_folder=str(STATIC))
    register_video_routes(app)

    @app.get("/")
    def index():
        from flask import redirect
        return redirect(url_for("video_watch", stream_id="test"))

    return app


if __name__ == "__main__":
    create_test_app().run(host=os.environ.get("MEPHISTO_HOST", "127.0.0.1"),
                          port=int(os.environ.get("MEPHISTO_PORT", "8080")), threaded=True)
