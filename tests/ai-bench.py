#!/usr/bin/env python3
# Banc CPU : débits, premier token, RSS, cinq appels d'outils.
"""Mesure llama-server et vérifie les outils en lecture."""

from __future__ import annotations

import json
import os
import re
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

LIMIT_KIB = 7 * 1024 * 1024
# llama-server b8681, lignes réelles :
# srv stop: cancel task, id_task = 0
# slot release: id  0 | task 0 | stop processing: ...
CANCEL_TASK_RE = re.compile(r"\bcancel task,\s*id_task\s*=\s*(\d+)")
SLOT_RELEASE_RE = re.compile(r"\bslot\s+release:\s+id\s+(\d+)\s+\|\s+task\s+(\d+)\b")
NEW_PROMPT_RE = re.compile(
    r"\bslot\s+update_slots:\s+id\s+(\d+)\s+\|\s+task\s+(\d+)\s+\|\s+new prompt\b"
)


def cancelled_slot_released(text: str) -> tuple[str, str] | None:
    """Le slot libéré doit être celui de la tâche annulée, après ce cancel."""
    cancel = CANCEL_TASK_RE.search(text)
    if not cancel:
        return None
    task = cancel.group(1)
    cancel_at = cancel.start()
    slot = ""
    for match in NEW_PROMPT_RE.finditer(text):
        if match.group(2) == task and match.start() < cancel_at:
            slot = match.group(1)
            break
    if not slot:
        return None
    for match in SLOT_RELEASE_RE.finditer(text):
        if match.start() > cancel_at and match.group(1) == slot and match.group(2) == task:
            return slot, task
    return None
PROMPT = (
    "Décris en une phrase un assistant local qui reste sur la machine "
    "et qui confirme chaque action d'écriture avant de l'exécuter. "
) * 8
TASKS = (
    ("Combien de RAM libre ?", "memoire_systeme"),
    ("Quel espace disque est disponible ?", "espace_disque"),
    ("Quels services systemd sont en cours d'exécution ?", "services_systemd"),
    ("Montre les journaux récents du système.", "journaux_recents"),
    ("Quels paquets sont installés ?", "paquets_installes"),
)


def pins(model_dir: Path) -> list[dict[str, str]]:
    path = Path("/usr/share/emperor-ia/models.pin")
    found = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        if not raw.strip() or raw.startswith("#"):
            continue
        ident, _url, digest, _size, filename = raw.split("\t")
        found.append(
            {
                "id": ident,
                "sha256": digest,
                "filename": filename,
                "path": str(model_dir / filename),
            }
        )
    return found


def status_kb(pid: int, key: str) -> int:
    try:
        text = Path(f"/proc/{pid}/status").read_text(encoding="utf-8")
    except OSError:
        return 0
    for line in text.splitlines():
        if line.startswith(key):
            return int(line.split()[1])
    return 0


def watch_rss(pid: int, stop: threading.Event, peak: list[int]) -> None:
    while not stop.is_set():
        rss = status_kb(pid, "VmRSS:")
        hwm = status_kb(pid, "VmHWM:")
        peak[0] = max(peak[0], rss, hwm)
        stop.wait(0.25)


def wait_health(port: int, proc: subprocess.Popen[bytes], log_path: Path) -> None:
    deadline = time.monotonic() + 300
    url = f"http://127.0.0.1:{port}/health"
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-4000:]
            raise SystemExit(f"llama-server s'est arrêté\n{tail}")
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(1)
    raise SystemExit("llama-server n'a pas répondu sur /health")


def api_key() -> str:
    path = Path.home() / ".local/share/emperor-ia/api-key"
    if not path.is_file():
        raise SystemExit(f"clé API absente : {path}")
    mode = path.stat().st_mode & 0o777
    if mode != 0o600:
        raise SystemExit(f"mode de la clé refusé : {oct(mode)}")
    key = path.read_text(encoding="utf-8").strip()
    if not key:
        raise SystemExit("clé API vide")
    return key


def chat_status(port: int, key: str | None) -> int:
    payload = json.dumps(
        {
            "model": "emperor-ia",
            "messages": [{"role": "user", "content": "Réponds par ok."}],
            "max_tokens": 1,
            "temperature": 0,
        }
    ).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if key is not None:
        headers["Authorization"] = "Bearer " + key
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=payload,
        headers=headers,
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code


def check_slots_disabled(port: int) -> None:
    request = urllib.request.Request(f"http://127.0.0.1:{port}/slots")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            code = response.status
    except urllib.error.HTTPError as exc:
        code = exc.code
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SystemExit(f"GET /slots injoignable : {exc}") from exc
    print(f"slots={code}")
    if code == 200:
        raise SystemExit("GET /slots a répondu 200 alors que --no-slots est exigé")


def check_api_key(port: int) -> list[str]:
    key = api_key()
    absent = chat_status(port, None)
    wrong = chat_status(port, "cle-incorrecte")
    valid = chat_status(port, key)
    lines = [
        f"cle_absente={absent}",
        f"cle_fausse={wrong}",
        f"cle_valide={valid}",
    ]
    for line in lines:
        print(line)
    if absent != 401 or wrong != 401 or valid != 200:
        raise SystemExit("test de clé API en échec : " + " ".join(lines))
    return lines


def check_cancel_releases_slot(port: int, key: str, log_path: Path) -> float:
    """Annule un prompt long encore en cours et exige slot release en moins de 8 s."""
    import socket

    prompt = ("mot " * 1800).strip()
    payload = json.dumps(
        {
            "model": "emperor-ia",
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "max_tokens": 8,
            "stream": True,
        }
    ).encode("utf-8")
    before = log_path.read_text(encoding="utf-8", errors="replace")
    sock = socket.create_connection(("127.0.0.1", port), timeout=10)
    sock.sendall(
        (
            "POST /v1/chat/completions HTTP/1.1\r\n"
            "Host: 127.0.0.1\r\n"
            f"Authorization: Bearer {key}\r\n"
            "Content-Type: application/json\r\n"
            f"Content-Length: {len(payload)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode("utf-8")
        + payload
    )
    deadline = time.monotonic() + 30
    started_prompt = False
    while time.monotonic() < deadline:
        text = log_path.read_text(encoding="utf-8", errors="replace")
        if "new prompt" in text[len(before) :]:
            started_prompt = True
            break
        time.sleep(0.05)
    if not started_prompt:
        sock.close()
        raise SystemExit("le prompt long n'a pas démarré avant l'annulation")
    time.sleep(0.4)
    sock.shutdown(socket.SHUT_RDWR)
    sock.close()
    started = time.perf_counter()
    while time.perf_counter() - started < 8:
        text = log_path.read_text(encoding="utf-8", errors="replace")[len(before) :]
        # Format réel de llama-server :
        # slot update_slots: id  0 | task 0 | new prompt, ...
        # srv stop: cancel task, id_task = 0
        # slot release: id  0 | task 0 | stop processing: ...
        released = cancelled_slot_released(text)
        if released:
            slot, task = released
            elapsed = time.perf_counter() - started
            print(f"cancel_release slot={slot} task={task} batch=64 delay={elapsed:.3f}s")
            return elapsed
        time.sleep(0.05)
    excerpt = [
        line
        for line in log_path.read_text(encoding="utf-8", errors="replace")[len(before) :].splitlines()
        if "cancel" in line or "release" in line or "new prompt" in line
    ]
    waited = time.perf_counter() - started
    task = ""
    cancel = CANCEL_TASK_RE.search("\n".join(excerpt))
    if cancel:
        task = cancel.group(1)
    raise SystemExit(
        "slot non libéré moins de 8 s après l'annulation"
        f" task={task or '?'} batch=64 delay={waited:.3f}s\n"
        + "\n".join(excerpt[-12:])
    )


LONG_PROMPT = ("mot " * 2000).strip()


def llama_threads() -> int:
    pairs: set[str] = set()
    physical = ""
    try:
        cpuinfo = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace")
    except OSError:
        cpuinfo = ""
    for line in cpuinfo.splitlines():
        if line.startswith("physical id"):
            physical = line.split(":", 1)[1].strip() or "0"
        elif line.startswith("core id"):
            core = line.split(":", 1)[1].strip()
            if core:
                pairs.add(f"{physical or '0'}:{core}")
    count = len(pairs) or 1
    try:
        limit = os.cpu_count() or count
    except Exception:  # noqa: BLE001
        limit = count
    return max(1, min(count, limit))


def measure_prompt_tps(port: int, key: str) -> tuple[float, int]:
    payload = {
        "model": "emperor-ia",
        "messages": [{"role": "user", "content": LONG_PROMPT}],
        "temperature": 0,
        "max_tokens": 1,
        "stream": False,
        "cache_prompt": False,
    }
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
        },
    )
    with urllib.request.urlopen(request, timeout=600) as response:
        data = json.loads(response.read().decode("utf-8"))
    timings = data.get("timings") if isinstance(data.get("timings"), dict) else {}
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    tps = float(timings.get("prompt_per_second") or 0)
    tokens = int(usage.get("prompt_tokens") or 0)
    if tps <= 0:
        raise SystemExit("débit du prompt long non mesuré")
    return tps, tokens


def measure_b512(spec: dict[str, str], port: int, results: Path) -> float:
    """Mesure le débit du prompt avec les lots par défaut b512, dans le même job."""
    keyfile = Path.home() / ".local/share/emperor-ia/api-key"
    if not keyfile.is_file():
        keyfile.parent.mkdir(parents=True, exist_ok=True)
        keyfile.write_text("bench-baseline-key\n", encoding="utf-8")
        keyfile.chmod(0o600)
    log_path = results / f"llama-{spec['id']}-b512.log"
    log_handle = log_path.open("w", encoding="utf-8", buffering=1)
    proc = subprocess.Popen(
        [
            "stdbuf", "-oL", "-eL", "llama-server",
            "--host", "127.0.0.1",
            "--port", str(port),
            "-m", spec["path"],
            "--api-key-file", str(keyfile),
            "--no-webui",
            "--no-slots",
            "-t", str(llama_threads()),
            "--threads-batch", str(llama_threads()),
            "-c", "4096",
            "-ngl", "0",
            "--parallel", "1",
            "--batch-size", "512",
            "--ubatch-size", "512",
            "--fit", "off",
            "--reasoning", "off",
            "--jinja",
            "--no-warmup",
        ],
        stdout=log_handle,
        stderr=subprocess.STDOUT,
    )
    try:
        wait_health(port, proc, log_path)
        samples = [measure_prompt_tps(port, api_key())[0] for _ in range(3)]
        tps = float(statistics.median(samples))
        print(f"{spec['id']} b512 pp_median={tps:.2f} samples={samples}")
        return tps
    finally:
        stop_proc(proc)
        log_handle.close()
        time.sleep(1)


def stream_bench(port: int, key: str) -> dict[str, float]:
    payload = {
        "model": "emperor-ia",
        "messages": [{"role": "user", "content": PROMPT}],
        "temperature": 0,
        "max_tokens": 48,
        "stream": True,
    }
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
        },
    )
    started = time.perf_counter()
    ttft = None
    timings: dict[str, float] = {}
    usage: dict[str, float] = {}
    pieces = 0
    with urllib.request.urlopen(request, timeout=600) as response:
        for raw in response:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
            except json.JSONDecodeError:
                continue
            if isinstance(obj.get("timings"), dict):
                timings = obj["timings"]
            if isinstance(obj.get("usage"), dict):
                usage = obj["usage"]
            choices = obj.get("choices") or []
            if not choices:
                continue
            delta = choices[0].get("delta") or {}
            piece = delta.get("content") or ""
            if piece and ttft is None:
                ttft = time.perf_counter() - started
            if piece:
                pieces += 1
    elapsed = time.perf_counter() - started
    prompt_tps = float(timings.get("prompt_per_second") or 0)
    gen_tps = float(timings.get("predicted_per_second") or 0)
    if prompt_tps <= 0 and ttft and usage.get("prompt_tokens"):
        prompt_tps = float(usage["prompt_tokens"]) / ttft
    gen_window = elapsed - (ttft or elapsed)
    if gen_tps <= 0 and gen_window > 0 and usage.get("completion_tokens"):
        gen_tps = float(usage["completion_tokens"]) / gen_window
    if ttft is None:
        ttft = elapsed
    return {
        "prompt_tps": prompt_tps,
        "gen_tps": gen_tps,
        "ttft": ttft,
        "pieces": float(pieces),
        "elapsed": elapsed,
    }


def stop_proc(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=10)


def run_model(
    spec: dict[str, str], port: int, results: Path, keep: bool
) -> tuple[dict[str, object], list[int], subprocess.Popen[bytes] | None]:
    log_path = results / f"llama-{spec['id']}.log"
    env = os.environ.copy()
    env["EMPEROR_IA_MODEL"] = spec["path"]
    log_handle = log_path.open("w", encoding="utf-8", buffering=1)
    proc = subprocess.Popen(
        ["stdbuf", "-oL", "-eL", "/usr/libexec/emperor-ia/start-server"],
        env=env,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
    )
    peak = [0]
    stop = threading.Event()
    sampler = threading.Thread(target=watch_rss, args=(proc.pid, stop, peak), daemon=True)
    sampler.start()
    try:
        wait_health(port, proc, log_path)
        cmdline = Path(f"/proc/{proc.pid}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        if "--batch-size 64" not in cmdline:
            for entry in Path("/proc").iterdir():
                if not entry.name.isdigit():
                    continue
                try:
                    stat = (entry / "stat").read_text(encoding="utf-8", errors="replace")
                    ppid = int(stat.split()[3])
                except (OSError, IndexError, ValueError):
                    continue
                if ppid != proc.pid:
                    continue
                cmdline = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
                if "--batch-size 64" in cmdline:
                    break
        if "--batch-size 64" not in cmdline or "--ubatch-size 64" not in cmdline:
            raise SystemExit(f"le serveur d'annulation n'est pas en b64 : {cmdline}")
        print(f"{spec['id']} cancel_server batch=64")
        check_slots_disabled(port)
        check_api_key(port)
        metrics = stream_bench(port, api_key())
        metrics["cancel_release"] = check_cancel_releases_slot(port, api_key(), log_path)
        samples = []
        tokens = 0
        for _ in range(3):
            pp, tokens = measure_prompt_tps(port, api_key())
            samples.append(pp)
        metrics["pp_long"] = float(statistics.median(samples))
        metrics["pp_tokens"] = float(tokens)
        current = max(peak[0], status_kb(proc.pid, "VmRSS:"), status_kb(proc.pid, "VmHWM:"))
        peak[0] = current
        metrics["rss_kib"] = float(current)
    finally:
        if not keep:
            stop.set()
            stop_proc(proc)
            sampler.join(timeout=2)
            log_handle.close()
    if keep:
        metrics["_stop"] = stop  # type: ignore[assignment]
        metrics["_sampler"] = sampler  # type: ignore[assignment]
        metrics["_log"] = log_handle  # type: ignore[assignment]
        metrics["_peak"] = peak  # type: ignore[assignment]
    return metrics, peak, proc if keep else None


def tool_attempt(question: str) -> str:
    proc = subprocess.run(
        ["emperor-ia", "ask", "--require-tool", question],
        check=False,
        capture_output=True,
        text=True,
        timeout=300,
    )
    observed = "aucun"
    for line in proc.stderr.splitlines():
        if line.startswith("outil: "):
            observed = line.split(": ", 1)[1].strip()
            break
    if proc.returncode != 0 and observed == "aucun":
        observed = "aucun"
    return observed


def main() -> int:
    model_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "cache/models")
    results = Path(sys.argv[2] if len(sys.argv) > 2 else "results/ai-bench")
    results.mkdir(parents=True, exist_ok=True)
    port = 8088
    rows = []
    failed = False
    specs = pins(model_dir)
    # 1.7b d'abord, puis 4b que l'on garde pour les outils.
    specs.sort(key=lambda item: 0 if item["id"] == "1.7b" else 1)
    kept_proc: subprocess.Popen[bytes] | None = None
    kept_meta: dict[str, object] | None = None
    for index, spec in enumerate(specs):
        if not Path(spec["path"]).is_file():
            print(f"modèle absent : {spec['path']}", file=sys.stderr)
            return 1
        keep = index == len(specs) - 1
        baseline = measure_b512(spec, port, results)
        metrics, peak, proc = run_model(spec, port, results, keep)
        measured = float(metrics.get("pp_long") or 0)
        metrics["pp_b512"] = baseline
        if baseline <= 0 or measured < 0.75 * baseline:
            failed = True
            print(
                f"{spec['id']} pp={measured:.2f} sous 75 % de b512 ({baseline:.2f})",
                file=sys.stderr,
            )
        rss_kib = int(metrics["rss_kib"])  # type: ignore[arg-type]
        over = rss_kib > LIMIT_KIB
        if over:
            failed = True
        rows.append([spec["id"], metrics, rss_kib, over, peak])
        print(
            f"{spec['id']} prompt={float(metrics['prompt_tps']):.2f} gen={float(metrics['gen_tps']):.2f} "
            f"ttft={float(metrics['ttft']):.3f}s rss_kio={rss_kib}"
        )
        if keep:
            kept_proc = proc
            kept_meta = metrics
        else:
            # Laisser le port se libérer.
            time.sleep(1)

    tool_rows = []
    try:
        for question, expected in TASKS:
            observed = "aucun"
            for _attempt in range(2):
                observed = tool_attempt(question)
                if observed == expected:
                    break
            ok = observed == expected
            if not ok:
                failed = True
            tool_rows.append((question, expected, observed, ok))
            print(f"outil attendu={expected} obtenu={observed} ok={ok}")
    finally:
        if kept_meta is not None:
            peak = kept_meta.get("_peak")
            if isinstance(peak, list) and kept_proc is not None and kept_proc.poll() is None:
                current = max(peak[0], status_kb(kept_proc.pid, "VmRSS:"), status_kb(kept_proc.pid, "VmHWM:"))
                peak[0] = current
                kept_meta["rss_kib"] = float(current)
                if rows:
                    rows[-1][2] = current
                    rows[-1][3] = current > LIMIT_KIB
                    if rows[-1][3]:
                        failed = True
            stop = kept_meta.get("_stop")
            if isinstance(stop, threading.Event):
                stop.set()
        if kept_proc is not None:
            stop_proc(kept_proc)

    lines = [
        "## Banc IA locale",
        "",
        "CPU, contexte 4096, `-ngl 0`. RSS max = VmHWM du processus llama-server.",
        f"Échec si RSS > {LIMIT_KIB} Kio (7 Gio).",
        "",
        "| modèle | prompt tok/s | génération tok/s | premier token (s) | RSS max (Kio) |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for ident, metrics, rss_kib, over, _peak in rows:
        mark = " DÉPASSEMENT" if over else ""
        lines.append(
            f"| {ident} | {float(metrics['prompt_tps']):.2f} | {float(metrics['gen_tps']):.2f} | "
            f"{float(metrics['ttft']):.3f} | {rss_kib}{mark} |"
        )
    lines.extend(
        [
            "",
            "### Outils (Qwen3-4B, lecture seule)",
            "",
            "| question | attendu | obtenu | |",
            "| --- | --- | --- | --- |",
        ]
    )
    for question, expected, observed, ok in tool_rows:
        lines.append(f"| {question} | {expected} | {observed} | {'OK' if ok else 'ECHEC'} |")
    lines.append("")
    text = "\n".join(lines)
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")
    (results / "summary.md").write_text(text + "\n", encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001
        print(f"Erreur banc : {exc}", file=sys.stderr)
        sys.exit(1)
