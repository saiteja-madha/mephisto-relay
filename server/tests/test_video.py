import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock

import chess
import imageio_ffmpeg

from server.app import create_app
from server.video import DEMO_POSITIONS, create_test_app, player_video_event, render_frame, SIZE


class VideoTests(unittest.TestCase):
    def verify_stream(self, client, stream_id, theme="wikipedia", player_only=False):
        mode = "player/" if player_only else ""
        prefix = f"/stream/{stream_id}/{theme}/{mode}"
        response = client.get(prefix + "index.m3u8")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"#EXTM3U", response.data)
        segment_name = [line for line in response.text.splitlines() if line.endswith(".m4s")][-1]
        init = client.get(prefix + "init.mp4")
        self.assertEqual(init.status_code, 200)
        segment = client.get(prefix + segment_name)
        self.assertEqual(segment.status_code, 200)
        self.assertEqual(segment.mimetype, "video/mp4")
        with tempfile.NamedTemporaryFile(suffix=".mp4") as file:
            file.write(init.data + segment.data)
            file.flush()
            frame = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-i", file.name,
                                    "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                                   check=True, capture_output=True, timeout=10)
            self.assertEqual(len(frame.stdout), SIZE * (SIZE + 36) * 3)
            return frame.stdout

    def test_standalone_demo_has_playable_hls(self):
        app = create_test_app()
        self.addCleanup(app.extensions["mephisto_video"].close)
        client = app.test_client()
        with client.get("/watch/test") as page:
            self.assertEqual(page.status_code, 200)
        self.assertEqual(client.get("/watch/missing").status_code, 404)
        self.verify_stream(client, "test")

    def test_relay_stream_uses_current_position_and_stops(self):
        app = create_app(start_monitor=False)
        self.addCleanup(app.extensions["mephisto_video"].close)
        monitor = app.extensions["mephisto_monitor"]
        monitor.start_session = Mock()
        client = app.test_client()
        with client.get("/") as dashboard:
            self.assertIn(b"Open live video in Picture in Picture", dashboard.data)
        response = client.post("/api/sessions", json={"gameId": "123", "color": "black"})
        self.assertEqual(response.status_code, 201)
        session_id = response.json["sessionId"]
        with client.get(response.json["videoUrl"]) as watch:
            self.assertEqual(watch.status_code, 200)
        session = app.extensions["mephisto_registry"].get(session_id)

        fen, primary, response_move = DEMO_POSITIONS[0]
        monitor._publish_analysis(session, chess.Board(fen), fen,
                                  {"bestmove": primary, "threat": response_move})
        first = session.video_snapshot()
        self.assertEqual(player_video_event(first)["type"], "waiting")
        first_video = self.verify_stream(client, session_id)
        session.publish_position({"type": "position", "fen": DEMO_POSITIONS[1][0], "playerColor": "black"})
        current = session.video_snapshot()
        self.assertEqual(current["type"], "position")
        self.assertEqual(session.latest_event["type"], "analysis")
        self.assertNotEqual(render_frame(first), render_frame(current))
        self.assertEqual(len(render_frame(current)), SIZE * (SIZE + 36) * 3)
        fen, primary, response_move = DEMO_POSITIONS[1]
        monitor._publish_analysis(session, chess.Board(fen), fen,
                                  {"bestmove": primary, "threat": response_move})
        self.assertEqual(player_video_event(session.video_snapshot())["responseMove"], "(none)")
        self.verify_stream(client, session_id, "neo", player_only=True)
        time.sleep(2.2)  # Wait for a complete HLS segment of the new position.
        self.assertNotEqual(first_video, self.verify_stream(client, session_id))
        stream = app.extensions["mephisto_video"].streams[(session_id, "wikipedia", False)]
        self.assertEqual(client.delete(f"/api/sessions/{session_id}").status_code, 204)
        stream.thread.join(timeout=5)
        self.assertFalse(stream.thread.is_alive())
        self.assertEqual(client.get(f"/stream/{session_id}/wikipedia/index.m3u8").status_code, 404)
