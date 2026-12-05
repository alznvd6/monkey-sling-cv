#!/usr/bin/env python3
"""One-command launcher for Monkey Sling.

Checks the toolchain, installs missing dependencies, starts the optional
gesture service, launches the Vite dev server, and opens the game.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
GESTURE_DIR = ROOT / "tools" / "gesture_control"
NODE_MODULES = ROOT / "node_modules"
VITE_ENTRY = NODE_MODULES / "vite" / "bin" / "vite.js"
VENV_DIR = GESTURE_DIR / ".venv"
REQUIREMENTS = GESTURE_DIR / "requirements.txt"
MODEL_PATH = GESTURE_DIR / "models" / "gesture_recognizer.task"
VENV_STAMP = VENV_DIR / ".monkey-sling-requirements"


def log(message: str) -> None:
    print(f"[monkey-sling] {message}", flush=True)


def fail(message: str) -> None:
    print(f"[monkey-sling] error: {message}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def run_step(command: list[str], cwd: Path = ROOT) -> None:
    log("running: " + " ".join(command))
    subprocess.run(command, cwd=cwd, check=True)


def venv_python() -> Path:
    if os.name == "nt":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def python_312() -> list[str] | None:
    override = os.environ.get("MONKEY_SLING_PYTHON")
    candidates: list[list[str]] = []
    if override:
        candidates.append([override])
    if os.name == "nt":
        candidates.append(["py", "-3.12"])
    candidates.extend([["python"], ["python3.12"], ["python3"]])
    if sys.version_info[:2] == (3, 12):
        candidates.append([sys.executable])

    for candidate in candidates:
        try:
            result = subprocess.run(
                candidate + ["-c", "import sys; print(sys.version_info[:2] == (3, 12))"],
                capture_output=True,
                text=True,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0 and result.stdout.strip() == "True":
            return candidate
    return None


def ensure_node_dependencies(no_install: bool, reinstall: bool) -> None:
    node = shutil.which("node")
    npm = shutil.which("npm")
    if not node:
        fail("Node.js was not found. Install Node.js 20.19+ or 22.12+ and try again.")

    installed = NODE_MODULES.exists() and VITE_ENTRY.exists()
    if installed and not reinstall:
        return
    if no_install:
        if not installed:
            fail("JavaScript dependencies are missing. Run without --no-install first.")
        return
    if not npm:
        fail("npm was not found. Reinstall Node.js with npm included.")

    log("installing JavaScript dependencies (this can take a minute)")
    if os.name == "nt":
        run_step(["cmd", "/c", "npm", "install", "--no-audit", "--no-fund"])
    else:
        run_step([npm, "install", "--no-audit", "--no-fund"])


def requirements_hash() -> str:
    return hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()


def ensure_gesture_environment(no_install: bool, reinstall: bool) -> Path | None:
    python = python_312()
    interpreter = venv_python()
    if python is None and not interpreter.exists():
        log("Python 3.12 was not found; gesture control is disabled for this launch.")
        log("Install Python 3.12 to enable the optional hand-tracking service.")
        return None

    if not interpreter.exists():
        if no_install:
            log("the gesture environment is missing and --no-install was set; skipping it.")
            return None
        log("creating the Python 3.12 virtual environment")
        run_step(python + ["-m", "venv", str(VENV_DIR)])

    expected = requirements_hash()
    installed = VENV_STAMP.read_text(encoding="utf-8").strip() if VENV_STAMP.exists() else ""
    if reinstall or installed != expected:
        if no_install:
            log("gesture dependencies may be out of date; continuing with --no-install.")
        else:
            log("installing gesture service dependencies")
            run_step([str(interpreter), "-m", "pip", "install", "-r", str(REQUIREMENTS)])
            VENV_STAMP.write_text(expected, encoding="utf-8")

    if not MODEL_PATH.exists():
        if no_install:
            log("the gesture model is missing and --no-install was set; skipping the service.")
            return None
        log("downloading the MediaPipe gesture model")
        try:
            run_step([str(interpreter), str(GESTURE_DIR / "download_model.py")], GESTURE_DIR)
        except subprocess.CalledProcessError:
            log("model download failed; starting the game without gesture control.")
            return None

    return interpreter


def free_port(preferred: int) -> int:
    for port in range(preferred, min(preferred + 40, 65536)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    fail(f"no free port found near {preferred}")


def wait_for_url(
    url: str,
    process: subprocess.Popen[bytes] | None = None,
    timeout: float = 45.0,
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            fail(f"the game server exited before it was ready (code {process.returncode}).")
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status < 500:
                    return
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(0.4)
    fail(f"the game server did not become ready at {url}")


def terminate(process: subprocess.Popen[bytes] | None) -> None:
    if process is None or process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)],
            capture_output=True,
        )
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()


def main() -> int:
    parser = argparse.ArgumentParser(description="Set up and run Monkey Sling.")
    parser.add_argument("--port", type=int, default=5173, help="preferred Vite port")
    parser.add_argument("--no-gesture", action="store_true", help="skip the hand-tracking service")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser")
    parser.add_argument("--no-install", action="store_true", help="skip dependency installation")
    parser.add_argument("--reinstall", action="store_true", help="force dependency reinstalls")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        fail("--port must be between 1 and 65535.")

    try:
        ensure_node_dependencies(args.no_install, args.reinstall)
    except subprocess.CalledProcessError as error:
        fail(f"installing JavaScript dependencies failed ({error}).")

    interpreter = None
    if args.no_gesture:
        log("gesture control disabled by --no-gesture")
    else:
        try:
            interpreter = ensure_gesture_environment(args.no_install, args.reinstall)
        except (subprocess.CalledProcessError, OSError) as error:
            log(f"gesture setup failed ({error}); starting the game without it.")

    port = free_port(args.port)
    origins = f"http://127.0.0.1:{port},http://localhost:{port}"
    env = os.environ.copy()
    env["MONKEY_SLING_CV_ORIGINS"] = origins

    service: subprocess.Popen[bytes] | None = None
    vite: subprocess.Popen[bytes] | None = None
    try:
        if interpreter is not None:
            log("starting the gesture service")
            service_env = env.copy()
            service_env["PYTHONUNBUFFERED"] = "1"
            service = subprocess.Popen(
                [str(interpreter), "gesture_service.py"],
                cwd=GESTURE_DIR,
                env=service_env,
            )

        log(f"starting the game on http://127.0.0.1:{port}")
        node = shutil.which("node")
        if not node:
            fail("Node.js was not found.")
        vite = subprocess.Popen(
            [
                node,
                str(VITE_ENTRY),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--strictPort",
                "--bypass-lock",
            ],
            cwd=ROOT,
            env=env,
        )

        url = f"http://127.0.0.1:{port}/"
        wait_for_url(url, vite)

        if not args.no_browser:
            webbrowser.open(url)

        log("ready. Press Ctrl+C to stop the game and service.")
        while vite.poll() is None:
            if service is not None and service.poll() is not None:
                log("the gesture service stopped; the game is still running.")
                service = None
            time.sleep(0.5)

        return vite.returncode or 0
    except KeyboardInterrupt:
        log("stopping")
        return 0
    finally:
        terminate(vite)
        terminate(service)
        log("stopped")


if __name__ == "__main__":
    raise SystemExit(main())
