# Capture d'écran non interactive pour le Chat. GNU GPL v3.
"""Lance un outil plein écran, avec délai maximum et annulation."""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from pathlib import Path

from .errors import ChatError

CAPTURE_TIMEOUT = 8.0


def capture_commands(dest: Path) -> list[list[str]]:
    """Commandes plein écran uniquement : aucune sélection à la souris."""
    target = str(dest)
    return [
        ["xfce4-screenshooter", "-f", "-s", target],
        ["gnome-screenshot", "-f", target],
        ["scrot", "-o", target],
        ["import", "-window", "root", target],
    ]


class CaptureJob:
    def __init__(self, dest: Path, timeout: float = CAPTURE_TIMEOUT) -> None:
        self.dest = dest
        self.timeout = timeout
        self._cancel = threading.Event()
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()

    def _stop(self, proc: subprocess.Popen[str]) -> None:
        if proc.poll() is not None:
            return
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            proc.kill()

    def cancel(self) -> None:
        self._cancel.set()
        with self._lock:
            proc = self._proc
        if proc is not None:
            self._stop(proc)

    def run(self) -> Path:
        if self.dest.exists():
            self.dest.unlink()
        deadline = time.monotonic() + self.timeout
        last_error = "Aucun outil de capture n'est disponible."
        for cmd in capture_commands(self.dest):
            if self._cancel.is_set():
                raise ChatError("Capture annulée.", code="capture")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ChatError(
                    "La capture d'écran a dépassé le délai. Réessayez.",
                    code="capture",
                )
            previous_umask = os.umask(0o077)
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    text=True,
                    start_new_session=True,
                )
            except FileNotFoundError:
                continue
            except OSError as exc:
                last_error = str(exc)
                continue
            finally:
                os.umask(previous_umask)
            with self._lock:
                self._proc = proc
            try:
                _stdout, stderr = proc.communicate(timeout=remaining)
            except subprocess.TimeoutExpired:
                self._stop(proc)
                proc.communicate()
                raise ChatError(
                    "La capture d'écran a dépassé le délai. Réessayez.",
                    code="capture",
                ) from None
            finally:
                with self._lock:
                    if self._proc is proc:
                        self._proc = None
            if self._cancel.is_set():
                if self.dest.exists():
                    self.dest.unlink()
                raise ChatError("Capture annulée.", code="capture")
            if proc.returncode == 0 and self.dest.is_file() and self.dest.stat().st_size > 0:
                return self.dest
            if self.dest.exists():
                self.dest.unlink()
            detail = (stderr or "").strip()
            last_error = detail or f"{cmd[0]} a échoué."
        raise ChatError(
            "La capture d'écran a échoué. " + last_error,
            code="capture",
        )
