# Boucle Computer Use d'agenticd. GNU GPL v3.
"""Observation hybride, planification, autonomie, journal et arrêt d'urgence."""

from __future__ import annotations

import base64
import hmac
import json
import os
import re
import secrets
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

from ..errors import AgenticError
from ..redact import redact_obj
from .actions import ALLOWED_ACTIONS, open_actor
from .atspi import load_tree, summarize_tree
from .audit import write_audit
from .autonomy import (
    DEFAULT_AUTONOMY,
    DEFAULT_MAX_STEPS,
    SENSITIVE_WINDOW_RE,
    AutonomyController,
    normalize_action,
    normalize_autonomy,
)
from .capture import capture_screen
from .indicator import hide_indicator, indicator_active, show_indicator

JSON_RE = re.compile(r"\{.*\}", re.DOTALL)

PLANNER_SYSTEM = """Tu es l'agent Computer Use d'Agentic OS.
Tu observes le bureau XFCE (arbre AT-SPI2 et capture déjà masquée).
Réponds uniquement par un objet JSON, sans markdown, avec les clés :
type, x, y, x1, y1, x2, y2, text, keys, title, direction, amount, summary.
Types admis : observe, screenshot, click, double_click, right_click, move, drag,
scroll, type, key, focus_window, clipboard_read, clipboard_write, wait, done.
Pour terminer : {"type":"done","summary":"..."}.
N'inclus jamais de mot de passe. Les champs password-text sont déjà masqués.
"""


def parse_action(text: str) -> dict[str, Any]:
    blob = (text or "").strip()
    if not blob:
        raise AgenticError("Le planificateur n'a renvoyé aucune action.", code="plan")
    try:
        data = json.loads(blob)
    except json.JSONDecodeError:
        match = JSON_RE.search(blob)
        if not match:
            raise AgenticError("Le planificateur n'a pas renvoyé de JSON.", code="plan")
        data = json.loads(match.group(0))
    if not isinstance(data, dict):
        raise AgenticError("L'action planifiée doit être un objet.", code="plan")
    kind = str(data.get("type") or "").strip()
    if kind not in ALLOWED_ACTIONS and kind != "explain":
        raise AgenticError(f"Action planifiée refusée : {kind or 'vide'}.", code="plan")
    data["type"] = kind
    return normalize_action(data)


def _walk(node: dict[str, Any]):
    yield node
    for child in node.get("children") or []:
        if isinstance(child, dict):
            yield from _walk(child)


def focused_node(tree: dict[str, Any]) -> dict[str, Any] | None:
    for node in _walk(tree):
        if node.get("focused"):
            return node
    return None


def _window_label(node: dict[str, Any]) -> str:
    parts = [
        str(node.get("name") or ""),
        str(node.get("class") or ""),
        str(node.get("role") or ""),
    ]
    return " ".join(part for part in parts if part).strip()


def _is_window(node: dict[str, Any]) -> bool:
    return str(node.get("role") or "").lower() in {"frame", "window", "dialog"}


def _run_x11(args: list[str]) -> str:
    if os.environ.get("AGENTICD_COMPUTER") == "mock":
        return ""
    try:
        proc = subprocess.run(  # noqa: S603
            args,
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
            env={**os.environ, "LC_ALL": "C", "LANGUAGE": ""},
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if proc.returncode != 0:
        return ""
    return (proc.stdout or "").strip()


def active_x11_window() -> dict[str, str]:
    """Fenêtre active X11 : identifiant, titre et classe réelle."""
    window_id = _run_x11(["xdotool", "getactivewindow"])
    if not window_id:
        return {}
    name = _run_x11(["xdotool", "getwindowname", window_id])
    klass = ""
    if not klass:
        listing = _run_x11(["wmctrl", "-lx"])
        try:
            wanted_id = int(str(window_id), 0)
        except ValueError:
            wanted_id = -1
        for line in listing.splitlines():
            parts = line.split(None, 4)
            try:
                listed_id = int(parts[0], 16) if parts else -2
            except ValueError:
                listed_id = -2
            if len(parts) >= 3 and wanted_id >= 0 and listed_id == wanted_id:
                klass = parts[2]
                if not name and len(parts) == 5:
                    name = parts[4]
                break
    if not klass:
        raw = _run_x11(["xprop", "-id", window_id, "WM_CLASS"])
        if "=" in raw:
            klass = raw.split("=", 1)[1].replace('"', " ").strip()
    return {"id": window_id, "name": name, "class": klass}


def candidate_windows(tree: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for node in _walk(tree):
        if _is_window(node):
            found.append(node)
    return found


def focused_window_name(tree: dict[str, Any]) -> str:
    """Nom de la fenêtre parente active, même si l'enfant focalisé n'a pas de titre."""
    candidates = candidate_windows(tree)
    active_nodes = [node for node in candidates if node.get("active")]
    if len(active_nodes) > 1:
        return ""
    if len(active_nodes) == 1:
        node = active_nodes[0]
        label = str(node.get("name") or "").strip()
        klass = str(node.get("class") or "").strip()
        combined = " ".join(part for part in (label, klass) if part)
        if combined:
            return combined
    active = active_x11_window()
    if active.get("name") or active.get("class"):
        return " ".join(part for part in (active.get("name"), active.get("class")) if part)

    def visit(node: dict[str, Any], ancestors: list[dict[str, Any]]) -> str:
        chain = ancestors + [node]
        if node.get("focused") or node.get("active"):
            for parent in reversed(chain):
                if _is_window(parent) and (parent.get("active") or parent.get("focused") or parent.get("name")):
                    label = str(parent.get("name") or "").strip()
                    klass = str(parent.get("class") or "").strip()
                    combined = " ".join(part for part in (label, klass) if part)
                    if combined:
                        return combined
        for child in node.get("children") or []:
            if isinstance(child, dict):
                found = visit(child, chain)
                if found:
                    return found
        return ""

    found = visit(tree, [])
    if found:
        return found
    for node in _walk(tree):
        if _is_window(node) and node.get("active"):
            label = str(node.get("name") or "").strip()
            klass = str(node.get("class") or "").strip()
            combined = " ".join(part for part in (label, klass) if part)
            if combined:
                return combined
    return ""


def hits_password(action: dict[str, Any], tree: dict[str, Any]) -> bool:
    kind = str(action.get("type") or "")
    if kind not in {"click", "double_click", "type", "right_click", "key"}:
        return False
    focused = focused_node(tree)
    if kind in {"type", "key"}:
        if focused and focused.get("password"):
            return True
        if focused is None and tree.get("password_boxes"):
            return True
        return False
    try:
        x = int(action.get("x"))
        y = int(action.get("y"))
    except (TypeError, ValueError):
        return bool(focused and focused.get("password"))
    for box in tree.get("password_boxes") or []:
        bx, by, bw, bh = box
        if bx <= x <= bx + bw and by <= y <= by + bh:
            return True
    return False


def secrets_token() -> str:
    return secrets.token_hex(16)


def _launch_dialog(approval: dict[str, Any], secret: str) -> None:
    helper = Path(__file__).resolve().parents[2] / "cu-approve.py"
    if not helper.is_file():
        helper = Path("/usr/libexec/agenticd/cu-approve.py")
    if not helper.is_file():
        return
    proc = subprocess.Popen(  # noqa: S603
        [os.environ.get("AGENTICD_PYTHON", "python3"), str(helper)],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    if proc.stdin is not None:
        proc.stdin.write(
            json.dumps(
                {
                    "id": approval.get("id"),
                    "action": approval.get("action"),
                    "detail": approval.get("detail"),
                    "confirm": secret,
                },
                ensure_ascii=False,
            ).encode("utf-8")
        )
        proc.stdin.close()


def tree_focused_window(tree: dict[str, Any]) -> str:
    """Fenêtre FOCUSED de l'arbre AT-SPI, sans consulter X11."""

    def visit(node: dict[str, Any], ancestors: list[dict[str, Any]]) -> str:
        chain = ancestors + [node]
        if node.get("focused") or node.get("active"):
            for parent in reversed(chain):
                if _is_window(parent) and (parent.get("active") or parent.get("focused") or parent.get("name")):
                    label = str(parent.get("name") or "").strip()
                    klass = str(parent.get("class") or "").strip()
                    combined = " ".join(part for part in (label, klass) if part)
                    if combined:
                        return combined
        for child in node.get("children") or []:
            if isinstance(child, dict):
                found = visit(child, chain)
                if found:
                    return found
        return ""

    return visit(tree, [])


def windows_disagree(tree: dict[str, Any]) -> bool:
    active = active_x11_window()
    if not active:
        return False
    focused = tree_focused_window(tree)
    if not focused:
        return True
    active_blob = " ".join(part for part in (active.get("name"), active.get("class")) if part)
    if not active_blob:
        return True
    # Comparaison exacte après normalisation. Une sous-chaîne
    # (« Document » dans « Document - Mots de passe ») n'est pas un accord.
    focused_l = _norm_title(focused)
    active_l = _norm_title(active_blob)
    active_name = _norm_title(str(active.get("name") or ""))
    if focused_l == active_l or (active_name and focused_l == active_name):
        return False
    return True


def _norm_title(value: str) -> str:
    return " ".join(str(value or "").split()).casefold()


def _window_id_int(value: object) -> int | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return int(text, 0)
    except ValueError:
        try:
            return int(text, 16)
        except ValueError:
            return None


def attention_windows(tree: dict[str, Any]) -> list[dict[str, Any]]:
    """Fenêtres parentes de tous les éléments ACTIVE et FOCUSED."""
    found: list[dict[str, Any]] = []

    def visit(node: dict[str, Any], ancestors: list[dict[str, Any]]) -> None:
        chain = ancestors + [node]
        if node.get("focused") or node.get("active"):
            for parent in reversed(chain):
                if _is_window(parent):
                    found.append(parent)
                    break
        for child in node.get("children") or []:
            if isinstance(child, dict):
                visit(child, chain)

    visit(tree, [])
    return found


def sensitive_context(action: dict[str, Any], tree: dict[str, Any]) -> bool:
    kind = str(action.get("type") or "")
    title = str(action.get("title") or "")
    if kind == "focus_window":
        wid = str(action.get("window_id") or "").strip()
        wanted = str(action.get("title") or action.get("name") or "").strip()
        if wid:
            wanted_id = _window_id_int(wid)
            match = None
            for node in candidate_windows(tree):
                node_id = _window_id_int(node.get("id") or node.get("window_id"))
                if wanted_id is not None and node_id == wanted_id:
                    match = node
                    break
            if match is None:
                return True
            label = str(match.get("name") or "").strip()
            if not label:
                return True
            blob = f"{label} {match.get('class') or ''}".strip()
            return bool(SENSITIVE_WINDOW_RE.search(blob))
        if not wanted:
            return True
        if SENSITIVE_WINDOW_RE.search(wanted):
            return True
        matches = []
        for node in candidate_windows(tree):
            label = str(node.get("name") or "")
            if _norm_title(label) == _norm_title(wanted):
                matches.append(node)
        if len(matches) != 1:
            return True
        blob = f"{matches[0].get('name') or ''} {matches[0].get('class') or ''}".strip()
        return bool(SENSITIVE_WINDOW_RE.search(blob))
    if kind not in {"click", "double_click", "type", "key", "right_click"}:
        return False
    if windows_disagree(tree):
        return True
    watched = attention_windows(tree)
    distinct = {
        (_norm_title(str(node.get("name") or "")), _norm_title(str(node.get("class") or "")))
        for node in watched
    }
    if len(distinct) > 1:
        return True
    if watched and not str(watched[0].get("name") or "").strip():
        return True
    # Toute fenêtre seulement focalisée ou active dont le titre est sensible bloque.
    for node in watched:
        blob = f"{node.get('name') or ''} {node.get('class') or ''}".strip()
        if blob and SENSITIVE_WINDOW_RE.search(blob):
            return True
    name = focused_window_name(tree)
    active = active_x11_window()
    if active:
        active_blob = " ".join(part for part in (active.get("name"), active.get("class")) if part)
        if active_blob and SENSITIVE_WINDOW_RE.search(active_blob):
            return True
        if active_blob and not name:
            name = active_blob
    if not name:
        return True
    if SENSITIVE_WINDOW_RE.search(name):
        return True
    if title and SENSITIVE_WINDOW_RE.search(title):
        return True
    window_class = str(
        tree.get("window_class")
        or action.get("window_class")
        or active.get("class")
        or ""
    )
    return bool(window_class and SENSITIVE_WINDOW_RE.search(window_class))


class ComputerEngine:
    def __init__(
        self,
        store: Any,
        complete: Callable[[str, dict[str, Any]], dict[str, Any]],
        profile_getter: Callable[[], str],
        actor: Any | None = None,
        observer: Callable[..., dict[str, Any]] | None = None,
        planner: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        max_steps: int = DEFAULT_MAX_STEPS,
        default_autonomy: str = DEFAULT_AUTONOMY,
    ) -> None:
        self.store = store
        self.complete = complete
        self.profile_getter = profile_getter
        self.actor = actor or open_actor()
        self.observer = observer
        self.planner = planner
        self.autonomy = AutonomyController(default_autonomy, max_steps)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._approval_wait = threading.Event()
        self._approval_secrets: dict[str, str] = {}
        self.approver = None
        self.state: dict[str, Any] = self._idle_state()

    def _idle_state(self) -> dict[str, Any]:
        return {
            "running": False,
            "stopping": False,
            "autonomy": self.autonomy.level,
            "step": 0,
            "max_steps": self.autonomy.max_steps,
            "conversation_id": None,
            "prompt": "",
            "last_action": None,
            "last_error": "",
            "indicator": False,
            "summary": "",
        }

    def status(self) -> dict[str, Any]:
        with self._lock:
            data = dict(self.state)
        data["indicator"] = indicator_active()
        data["autonomy"] = self.autonomy.level
        data["max_steps"] = self.autonomy.max_steps
        return data

    def set_autonomy(self, level: str) -> dict[str, Any]:
        chosen = self.autonomy.set_level(level)
        with self._lock:
            self.state["autonomy"] = chosen
        return self.status()

    def observe(self, target: str = "screen") -> dict[str, Any]:
        if self.observer is not None:
            return self.observer(target)
        tree = load_tree()
        shot = None
        error = ""
        try:
            shot = capture_screen(target=target, tree=tree)
        except AgenticError as exc:
            error = exc.message
        except Exception:
            error = "Capture indisponible."
        image_b64 = ""
        if shot and Path(shot["path"]).is_file():
            image_b64 = base64.b64encode(Path(shot["path"]).read_bytes()).decode("ascii")
        return {
            "tree": tree,
            "summary": summarize_tree(tree),
            "screenshot": shot,
            "image_b64": image_b64,
            "capture_error": error,
            "password_boxes": tree.get("password_boxes") or [],
        }

    def start(self, body: dict[str, Any]) -> dict[str, Any]:
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            raise AgenticError("Décrivez la tâche à accomplir sur l'écran.", code="requete")
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise AgenticError("Une boucle Computer Use est déjà en cours.", code="occupe", status=409)
            if self.state.get("running"):
                raise AgenticError("Une boucle Computer Use est déjà en cours.", code="occupe", status=409)
            if body.get("autonomy"):
                self.autonomy.set_level(str(body.get("autonomy")))
            if body.get("max_steps"):
                self.autonomy.max_steps = max(1, min(40, int(body.get("max_steps"))))
            self._stop = threading.Event()
            stop = self._stop
            self.state = self._idle_state()
            self.state.update(
                {
                    "running": True,
                    "autonomy": self.autonomy.level,
                    "max_steps": self.autonomy.max_steps,
                    "conversation_id": body.get("conversation_id"),
                    "prompt": prompt,
                }
            )
        self._thread = threading.Thread(
            target=self._run,
            args=(prompt, body.get("conversation_id"), str(body.get("target") or "screen"), stop),
            name="agenticd-computer",
            daemon=True,
        )
        self._thread.start()
        return self.status()

    def stop(self, reason: str = "Arrêt d'urgence") -> dict[str, Any]:
        self._stop.set()
        self._approval_wait.set()
        try:
            self.actor.kill_all()
        except Exception:
            pass
        hide_indicator()
        with self._lock:
            self.state["stopping"] = True
            self.state["running"] = False
            self.state["indicator"] = False
            self.state["last_error"] = reason
            cid = self.state.get("conversation_id")
        self.store.add_action("computer", "Arrêt d'urgence", reason, "stopped", cid)
        write_audit({"kind": "stop", "reason": reason, "conversation_id": cid})
        return self.status()

    def notify_approval(self) -> None:
        self._approval_wait.set()

    def _journal(self, label: str, detail: str, status: str, cid: str | None) -> None:
        self.store.add_action("computer", label, detail, status, cid)
        write_audit(
            {
                "kind": "computer",
                "label": label,
                "detail": detail,
                "status": status,
                "conversation_id": cid,
                "autonomy": self.autonomy.level,
            }
        )

    def _plan(self, prompt: str, observation: dict[str, Any], history: list[str]) -> dict[str, Any]:
        if self.planner is not None:
            return self.planner(
                {
                    "prompt": prompt,
                    "observation": observation,
                    "history": history,
                    "autonomy": self.autonomy.level,
                }
            )
        vision_note = ""
        image_b64 = observation.get("image_b64") or ""
        if image_b64:
            try:
                vision = self.complete(
                    "vision",
                    {
                        "messages": [
                            {
                                "role": "user",
                                "content": [
                                    {
                                        "type": "text",
                                        "text": "Décris l'interface visible. Ignore les zones masquées.",
                                    },
                                    {
                                        "type": "image_url",
                                        "image_url": {"url": f"data:image/png;base64,{image_b64}"},
                                    },
                                ],
                            }
                        ],
                        "max_tokens": 256,
                        "temperature": 0.1,
                    },
                )
                vision_note = str(vision.get("content") or "")
            except AgenticError as exc:
                vision_note = f"(vision indisponible : {exc.message})"
        user = (
            f"Tâche : {prompt}\n"
            f"Autonomie : {self.autonomy.level}\n"
            f"Historique : {' | '.join(history[-6:]) or 'aucun'}\n"
            f"Arbre AT-SPI2 :\n{observation.get('summary') or ''}\n"
            f"Vision : {vision_note or 'non utilisée'}\n"
            "Propose la prochaine action JSON."
        )
        reply = self.complete(
            "chat",
            {
                "messages": [
                    {"role": "system", "content": PLANNER_SYSTEM},
                    {"role": "user", "content": user},
                ],
                "max_tokens": 256,
                "temperature": 0.1,
            },
        )
        return parse_action(str(reply.get("content") or ""))

    def decide_human(self, pid: str, decision: str, confirm: str) -> dict[str, Any]:
        expected = self._approval_secrets.get(pid)
        if not expected or not hmac.compare_digest(str(confirm), str(expected)):
            raise AgenticError(
                "Cette validation doit être confirmée dans la fenêtre prévue.",
                code="validation",
                status=403,
            )
        decided = self.store.decide_approval(pid, decision)
        self._approval_secrets.pop(pid, None)
        self.notify_approval()
        return decided

    def _ask_human(self, approval: dict[str, Any]) -> None:
        secret = secrets_token()
        self._approval_secrets[str(approval["id"])] = secret
        if self.approver is not None:
            self.approver(approval, secret)
            return
        if os.environ.get("AGENTICD_COMPUTER") == "mock" or os.environ.get("AGENTICD_APPROVAL") == "manual":
            return
        _launch_dialog(approval, secret)

    def _wait_approval(self, pid: str, stop: threading.Event) -> str:
        deadline = time.time() + 180
        while time.time() < deadline and not stop.is_set():
            current = self.store.get_approval(pid)
            if current["status"] != "pending":
                return str(current["status"])
            self._approval_wait.wait(0.1)
            self._approval_wait.clear()
        if stop.is_set():
            return "stopped"
        return "timeout"

    def _run(self, prompt: str, cid: str | None, target: str, stop: threading.Event) -> None:
        history: list[str] = []
        show_indicator()
        with self._lock:
            self.state["indicator"] = True
        self._journal("Computer Use démarré", f"autonomie {self.autonomy.level}", "running", cid)
        summary = ""
        try:
            for step in range(1, self.autonomy.max_steps + 1):
                if stop.is_set():
                    summary = "Boucle interrompue par l'arrêt d'urgence."
                    break
                with self._lock:
                    self.state["step"] = step
                observation = self.observe(target)
                tree = observation.get("tree") or {}
                if tree.get("unavailable") and self.autonomy.level != "observation":
                    summary = "AT-SPI est indisponible : aucune action n'est exécutée."
                    self._journal("Accessibilité", summary, "blocked", cid)
                    break
                self._journal(
                    f"Observation {step}",
                    f"{observation.get('screenshot', {}) and observation['screenshot'].get('masked_boxes', 0)} champ(s) masqué(s)",
                    "done",
                    cid,
                )
                if stop.is_set():
                    summary = "Boucle interrompue par l'arrêt d'urgence."
                    break
                try:
                    action = normalize_action(self._plan(prompt, observation, history))
                except AgenticError as exc:
                    self._journal("Planification", exc.message, "error", cid)
                    summary = exc.message
                    break
                except json.JSONDecodeError:
                    self._journal("Planification", "JSON illisible", "error", cid)
                    summary = "Le planificateur a renvoyé un JSON illisible."
                    break
                with self._lock:
                    self.state["last_action"] = redact_obj(action)
                kind = str(action.get("type") or "")
                if kind in {"done", "explain"}:
                    summary = str(action.get("summary") or action.get("text") or "Tâche terminée.")
                    self._journal("Terminé", summary, "done", cid)
                    break
                tree = observation.get("tree") or {}
                password_target = hits_password(action, tree)
                decision = self.autonomy.decide(
                    action,
                    step,
                    password_target=password_target,
                    sensitive_context=sensitive_context(action, tree),
                )
                label = f"{kind} ({decision['risk']})"
                if not decision["allow"] and not decision["approval"]:
                    self._journal(label, str(decision["reason"]), "blocked", cid)
                    history.append(f"{kind} bloqué")
                    if self.autonomy.level == "observation":
                        summary = (
                            "Mode observation : l'agent a vu l'écran et n'a exécuté aucune action. "
                            + str(action.get("summary") or "")
                        )
                        break
                    if "Plafond" in str(decision["reason"]):
                        summary = str(decision["reason"])
                        break
                    continue
                if decision["approval"]:
                    approval = self.store.create_approval(
                        f"Computer Use : {kind}",
                        json.dumps(redact_obj(action), ensure_ascii=False),
                        cid,
                    )
                    self._journal(label, "en attente de validation", "pending", cid)
                    self._ask_human(approval)
                    verdict = self._wait_approval(approval["id"], stop)
                    if verdict != "allowed":
                        self._journal(label, f"décision {verdict}", "denied", cid)
                        summary = "Action refusée ou interrompue."
                        break
                if stop.is_set():
                    summary = "Boucle interrompue par l'arrêt d'urgence."
                    break
                if decision["execute"] or decision["approval"]:
                    if password_target and kind == "type":
                        self._journal(label, "saisie dans un champ masqué refusée", "blocked", cid)
                        summary = "La saisie dans un champ mot de passe est refusée."
                        break
                    try:
                        result = self.actor.execute(action)
                    except AgenticError as exc:
                        self._journal(label, exc.message, "error", cid)
                        summary = exc.message
                        break
                    self._journal(label, json.dumps(redact_obj(result), ensure_ascii=False), "done", cid)
                    history.append(kind)
            else:
                summary = f"Plafond de {self.autonomy.max_steps} étapes atteint."
                self._journal("Plafond d'étapes", summary, "blocked", cid)
        finally:
            hide_indicator()
            with self._lock:
                self.state["running"] = False
                self.state["stopping"] = False
                self.state["indicator"] = False
                self.state["summary"] = summary
            if cid and summary:
                try:
                    self.store.add_message(cid, "assistant", summary)
                except AgenticError:
                    pass
            write_audit({"kind": "finish", "summary": summary, "conversation_id": cid})
