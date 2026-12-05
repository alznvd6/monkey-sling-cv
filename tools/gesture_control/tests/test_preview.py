from __future__ import annotations

import http.client
import json
import threading
import time
import unittest

from config import GestureConfig
from preview import (
    PREVIEW_PATH,
    PreviewHub,
    PreviewServer,
    annotate_frame,
    encode_jpeg,
)

try:  # OpenCV is optional for the pure unit tests.
    import cv2
    import numpy as np
except ImportError:  # pragma: no cover - exercised only in slim environments
    cv2 = None
    np = None


class HubTests(unittest.TestCase):
    def test_publish_and_wait_return_the_newest_frame(self) -> None:
        hub = PreviewHub()
        self.assertFalse(hub.active)
        hub.add_watcher()
        self.assertTrue(hub.active)

        hub.publish(b"first")
        version, frame = hub.wait(0, 0.1)
        self.assertEqual(frame, b"first")
        self.assertEqual(version, 1)

        hub.publish(b"second")
        _, frame = hub.wait(version, 0.1)
        self.assertEqual(frame, b"second")

        hub.remove_watcher()
        self.assertFalse(hub.active)

    def test_stop_releases_waiters(self) -> None:
        hub = PreviewHub()
        result = {}

        def wait() -> None:
            result["value"] = hub.wait(0, 5.0)

        thread = threading.Thread(target=wait)
        thread.start()
        time.sleep(0.05)
        hub.stop()
        thread.join(timeout=2.0)
        self.assertFalse(thread.is_alive())
        self.assertIsNone(result["value"][1])


class ServerTests(unittest.TestCase):
    def test_health_endpoint_and_mjpeg_stream(self) -> None:
        hub = PreviewHub()
        server = PreviewServer(hub, "127.0.0.1", 0)
        server.start()
        self.assertIn(str(server.port), server.url)
        try:
            connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=3)
            connection.request("GET", "/health")
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            payload = json.loads(response.read().decode())
            self.assertTrue(payload["ok"])
            connection.close()

            hub.publish(b"\xff\xd8fake-jpeg\xff\xd9")
            stream = http.client.HTTPConnection("127.0.0.1", server.port, timeout=3)
            stream.request("GET", PREVIEW_PATH)
            live = stream.getresponse()
            self.assertEqual(live.status, 200)
            self.assertIn("multipart/x-mixed-replace", live.getheader("Content-Type"))
            # The header and body can arrive in separate socket reads.
            payload = b""
            deadline = time.monotonic() + 2.0
            while b"fake-jpeg" not in payload and time.monotonic() < deadline:
                payload += live.read1(4096)
            self.assertIn(b"fake-jpeg", payload)
            stream.close()
        finally:
            server.stop()

    def test_stop_ends_an_active_stream(self) -> None:
        hub = PreviewHub()
        server = PreviewServer(hub, "127.0.0.1", 0)
        server.start()
        stream = http.client.HTTPConnection("127.0.0.1", server.port, timeout=3)
        try:
            hub.publish(b"\xff\xd8fake-jpeg\xff\xd9")
            stream.request("GET", PREVIEW_PATH)
            response = stream.getresponse()
            self.assertEqual(response.status, 200)
            payload = b""
            deadline = time.monotonic() + 2.0
            while b"fake-jpeg" not in payload and time.monotonic() < deadline:
                payload += response.read1(4096)
            self.assertIn(b"fake-jpeg", payload)
            # Stopping the hub must end the watcher's loop instead of letting it
            # re-send the last frame forever; EOF proves the handler returned.
            server.stop()
            tail = response.read()
            self.assertNotIn(b"fake-jpeg", tail)
        finally:
            stream.close()
            server.stop()

    def test_unknown_path_is_not_found(self) -> None:
        hub = PreviewHub()
        server = PreviewServer(hub, "127.0.0.1", 0)
        server.start()
        try:
            connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=3)
            connection.request("GET", "/secrets")
            response = connection.getresponse()
            self.assertEqual(response.status, 404)
            connection.close()
        finally:
            server.stop()


@unittest.skipUnless(cv2 is not None and np is not None, "OpenCV not installed")
class EncodingTests(unittest.TestCase):
    def test_encode_downscales_and_returns_jpeg(self) -> None:
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        frame[:, :, 1] = 180
        jpeg = encode_jpeg(frame, GestureConfig())
        self.assertIsNotNone(jpeg)
        assert jpeg is not None
        self.assertTrue(jpeg.startswith(b"\xff\xd8"))
        decoded = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
        self.assertLessEqual(decoded.shape[1], GestureConfig().preview_max_width)

    def test_annotate_draws_without_mutating_shape(self) -> None:
        from tests.helpers import FIST, real_hand
        from gesture_core import GestureProcessor

        processor = GestureProcessor()
        processor.update("Closed_Fist", 0.9, real_hand(FIST), 640, 480, 1.0)
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        before = frame.shape
        annotate_frame(frame, processor.snapshot(), processor, "camera 0")
        self.assertEqual(frame.shape, before)
        self.assertGreater(int(frame.sum()), 0)


if __name__ == "__main__":
    unittest.main()
