#!/usr/bin/env python3
"""Localhost gesture service for Monkey Sling.

The browser never opens the webcam. This process owns the camera, runs the
MediaPipe recognizer, applies the state machine, and broadcasts versioned state
over ws://127.0.0.1:8765. Camera frames and landmarks never cross the socket.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import queue
import signal
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Callable, Protocol

from calibration import CalibrationProfile, load_profile, save_profile
from config import (
    DEFAULT_MODEL_PATH,
    GestureConfig,
    IDLE,
    PULLING,
    env_origins,
)
from preview import PREVIEW_PATH, PreviewHub, PreviewServer, start_preview_server
from gesture_core import GestureEvent, GestureProcessor, GestureSnapshot
from protocol import (
    PROTOCOL_VERSION,
    ProtocolError,
    cancel_message,
    encode,
    hello_message,
    parse_client_message,
    release_message,
    state_message,
    status_message,
)

LOGGER = logging.getLogger("monkey-sling-gesture")

SnapshotSink = Callable[[GestureSnapshot], None]
EventSink = Callable[[GestureEvent], None]
StatusSink = Callable[[str, str], None]
FatalSink = Callable[[str], None]


class ServiceError(RuntimeError):
    """The service cannot start; the message is safe to show to the user."""


class GestureWorker(Protocol):
    error: str | None

    def bind(
        self,
        snapshot_sink: SnapshotSink,
        event_sink: EventSink,
        status_sink: StatusSink,
        fatal_sink: FatalSink,
    ) -> None: ...

    def start(self) -> None: ...

    def wait_ready(self, timeout: float) -> bool: ...

    def request_reset(self) -> None: ...

    def request_calibrate(self) -> None: ...

    def stop(self) -> None: ...

    def join(self, timeout: float | None = None) -> None: ...


class VisionWorker(threading.Thread):
    """Owns OpenCV + MediaPipe; only this thread touches them."""

    def __init__(self, config: GestureConfig, model_path: Path) -> None:
        super().__init__(name="monkey-sling-vision", daemon=True)
        self.config = config
        self.model_path = model_path
        self.error: str | None = None
        self._profile: CalibrationProfile | None = load_profile(
            Path(config.calibration_path)
        )
        self._processor = GestureProcessor(config, self._profile)
        self._ready = threading.Event()
        # Never name this `_stop`: Thread._stop() is private stdlib API that
        # join() calls, and an Event instance shadows it with a TypeError.
        self._stop_event = threading.Event()
        self._reset = threading.Event()
        self._calibrate = threading.Event()
        self._snapshot_sink: SnapshotSink = lambda snapshot: None
        self._event_sink: EventSink = lambda event: None
        self._status_sink: StatusSink = lambda level, message: None
        self._fatal_sink: FatalSink = lambda message: None
        self._preview_hub: PreviewHub | None = None
        self._preview_last = 0.0
        self.camera_info = None
        self.camera_label = ""

    def bind_preview(self, hub: PreviewHub | None) -> None:
        self._preview_hub = hub

    def bind(
        self,
        snapshot_sink: SnapshotSink,
        event_sink: EventSink,
        status_sink: StatusSink,
        fatal_sink: FatalSink,
    ) -> None:
        self._snapshot_sink = snapshot_sink
        self._event_sink = event_sink
        self._status_sink = status_sink
        self._fatal_sink = fatal_sink

    def wait_ready(self, timeout: float) -> bool:
        return self._ready.wait(timeout)

    def request_reset(self) -> None:
        self._reset.set()

    def request_calibrate(self) -> None:
        self._calibrate.set()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        from vision import (
            CameraUnavailableError,
            VisionUnavailableError,
            build_recognizer,
            open_camera,
        )

        from vision import camera_info

        capture = None
        recognizer = None
        try:
            capture = open_camera(self.config)
            recognizer = build_recognizer(self.model_path, self.config)
            self.camera_info = camera_info(capture, self.config)
            info = self.camera_info
            self.camera_label = (
                f"camera {self.config.camera_index} - "
                f"{info.width}x{info.height} @ {info.fps:.0f} fps (mirrored)"
            )
            self._ready.set()
            self._status_sink("info", "Camera and gesture model ready")
            requested = (self.config.frame_width, self.config.frame_height)
            if (info.width, info.height) != requested:
                self._status_sink(
                    "info",
                    f"Camera negotiated {info.width}x{info.height} "
                    f"instead of {requested[0]}x{requested[1]}",
                )
            if self._profile is not None:
                self._status_sink(
                    "info",
                    "Loaded saved three-axis calibration"
                    if self._profile.measured
                    else "Loaded calibration file (unmeasured ranges)",
                )
            self._loop(capture, recognizer)
        except (CameraUnavailableError, VisionUnavailableError) as exc:
            self.error = str(exc)
        except Exception as exc:  # keep the service terminal error actionable
            self.error = f"gesture vision failed: {exc}"
        finally:
            if recognizer is not None:
                try:
                    recognizer.close()
                except Exception:
                    pass
            if capture is not None:
                capture.release()
            self._ready.set()
            if self.error:
                LOGGER.error(self.error)
                self._status_sink("error", self.error)
                self._fatal_sink(self.error)

    def _loop(self, capture, recognizer) -> None:
        import cv2

        failures = 0
        recognition_failures = 0
        last_timestamp = 0
        last_frame_at = time.monotonic()
        fps = 0.0
        while not self._stop_event.is_set():
            now = time.monotonic()
            if self._reset.is_set():
                self._reset.clear()
                self._publish(self._processor.reset(now))
            if self._calibrate.is_set():
                self._calibrate.clear()
                self._publish(self._processor.start_calibration(now))

            ok, frame = capture.read()
            if not ok:
                failures += 1
                if failures >= 30:
                    raise RuntimeError("camera stopped returning frames")
                time.sleep(0.05)
                continue
            failures = 0

            frame_at = time.monotonic()
            interval = frame_at - last_frame_at
            last_frame_at = frame_at
            if interval > 0:
                fps = fps + 0.2 * (1.0 / interval - fps) if fps else 1.0 / interval

            started = time.perf_counter()
            frame = cv2.flip(frame, 1)
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            timestamp = max(last_timestamp + 1, int(time.monotonic() * 1000))
            last_timestamp = timestamp

            try:
                gesture, score, landmarks = _read(
                    recognizer, rgb, timestamp, self.config
                )
            except Exception as exc:
                # Skip the frame without feeding a false "no hand" observation
                # to the state machine: a missed release/cancel here would be
                # less safe than one dropped frame. Sustained failure still
                # stops the service with an actionable error.
                recognition_failures += 1
                if recognition_failures == 1:
                    LOGGER.warning("skipped a recognition frame: %s", exc)
                if recognition_failures >= self.config.recognition_error_limit:
                    raise RuntimeError(
                        f"gesture recognition failed {recognition_failures} "
                        f"frames in a row: {exc}"
                    ) from exc
                continue
            recognition_failures = 0
            events = self._processor.update(
                gesture,
                score,
                landmarks,
                frame.shape[1],
                frame.shape[0],
                time.monotonic(),
            )
            processing_ms = (time.perf_counter() - started) * 1000.0
            self._processor.record_performance(fps, processing_ms)
            self._publish(events)
            self._publish_preview(frame, frame_at)

    def _publish_preview(self, frame, now: float) -> None:
        """Annotate and encode only while a browser is watching the stream."""
        hub = self._preview_hub
        if hub is None or not hub.active:
            return
        if now - self._preview_last < self.config.preview_interval:
            return
        self._preview_last = now
        from preview import annotate_frame, encode_jpeg

        annotate_frame(
            frame, self._processor.snapshot(), self._processor, self.camera_label
        )
        jpeg = encode_jpeg(frame, self.config)
        if jpeg is not None:
            hub.publish(jpeg)

    def _publish(self, events: list[GestureEvent]) -> None:
        # Persist a completed guided calibration before reporting its result so
        # the next pull already uses the measured ranges.
        measured = self._processor.consume_calibration_result()
        if measured is not None:
            if save_profile(Path(self.config.calibration_path), measured):
                self._status_sink(
                    "info",
                    "Three-axis calibration saved to "
                    f"{Path(self.config.calibration_path).name}",
                )
            else:
                self._status_sink(
                    "error",
                    "Could not save calibration; using it for this session only",
                )
            self._processor.set_profile(measured)

        # Store state before events so a broadcaster that drains events first
        # still reports the post-release/cancel phase in the same tick.
        self._snapshot_sink(self._processor.snapshot())
        for event in events:
            self._event_sink(event)
            LOGGER.info(
                "%s power=%.3f steeringX=%.3f steeringY=%.3f reason=%s",
                event.event,
                event.power,
                event.steering_x,
                event.steering_y,
                event.reason,
            )


def _read(recognizer, rgb, timestamp: int, config: GestureConfig):
    from vision import read_observation

    return read_observation(rgb, recognizer, timestamp, config)


class GestureService:
    """Broadcasts the latest gesture state to at most one local browser."""

    def __init__(
        self,
        config: GestureConfig,
        model_path: Path = DEFAULT_MODEL_PATH,
        worker: GestureWorker | None = None,
    ) -> None:
        self.config = config
        self.model_path = model_path
        self._worker = worker or VisionWorker(config, model_path)
        self._worker.bind(
            self._publish_snapshot,
            self._publish_event,
            self._publish_status,
            self._on_fatal,
        )
        self._snapshot_lock = threading.Lock()
        self._latest_snapshot: GestureSnapshot | None = None
        self._events: queue.Queue[GestureEvent] = queue.Queue()
        self._statuses: queue.Queue[tuple[str, str]] = queue.Queue()
        self._stop = threading.Event()
        self._fatal_error: str | None = None
        self._clients: dict = {}
        self._seq = 0
        self._server = None
        self._server_ready = asyncio.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._preview_hub: PreviewHub | None = None
        self._preview_server: PreviewServer | None = None
        self._preview_url: str | None = None

    # ------------------------------------------------------------- worker sinks
    def _publish_snapshot(self, snapshot: GestureSnapshot) -> None:
        with self._snapshot_lock:
            self._latest_snapshot = snapshot

    def _publish_event(self, event: GestureEvent) -> None:
        self._events.put(event)

    def _publish_status(self, level: str, message: str) -> None:
        self._statuses.put((level, message))

    def _on_fatal(self, message: str) -> None:
        self._fatal_error = message
        self._stop.set()

    # ---------------------------------------------------------------- lifecycle
    def request_stop(self) -> None:
        self._stop.set()

    @property
    def fatal_error(self) -> str | None:
        return self._fatal_error

    @property
    def preview_url(self) -> str | None:
        return self._preview_url

    def _stop_preview(self) -> None:
        if self._preview_server is not None:
            self._preview_server.stop()
            self._preview_server = None
        self._preview_hub = None
        self._preview_url = None

    @property
    def bound_port(self) -> int:
        if self._server is None or not self._server.sockets:
            return 0
        return int(self._server.sockets[0].getsockname()[1])

    async def wait_until_serving(self, timeout: float = 10.0) -> None:
        await asyncio.wait_for(self._server_ready.wait(), timeout)

    def prepare(self) -> None:
        self._worker.start()
        if not self._worker.wait_ready(15.0):
            self._worker.stop()
            raise ServiceError("camera/model initialization timed out")
        if self._worker.error:
            raise ServiceError(self._worker.error)

    async def run(self) -> None:
        from websockets.asyncio.server import serve

        self._loop = asyncio.get_running_loop()
        hub, preview = start_preview_server(self.config, LOGGER.info)
        self._preview_hub = hub
        self._preview_server = preview
        self._preview_url = preview.url if preview is not None else None
        bind_preview = getattr(self._worker, "bind_preview", None)
        if callable(bind_preview):
            bind_preview(hub)
        try:
            await asyncio.to_thread(self.prepare)
        except Exception:
            self._stop_preview()
            raise
        async with serve(
            self._handle_connection,
            self.config.server_host,
            self.config.server_port,
            max_size=self.config.max_client_message_bytes,
            compression=None,
            server_header=None,
        ) as server:
            self._server = server
            self._server_ready.set()
            LOGGER.info(
                "listening on ws://%s:%s (protocol v%s)",
                self.config.server_host,
                self.bound_port,
                PROTOCOL_VERSION,
            )
            broadcaster = asyncio.create_task(self._broadcast_loop())
            try:
                while not self._stop.is_set():
                    await asyncio.sleep(0.2)
            finally:
                broadcaster.cancel()
                try:
                    await broadcaster
                except asyncio.CancelledError:
                    pass
                self._worker.stop()
                await asyncio.to_thread(self._worker.join, 2.0)
                if self._worker.error:
                    self._fatal_error = self._worker.error
                self._stop_preview()
                LOGGER.info("gesture service stopped")

    # ------------------------------------------------------------------ clients
    async def _handle_connection(self, connection) -> None:
        origin = connection.request.headers.get("Origin")
        if origin is not None and origin not in self.config.allowed_origins:
            LOGGER.warning("rejected WebSocket origin %s", origin)
            await connection.close(1008, "origin not allowed")
            return

        for other in list(self._clients):
            if other is not connection:
                await other.close(1013, "replaced by a newer browser connection")

        hello = encode(
            hello_message(
                self.config.camera_index,
                preview_url=self._preview_url,
                camera=getattr(self._worker, "camera_info", None),
            )
        )
        try:
            await connection.send(hello)
        except Exception:
            return
        self._clients[connection] = asyncio.Lock()
        LOGGER.info("browser connected")
        try:
            async for raw in connection:
                try:
                    command = parse_client_message(
                        raw, self.config.max_client_message_bytes
                    )
                except ProtocolError as exc:
                    await connection.close(1008, str(exc)[:120])
                    return
                if command["type"] == "reset":
                    self._worker.request_reset()
                    LOGGER.info("recalibration requested by browser")
                elif command["type"] == "calibrate":
                    self._worker.request_calibrate()
                    LOGGER.info("three-axis calibration requested by browser")
        except Exception:
            pass
        finally:
            self._clients.pop(connection, None)
            if not self._clients:
                # Never leave the camera process pulling after the game closes.
                self._worker.request_reset()
            LOGGER.info("browser disconnected")

    async def _broadcast_loop(self) -> None:
        interval = self.config.state_interval
        while True:
            await asyncio.sleep(interval)
            await self._broadcast_tick()

    async def _broadcast_tick(self) -> None:
        if not self._clients:
            # Do not burn sequence numbers with nobody listening.
            while not self._statuses.empty():
                self._statuses.get_nowait()
            while not self._events.empty():
                self._events.get_nowait()
            return

        while not self._statuses.empty():
            level, message = self._statuses.get_nowait()
            await self._send_all(status_message(self._next_seq(), level, message))

        while not self._events.empty():
            event = self._events.get_nowait()
            if event.event == "RELEASE":
                message = release_message(
                    self._next_seq(),
                    event.power,
                    event.steering_x,
                    event.steering_y,
                )
            else:
                message = cancel_message(self._next_seq(), event.reason)
            await self._send_all(message)

        with self._snapshot_lock:
            snapshot = self._latest_snapshot
        if snapshot is not None:
            await self._send_all(state_message(self._next_seq(), snapshot))

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    async def _send_all(self, message: dict) -> None:
        text = encode(message)
        for connection, lock in list(self._clients.items()):
            try:
                async with lock:
                    await connection.send(text)
            except Exception:
                self._clients.pop(connection, None)
                try:
                    await connection.close()
                except Exception:
                    pass


def _install_stop_handlers(service: GestureService) -> None:
    for name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            signal.signal(sig, lambda *_: service.request_stop())
        except (ValueError, OSError):
            # Signal handlers can only be installed from the main thread.
            pass


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Monkey Sling localhost gesture service (OpenCV + MediaPipe)"
    )
    defaults = GestureConfig()
    parser.add_argument("--camera", type=int, default=defaults.camera_index)
    parser.add_argument("--host", default=defaults.server_host)
    parser.add_argument("--port", type=int, default=defaults.server_port)
    parser.add_argument(
        "--origin",
        action="append",
        default=None,
        help="allowed browser origin (repeatable; default Vite dev/preview ports)",
    )
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL_PATH)
    parser.add_argument(
        "--preview-port",
        type=int,
        default=defaults.preview_port,
        help="loopback MJPEG preview port (0 disables the preview)",
    )
    parser.add_argument(
        "--log-level",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        default="INFO",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print(
            "Refusing to bind a non-loopback host. The gesture bridge is local "
            "only; use 127.0.0.1.",
            file=sys.stderr,
        )
        return 2

    origins = tuple(args.origin) if args.origin else env_origins()
    config = replace(
        GestureConfig(),
        camera_index=args.camera,
        server_host=args.host,
        server_port=args.port,
        allowed_origins=origins,
        preview_enabled=args.preview_port != 0,
        preview_port=args.preview_port or GestureConfig().preview_port,
    )
    if not args.model.is_file():
        print(
            f"Gesture model missing: {args.model}\n"
            "Run `python download_model.py` in tools/gesture_control.",
            file=sys.stderr,
        )
        return 2

    service = GestureService(config, args.model)
    _install_stop_handlers(service)
    print(
        "Starting Monkey Sling gesture service\n"
        f"  camera: {args.camera} ({config.frame_width}x{config.frame_height})\n"
        f"  address: ws://{args.host}:{args.port}\n"
        f"  preview: {'http://' + args.host + ':' + str(args.preview_port) + PREVIEW_PATH if config.preview_enabled else 'disabled'}\n"
        f"  protocol: v{PROTOCOL_VERSION}\n"
        f"  origins: {', '.join(origins)}\n"
        f"  calibration: {config.calibration_path}\n"
        "  Press Ctrl+C to stop.",
        flush=True,
    )
    try:
        asyncio.run(service.run())
    except KeyboardInterrupt:
        service.request_stop()
    except ServiceError as exc:
        print(f"Gesture service failed to start: {exc}", file=sys.stderr)
        return 2
    if service.fatal_error:
        print(f"Gesture service stopped after an error: {service.fatal_error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
