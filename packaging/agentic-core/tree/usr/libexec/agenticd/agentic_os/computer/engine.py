# Boucle Computer Use d'agenticd. GNU GPL v3.
"""Observation hybride, planification, autonomie, journal et arrêt d'urgence."""

from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable

from ..errors import AgenticError
from ..redact import redact_obj
from .actions import ALLOWED_ACTIONS, open_actor
from .atspi import load_tree, summarize_tree
from .audit import write_audit
from .autonomy import DEFAULT_AUTONOMY, DEFAULT_MAX_STEPS, AutonomyController, normalize_autonomy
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
    return data


def hits_password(action: dict[str, Any], tree: dict[str, Any]) -> bool:
    if str(action.get("type") or "") not in {"click", "double_click", "type", "right_click"}:
        return False
    try:
        x = int(action.get("x"))
        y = int(action.get("y"))
    except (TypeError, ValueError):
        return str(action.get("type")) == "type" and bool(tree.get("password_boxes"))
    for box in tree.get("password_boxes") or []:
        bx, by, bw, bh = box
        if bx <= x <= bx + bw and by <= y <= by + bh:
            return True
    return False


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
            if self.state.get("running"):
                raise AgenticError("Une boucle Computer Use est déjà en cours.", code="occupe", status=409)
            if body.get("autonomy"):
                self.autonomy.set_level(str(body.get("autonomy")))
            if body.get("max_steps"):
                self.autonomy.max_steps = max(1, min(40, int(body.get("max_steps"))))
            self._stop.clear()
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
            args=(prompt, body.get("conversation_id"), str(body.get("target") or "screen")),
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

    def _wait_approval(self, pid: str) -> str:
        deadline = time.time() + 180
        while time.time() < deadline and not self._stop.is_set():
            current = self.store.get_approval(pid)
            if current["status"] != "pending":
                return str(current["status"])
            self._approval_wait.wait(0.1)
            self._approval_wait.clear()
        if self._stop.is_set():
            return "stopped"
        return "timeout"

    def _run(self, prompt: str, cid: str | None, target: str) -> None:
        history: list[str] = []
        show_indicator()
        with self._lock:
            self.state["indicator"] = True
        self._journal("Computer Use démarré", f"autonomie {self.autonomy.level}", "running", cid)
        summary = ""
        try:
            for step in range(1, self.autonomy.max_steps + 1):
                if self._stop.is_set():
                    summary = "Boucle interrompue par l'arrêt d'urgence."
                    break
                with self._lock:
                    self.state["step"] = step
                observation = self.observe(target)
                self._journal(
                    f"Observation {step}",
                    f"{observation.get('screenshot', {}) and observation['screenshot'].get('masked_boxes', 0)} champ(s) masqué(s)",
                    "done",
                    cid,
                )
                if self._stop.is_set():
                    summary = "Boucle interrompue par l'arrêt d'urgence."
                    break
                try:
                    action = self._plan(prompt, observation, history)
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
                password_target = hits_password(action, observation.get("tree") or {})
                decision = self.autonomy.decide(action, step, password_target=password_target)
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
                    verdict = self._wait_approval(approval["id"])
                    if verdict != "allowed":
                        self._journal(label, f"décision {verdict}", "denied", cid)
                        summary = "Action refusée ou interrompue."
                        break
                if self._stop.is_set():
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
