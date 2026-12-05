"""Live camera preview for the game interface.

The browser embeds a standard MJPEG stream served on its own loopback port
(``http://127.0.0.1:8766/preview.mjpg``). This keeps the control WebSocket
numeric-only and privacy-preserving on the wire, while still showing the player
exactly the frame the recognizer sees, with landmarks, tracking box, gesture,
coordinates, depth, aim, power, and interaction state drawn on it.

Frames are only annotated and JPEG-encoded while at least one browser is
watching, so an unused preview costs nothing but a boolean check per frame.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

from config import (
    HAND_CONNECTIONS,
    IDLE,
    INTERACTION_GRABBED,
    INTERACTION_RELEASE,
    PULLING,
    RELEASE,
    GestureConfig,
)

BOUNDARY = "monkey-sling-frame"
PREVIEW_PATH = "/preview.mjpg"


class PreviewHub:
    """Thread-safe holder for the newest encoded frame plus watcher count."""

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._frame: bytes | None = None
        self._version = 0
        self._watchers = 0
        self._stopped = False

    @property
    def watchers(self) -> int:
        with self._condition:
            return self._watchers

    @property
    def active(self) -> bool:
        return self.watchers > 0

    @property
    def stopped(self) -> bool:
        with self._condition:
            return self._stopped

    def add_watcher(self) -> None:
        with self._condition:
            self._watchers += 1

    def remove_watcher(self) -> None:
        with self._condition:
            self._watchers = max(0, self._watchers - 1)

    def publish(self, jpeg: bytes) -> None:
        with self._condition:
            if self._stopped:
                return
            self._frame = jpeg
            self._version += 1
            self._condition.notify_all()

    def wait(self, version: int, timeout: float) -> tuple[int, bytes | None]:
        """Block until a frame newer than `version` exists, or timeout.

        Once the hub has stopped this returns `(version, None)` immediately, so
        a watching handler ends its stream instead of re-sending the last frame
        in a busy loop during shutdown.
        """
        with self._condition:
            if self._version == version and not self._stopped:
                self._condition.wait(timeout)
            # Re-check after the wait: a stop can wake this thread, and the
            # cached frame must not be re-sent after shutdown.
            if self._stopped:
                return self._version, None
            return self._version, self._frame

    def stop(self) -> None:
        with self._condition:
            self._stopped = True
            self._condition.notify_all()


class _PreviewHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        # The preview is a high-frequency local stream; default access logs
        # would flood the terminal.
        return

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        hub: PreviewHub = self.server.preview_hub  # type: ignore[attr-defined]
        path = self.path.split("?", 1)[0]
        if path in ("/health", "/healthz"):
            body = json.dumps({"ok": True, "watchers": hub.watchers}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if path not in (PREVIEW_PATH, "/preview"):
            self.send_error(404, "not found")
            return
        self.stream(hub)

    def stream(self, hub: PreviewHub) -> None:
        self.send_response(200)
        self.send_header(
            "Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY}"
        )
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        hub.add_watcher()
        version = 0
        try:
            while True:
                version, jpeg = hub.wait(version, 2.0)
                if jpeg is None:
                    if hub.stopped:
                        break
                    continue
                header = (
                    f"--{BOUNDARY}\r\n"
                    "Content-Type: image/jpeg\r\n"
                    f"Content-Length: {len(jpeg)}\r\n\r\n"
                ).encode("ascii")
                self.wfile.write(header)
                self.wfile.write(jpeg)
                self.wfile.write(b"\r\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except OSError:
            pass
        finally:
            hub.remove_watcher()


class PreviewServer:
    """Loopback-only MJPEG server. Bind errors are reported, never fatal."""

    def __init__(self, hub: PreviewHub, host: str, port: int) -> None:
        self._hub = hub
        self._httpd = ThreadingHTTPServer((host, port), _PreviewHandler)
        self._httpd.daemon_threads = True
        self._httpd.preview_hub = hub  # type: ignore[attr-defined]
        self._thread: threading.Thread | None = None
        self._host = host
        self._port = port

    @property
    def url(self) -> str:
        return f"http://{self._host}:{self.port}{PREVIEW_PATH}"

    @property
    def port(self) -> int:
        return int(self._httpd.server_address[1])

    def start(self) -> None:
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name="monkey-sling-preview",
            daemon=True,
            kwargs={"poll_interval": 0.25},
        )
        self._thread.start()

    def stop(self) -> None:
        self._hub.stop()
        try:
            self._httpd.shutdown()
        except Exception:
            pass
        try:
            self._httpd.server_close()
        except Exception:
            pass
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None


def annotate_frame(frame, snapshot, processor, camera_label: str = "") -> None:
    """Draw landmarks, tracking box, telemetry, and aim onto a BGR frame."""
    import cv2

    height, width = frame.shape[:2]
    scale = max(0.42, min(1.0, width / 1100.0))
    thickness = 1 if width < 900 else 2

    landmarks = processor.landmarks
    if landmarks is not None:
        points = [
            (int(point.x * width), int(point.y * height)) for point in landmarks
        ]
        xs = [point.x for point in landmarks]
        ys = [point.y for point in landmarks]
        x0, x1 = int(min(xs) * width), int(max(xs) * width)
        y0, y1 = int(min(ys) * height), int(max(ys) * height)
        cv2.rectangle(frame, (x0, y0), (x1, y1), (255, 200, 80), thickness, cv2.LINE_AA)
        for start, end in HAND_CONNECTIONS:
            cv2.line(
                frame, points[start], points[end], (245, 245, 245), thickness, cv2.LINE_AA
            )
        for index, point in enumerate(points):
            colour = (0, 220, 120) if index in (4, 8, 12, 16, 20) else (120, 200, 255)
            cv2.circle(frame, point, 3 if width < 900 else 4, colour, -1, cv2.LINE_AA)

    anchor = processor.anchor
    center = processor.center
    if snapshot.phase == PULLING and anchor is not None and center is not None:
        anchor_px = (int(anchor[0] * width), int(anchor[1] * height))
        center_px = (int(center[0] * width), int(center[1] * height))
        cv2.circle(frame, anchor_px, 7, (255, 0, 255), 2, cv2.LINE_AA)
        # Magenta: the actual pull, anchor -> hand.
        cv2.line(frame, anchor_px, center_px, (255, 0, 255), 2, cv2.LINE_AA)
        # Green: the resulting aim. Both axes are inverse, so this arrow points
        # opposite the pull (hand left/down => arrow right/up), which is what
        # the Rapier projectile will do.
        arrow_dx = int(snapshot.steering_x * width * 0.18)
        arrow_dy = int(-snapshot.steering_y * height * 0.14)
        cv2.arrowedLine(
            frame,
            center_px,
            (center_px[0] + arrow_dx, center_px[1] + arrow_dy),
            (0, 255, 0) if snapshot.steering_x >= 0 else (60, 120, 255),
            3,
            cv2.LINE_AA,
            tipLength=0.28,
        )

    # Bottom-left telemetry block.
    lines: list[str] = []
    gesture = {
        "Open_Palm": "OPEN",
        "Closed_Fist": "FIST",
        "Partial_Hand": "PARTIAL",
    }.get(snapshot.gesture or "", "UNKNOWN")
    if not snapshot.hand_present:
        gesture = "NO HAND"
    lines.append(
        f"{gesture}  {snapshot.confidence * 100:.0f}%"
        f"   fingers {snapshot.finger_extended}/4"
    )
    if snapshot.hand_present:
        lines.append(
            f"x {snapshot.hand_x:.3f}  y {snapshot.hand_y:.3f}"
            f"   depth {snapshot.depth_ratio:.3f}"
        )
    else:
        lines.append("move your hand into view")
    if snapshot.phase == PULLING and processor.anchor is not None:
        anchor_x, anchor_y = processor.anchor
        pull_dx = snapshot.hand_x - anchor_x
        pull_dy = snapshot.hand_y - anchor_y
        lines.append(
            f"pull dX {pull_dx:+.3f}  dY {pull_dy:+.3f}"
            f"   depth {snapshot.depth_ratio:.3f}"
        )
        lines.append(
            f"aim yaw {snapshot.steering_x:+.2f}  pitch {snapshot.steering_y:+.2f}"
            f"   power {snapshot.power * 100:.0f}%  (aim is opposite the pull)"
        )
    else:
        lines.append("close a fist anywhere to grab the coconut")

    state = snapshot.interaction
    if snapshot.phase == IDLE:
        state = "READY"
    elif snapshot.phase == RELEASE:
        state = "RELEASED"
    elif state == INTERACTION_GRABBED:
        state = "GRABBED"
    elif state == INTERACTION_RELEASE:
        state = "READY TO RELEASE"

    band_height = int(24 * scale) + int(20 * scale) * len(lines) + 26
    overlay = frame.copy()
    cv2.rectangle(
        overlay, (0, height - band_height), (width, height), (8, 18, 24), -1
    )
    cv2.addWeighted(overlay, 0.62, frame, 0.38, 0, frame)

    colour = (80, 255, 180) if snapshot.hand_present else (60, 190, 255)
    if snapshot.phase == PULLING:
        colour = (60, 200, 255)
    if snapshot.phase == RELEASE:
        colour = (255, 120, 255)

    baseline = int(20 * scale)
    cv2.putText(
        frame,
        f"{state}   {snapshot.calibration_message[:72]}",
        (12, height - band_height + baseline),
        cv2.FONT_HERSHEY_SIMPLEX,
        scale * 0.62,
        colour,
        2 if width >= 900 else 1,
        cv2.LINE_AA,
    )
    y = height - band_height + baseline + int(22 * scale)
    for line in lines:
        cv2.putText(
            frame,
            line,
            (12, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            scale * 0.55,
            (235, 240, 240),
            2 if width >= 900 else 1,
            cv2.LINE_AA,
        )
        y += int(20 * scale)

    if camera_label:
        cv2.putText(
            frame,
            camera_label,
            (12, 26 if width < 900 else 34),
            cv2.FONT_HERSHEY_SIMPLEX,
            scale * 0.5,
            (200, 220, 220),
            2 if width >= 900 else 1,
            cv2.LINE_AA,
        )

    # Power meter, top-right.
    bar_w = int(width * 0.22)
    bar_h = int(10 * scale) + 4
    bx = width - bar_w - 16
    by = 18
    cv2.rectangle(frame, (bx, by), (bx + bar_w, by + bar_h), (230, 230, 230), 1, cv2.LINE_AA)
    if snapshot.power > 0:
        fill = int((bar_w - 2) * snapshot.power)
        cv2.rectangle(
            frame, (bx + 1, by + 1), (bx + 1 + fill, by + bar_h - 1), (60, 200, 255), -1
        )
    cv2.putText(
        frame,
        "POWER",
        (bx, by + bar_h + int(16 * scale)),
        cv2.FONT_HERSHEY_SIMPLEX,
        scale * 0.42,
        (220, 220, 220),
        1,
        cv2.LINE_AA,
    )


def encode_jpeg(frame, config: GestureConfig) -> bytes | None:
    import cv2

    height, width = frame.shape[:2]
    max_width = max(160, int(config.preview_max_width))
    if width > max_width:
        ratio = max_width / float(width)
        frame = cv2.resize(
            frame,
            (max_width, max(1, int(round(height * ratio)))),
            interpolation=cv2.INTER_AREA,
        )
    quality = max(30, min(95, int(config.preview_quality)))
    try:
        ok, buffer = cv2.imencode(
            ".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), quality]
        )
    except Exception:
        return None
    return buffer.tobytes() if ok else None


def start_preview_server(
    config: GestureConfig,
    log: Callable[[str], None] = lambda message: None,
) -> tuple[PreviewHub | None, PreviewServer | None]:
    """Start the MJPEG server, returning (None, None) if disabled or busy."""
    if not config.preview_enabled:
        return None, None
    hub = PreviewHub()
    try:
        server = PreviewServer(hub, config.preview_host, config.preview_port)
    except OSError as exc:
        log(f"camera preview unavailable on port {config.preview_port}: {exc}")
        return None, None
    server.start()
    log(f"camera preview at {server.url}")
    return hub, server
