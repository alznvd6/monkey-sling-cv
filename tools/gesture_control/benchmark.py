#!/usr/bin/env python3
"""CPU-only performance baseline for the gesture control pipeline.

Measures the work that runs for every camera frame, so regressions are visible
without a webcam or the MediaPipe model:

- frame copy and mirror (the per-frame cost the service pays before inference),
- landmark geometry classification,
- the full pure-Python state machine update,
- preview annotation and JPEG encoding at the configured camera size.

These are single-threaded CPU timings on the machine that runs the script. They
do NOT include camera capture or MediaPipe inference, which dominate real
latency and are hardware-specific. Compare runs on the same machine only.

Usage:
    python benchmark.py [--frames 400] [--width 1280] [--height 720]
"""

from __future__ import annotations

import argparse
import statistics
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from config import GestureConfig  # noqa: E402
from gesture_core import GestureProcessor  # noqa: E402
from hand_shape import classify_shape  # noqa: E402
from tests.helpers import FIST, real_hand  # noqa: E402


def measure(label: str, action, frames: int) -> tuple[str, float, float, float]:
    action()  # warm up imports / caches
    samples: list[float] = []
    for _ in range(frames):
        started = time.perf_counter()
        action()
        samples.append((time.perf_counter() - started) * 1000.0)
    samples.sort()
    mean = statistics.fmean(samples)
    median = samples[len(samples) // 2]
    p95 = samples[min(len(samples) - 1, int(len(samples) * 0.95))]
    return label, mean, median, p95


def print_table(rows: list[tuple[str, float, float, float]]) -> None:
    print(f"{'stage':28s} {'mean ms':>9s} {'median ms':>10s} {'p95 ms':>8s}")
    print("-" * 60)
    for label, mean, median, p95 in rows:
        print(f"{label:28s} {mean:9.3f} {median:10.3f} {p95:8.3f}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--frames", type=int, default=400)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    args = parser.parse_args(argv)
    frames = max(10, args.frames)

    config = GestureConfig()
    landmarks = real_hand(FIST, 0.5, 0.5, 200.0)
    processor = GestureProcessor(config)
    clock = {"now": 100.0}

    def advance() -> float:
        clock["now"] += 1.0 / 30.0
        return clock["now"]

    def update() -> None:
        processor.update(
            "Closed_Fist",
            0.9,
            landmarks,
            args.width,
            args.height,
            advance(),
        )

    rows = [
        measure(
            "classify_shape",
            lambda: classify_shape(landmarks, args.width, args.height, config),
            frames,
        ),
        measure("GestureProcessor.update", update, frames),
    ]

    try:
        import cv2
        import numpy as np
    except ImportError:
        print_table(rows)
        print("\nOpenCV/NumPy not installed: preview stages skipped.")
        return 0

    frame = np.zeros((args.height, args.width, 3), dtype=np.uint8)
    frame[:, :, 2] = 120
    snapshot = processor.snapshot()

    from preview import annotate_frame, encode_jpeg  # noqa: E402

    def annotate() -> None:
        annotate_frame(frame.copy(), snapshot, processor, "camera 0 benchmark")

    encoded = frame.copy()
    annotate_frame(encoded, snapshot, processor, "")

    rows.extend(
        [
            measure("frame copy", lambda: frame.copy(), frames),
            measure("mirror (cv2.flip)", lambda: cv2.flip(frame, 1), frames),
            measure("annotate_frame", annotate, frames),
            measure("encode_jpeg", lambda: encode_jpeg(encoded, config), frames),
        ]
    )
    print_table(rows)
    print(
        f"\n{args.width}x{args.height}, {frames} frames per stage. "
        "Excludes camera capture and MediaPipe inference."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
