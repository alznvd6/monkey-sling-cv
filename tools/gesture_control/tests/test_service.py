from __future__ import annotations

import asyncio
import json
import logging
import unittest
from dataclasses import replace

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from config import CLOSED_FIST, IDLE, PULLING, RELEASE, GestureConfig
from gesture_core import GestureEvent, GestureSnapshot
from gesture_service import GestureService


def make_snapshot(phase: str = PULLING, **overrides) -> GestureSnapshot:
    values = dict(
        phase=phase,
        hand_present=True,
        gesture=CLOSED_FIST,
        confidence=0.88,
        power=0.6,
        steering_x=-0.3,
        steering_y=0.0,
        calibrated=phase == PULLING,
        baseline_span=150.0 if phase == PULLING else None,
        centered=True,
        release_count=0,
        cancel_count=0,
        calibration_message="test",
    )
    values.update(overrides)
    return GestureSnapshot(**values)


class FakeWorker:
    error = None

    def __init__(self) -> None:
        self.reset_count = 0
        self.calibrate_count = 0
        self.stopped = False
        self._snapshot_sink = lambda snapshot: None
        self._event_sink = lambda event: None
        self._status_sink = lambda level, message: None
        self._fatal_sink = lambda message: None

    def bind(self, snapshot_sink, event_sink, status_sink, fatal_sink) -> None:
        self._snapshot_sink = snapshot_sink
        self._event_sink = event_sink
        self._status_sink = status_sink
        self._fatal_sink = fatal_sink

    def start(self) -> None:
        pass

    def wait_ready(self, timeout: float) -> bool:
        return True

    def request_reset(self) -> None:
        self.reset_count += 1

    def request_calibrate(self) -> None:
        self.calibrate_count += 1

    def stop(self) -> None:
        self.stopped = True

    def join(self, timeout=None) -> None:
        pass

    def publish(self, snapshot: GestureSnapshot) -> None:
        self._snapshot_sink(snapshot)

    def release(self, power: float = 0.8, steering_x: float = 0.25) -> None:
        self._snapshot_sink(make_snapshot(RELEASE))
        self._event_sink(
            GestureEvent("RELEASE", power=power, steering_x=steering_x, steering_y=0.0)
        )


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        logging.disable(logging.CRITICAL)
        self.worker = FakeWorker()
        config = replace(
            GestureConfig(),
            server_host="127.0.0.1",
            server_port=0,
            state_hz=50.0,
            allowed_origins=("http://127.0.0.1:5173",),
            # Exercise the real preview lifecycle on an ephemeral port; no
            # frames are encoded until a browser connects to the stream.
            preview_enabled=True,
            preview_port=0,
        )
        self.service = GestureService(config, worker=self.worker)
        self.task = asyncio.create_task(self.service.run())
        await self.service.wait_until_serving()
        self.uri = f"ws://127.0.0.1:{self.service.bound_port}"

    async def asyncTearDown(self) -> None:
        self.service.request_stop()
        await asyncio.wait_for(self.task, 5)
        logging.disable(logging.NOTSET)

    async def recv_type(self, socket, kind: str, timeout: float = 2.0) -> dict:
        while True:
            raw = await asyncio.wait_for(socket.recv(), timeout)
            message = json.loads(raw)
            if message.get("type") == kind:
                return message

    async def test_hello_state_and_monotonic_sequence(self) -> None:
        self.worker.publish(make_snapshot(IDLE))
        async with connect(self.uri, origin="http://127.0.0.1:5173", proxy=None) as socket:
            hello = await self.recv_type(socket, "hello")
            self.assertEqual(hello["version"], 1)
            self.assertEqual(hello["service"], "monkey-sling-gesture")
            self.assertNotIn("seq", hello)
            self.assertIn("127.0.0.1", hello["previewUrl"])
            self.assertTrue(hello["previewUrl"].endswith("/preview.mjpg"))

            first = await self.recv_type(socket, "state")
            second = await self.recv_type(socket, "state")
            self.assertEqual(first["phase"], IDLE)
            self.assertGreater(second["seq"], first["seq"])
            self.assertFalse(first["calibrated"])
            self.assertFalse(first["calibrating"])
            self.assertEqual(first["depthRatio"], 1.0)
            self.assertIn("fps", first)
            self.assertIn("processingMs", first)
            self.assertEqual(first["interaction"], "IDLE")
            self.assertAlmostEqual(first["handX"], 0.5)
            self.assertNotIn("landmarks", first)
            self.assertNotIn("frame", first)

            self.worker.release()
            release = await self.recv_type(socket, "release")
            after = await self.recv_type(socket, "state")
            self.assertGreater(release["seq"], second["seq"])
            self.assertGreater(after["seq"], release["seq"])
            self.assertAlmostEqual(release["power"], 0.8)
            self.assertAlmostEqual(release["steeringX"], 0.25)
            self.assertEqual(after["phase"], RELEASE)

    async def test_bad_origin_is_closed_with_1008(self) -> None:
        async with connect(self.uri, origin="https://evil.example", proxy=None) as socket:
            with self.assertRaises(ConnectionClosed) as caught:
                await socket.recv()
            self.assertEqual(caught.exception.rcvd.code, 1008)
            self.assertIn("origin", caught.exception.rcvd.reason)

    async def test_reset_command_is_forwarded(self) -> None:
        self.worker.publish(make_snapshot())
        async with connect(self.uri, origin="http://127.0.0.1:5173", proxy=None) as socket:
            await self.recv_type(socket, "hello")
            await socket.send(json.dumps({"version": 1, "type": "reset"}))
            for _ in range(50):
                if self.worker.reset_count:
                    break
                await asyncio.sleep(0.01)
            self.assertEqual(self.worker.reset_count, 1)

    async def test_calibrate_command_is_forwarded(self) -> None:
        self.worker.publish(make_snapshot())
        async with connect(self.uri, origin="http://127.0.0.1:5173", proxy=None) as socket:
            await self.recv_type(socket, "hello")
            await socket.send(json.dumps({"version": 1, "type": "calibrate"}))
            for _ in range(50):
                if self.worker.calibrate_count:
                    break
                await asyncio.sleep(0.01)
            self.assertEqual(self.worker.calibrate_count, 1)
            self.assertEqual(self.worker.reset_count, 0)

    async def test_malformed_command_closes_with_1008(self) -> None:
        async with connect(self.uri, origin="http://127.0.0.1:5173", proxy=None) as socket:
            await self.recv_type(socket, "hello")
            await socket.send('{"version":1,"type":"launch"}')
            with self.assertRaises(ConnectionClosed) as caught:
                while True:
                    await socket.recv()
            self.assertEqual(caught.exception.rcvd.code, 1008)

    async def test_last_disconnect_resets_the_camera_state(self) -> None:
        self.worker.publish(make_snapshot())
        async with connect(self.uri, origin="http://127.0.0.1:5173", proxy=None) as socket:
            await self.recv_type(socket, "hello")
        for _ in range(50):
            if self.worker.reset_count:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(self.worker.reset_count, 1)

    async def test_new_browser_replaces_old_connection(self) -> None:
        first = await connect(self.uri, origin="http://127.0.0.1:5173", proxy=None)
        await self.recv_type(first, "hello")
        second = await connect(self.uri, origin="http://127.0.0.1:5173", proxy=None)
        try:
            await self.recv_type(second, "hello")
            with self.assertRaises(ConnectionClosed) as caught:
                while True:
                    await first.recv()
            self.assertEqual(caught.exception.rcvd.code, 1013)
        finally:
            await first.close()
            await second.close()


if __name__ == "__main__":
    unittest.main()
