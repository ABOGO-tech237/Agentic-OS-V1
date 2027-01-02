# Exécution bornée des outils X11. GNU GPL v3.
"""Sous-processus interruptibles, sans shell."""

from __future__ import annotations

import os
import signal
import subprocess
import threading
from typing import Sequence

from ..errors import AgenticError


class CommandRunner:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._procs: list[subprocess.Popen[str]] = []

    def run(
        self,
        cmd: Sequence[str],
        timeout: float = 8.0,
        input_text: str | None = None,
        env: dict[str, str] | None = None,
        detach_stdio: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        merged = os.environ.copy()
        merged["LC_ALL"] = "C"
        merged["LANGUAGE"] = ""
        if env:
            merged.update(env)
        # xclip se dédouble et le fils garde les tubes ouverts : communicate()
        # n'atteint jamais la fin de fichier. On détache alors stdout/stderr.
        stdout = subprocess.DEVNULL if detach_stdio else subprocess.PIPE
        stderr = subprocess.DEVNULL if detach_stdio else subprocess.PIPE
        try:
            proc = subprocess.Popen(
                list(cmd),
                stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                text=True,
                env=merged,
                start_new_session=detach_stdio,
            )
        except FileNotFoundError as exc:
            raise AgenticError(
                f"Outil introuvable : {cmd[0]}.",
                code="outil",
                status=503,
            ) from exc
        with self._lock:
            self._procs.append(proc)
        try:
            stdout_text, stderr_text = proc.communicate(input=input_text, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            proc.kill()
            try:
                proc.communicate(timeout=1)
            except subprocess.TimeoutExpired:
                pass
            raise AgenticError(
                f"L'outil {cmd[0]} a dépassé le délai.",
                code="outil",
                status=504,
            ) from exc
        finally:
            with self._lock:
                if proc in self._procs:
                    self._procs.remove(proc)
        return subprocess.CompletedProcess(
            list(cmd), proc.returncode or 0, stdout_text or "", stderr_text or ""
        )

    def kill_all(self) -> None:
        with self._lock:
            procs = list(self._procs)
        for proc in procs:
            try:
                proc.send_signal(signal.SIGTERM)
            except OSError:
                pass
        for proc in procs:
            try:
                proc.kill()
            except OSError:
                pass
