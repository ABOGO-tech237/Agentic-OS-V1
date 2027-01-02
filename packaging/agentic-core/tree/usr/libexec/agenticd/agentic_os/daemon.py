# Serveur HTTP Unix et loopback. GNU GPL v3.
"""API locale d'agenticd pour les futurs clients."""

from __future__ import annotations

import json
import os
import secrets
import select
import socket
import socketserver
import stat
import struct
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import VERSION
from .adapters import content_as_text
from .computer.autonomy import DEFAULT_AUTONOMY, DEFAULT_MAX_STEPS, normalize_autonomy
from .computer.engine import ComputerEngine
from .config import ROLES, load_config, save_user_overlay
from .errors import AgenticError
from .paths import data_dir, db_path, port_path, socket_path, token_path
from .profiles import ProfileManager, open_controller
from .http_client import cancel_stream, clear_cancel, request_json
from .key_bindings import (
    arm_presence_baseline,
    binding_for,
    endpoint_of,
    forget_binding,
    forget_presence,
    key_recorded,
    presence_known,
    record_presence,
    remember_binding,
    remember_official_binding,
    unlock_keyring_session,
    verify_key_binding,
)
from .redact import redact_obj, redact_text
from .router import Router
from .secrets import MemorySecretStore, SecretStore, open_store, require_key
from .store import Store

SO_PEERCRED = getattr(socket, "SO_PEERCRED", 17)


def _url_host(url: str) -> str:
    from urllib.parse import urlparse

    return (urlparse(url).hostname or "").lower()


def _allowed_base_url(url: str) -> bool:
    from urllib.parse import urlparse

    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https" and host:
        return True
    return parsed.scheme == "http" and host in {"127.0.0.1", "localhost", "::1"}


def ensure_token(path: Path, rotate: bool = False) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and not rotate:
        mode = stat.S_IMODE(path.stat().st_mode)
        if mode != 0o600:
            raise AgenticError(
                "Le jeton loopback n'est pas en mode 0600.",
                code="jeton",
                status=500,
            )
        return path.read_text(encoding="utf-8").strip()
    token = secrets.token_hex(32)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(token + "\n")
    os.replace(tmp, path)
    os.chmod(path, 0o600)
    return token


def peer_uid(conn: socket.socket) -> int | None:
    try:
        creds = conn.getsockopt(socket.SOL_SOCKET, SO_PEERCRED, struct.calcsize("3i"))
        _pid, uid, _gid = struct.unpack("3i", creds)
        return int(uid)
    except OSError:
        return None


class App:
    def __init__(
        self,
        config: dict[str, Any] | None = None,
        store: Store | None = None,
        secrets_store: SecretStore | None = None,
        profiles: ProfileManager | None = None,
    ) -> None:
        self.config = config or load_config()
        data_dir().mkdir(parents=True, exist_ok=True)
        try:
            self.db = store or Store(db_path())
        except (AgenticError, OSError) as exc:
            print(f"agenticd: base refusée ({exc})", file=sys.stderr)
            fallback = data_dir() / "agenticd-memory.sqlite"
            self.db = Store(fallback)
        self.secrets = secrets_store or open_store()
        arm_presence_baseline()
        default_profile = str(self.config["daemon"]["profile"])
        self.profiles = profiles or ProfileManager(self.db, open_controller(), default_profile)
        self.router = Router(self.config, self.secrets)
        self.token = ensure_token(token_path())
        computer_cfg = self.config.get("computer") or {}
        self.computer = ComputerEngine(
            store=self.db,
            complete=self._complete_role,
            profile_getter=lambda: self.profiles.profile,
            max_steps=int(computer_cfg.get("max_steps") or DEFAULT_MAX_STEPS),
            default_autonomy=str(computer_cfg.get("default_autonomy") or DEFAULT_AUTONOMY),
        )
        self._cancelled: set[str] = set()
        self._local_inflight = 0
        self._local_lock = threading.Lock()
        self._profile_lock = threading.Lock()
        self._persisted_requests: set[str] = set()
        self._key_hosts: dict[str, str] = {}
        self._lock = threading.Lock()
        self._worker_stop = threading.Event()
        self._worker = threading.Thread(target=self._work_loop, name="agenticd-tasks", daemon=True)

    def _complete_role(self, role: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self.router.complete(role, self.profiles.profile, payload)

    def start_worker(self) -> None:
        if not self._worker.is_alive():
            self._worker.start()

    def stop_worker(self) -> None:
        self._worker_stop.set()

    def apply_startup_profile(self) -> None:
        with self._profile_lock:
            try:
                self.profiles.apply()
            except AgenticError as exc:
                # Un échec du modèle local ne doit pas arrêter agenticd.
                print(f"agenticd: profil de démarrage non appliqué ({exc.message})", file=sys.stderr)

    def health(self) -> dict[str, Any]:
        return {"ok": True, "service": "agenticd", "version": VERSION}

    def status(self) -> dict[str, Any]:
        info = self.profiles.status()
        return {
            "ok": True,
            "version": VERSION,
            "profile": info["profile"],
            "local_server": info["local_server"],
            "socket": str(socket_path()),
            "loopback": (
                f"{self.config['daemon']['loopback_host']}:"
                f"{self.config['daemon']['loopback_port']}"
            ),
            "conversations": len(self.db.list_conversations()),
            "tasks": len(self.db.list_tasks()),
            "computer": self.computer.status(),
            **self._local_slot_fields(),
        }

    def _local_begin(self) -> bool:
        if self.profiles.profile not in {"local", "hybrid"}:
            return False
        with self._local_lock:
            self._local_inflight += 1
        from .adapters import note_local_slot_change

        note_local_slot_change()
        return True

    def _local_end(self) -> None:
        ended = False
        with self._local_lock:
            if self._local_inflight > 0:
                self._local_inflight -= 1
                ended = True
        if ended:
            from .adapters import note_local_slot_change

            note_local_slot_change()

    def _local_service_active(self) -> bool:
        checker = getattr(self.profiles, "local_active", None)
        if not callable(checker):
            return False
        try:
            return bool(checker())
        except Exception:
            return False

    def _local_health(self) -> bool | None:
        from .adapters import local_server_started

        spec = (self.config.get("providers") or {}).get("local") or {}
        base = str(spec.get("base_url") or "http://127.0.0.1:8088/v1")
        try:
            return local_server_started(base)
        except Exception:
            return None

    def _local_model_tracked(self) -> bool:
        """Vrai si un modèle local est suivi : profil, clé, et service ou santé."""
        if self.profiles.profile not in {"local", "hybrid"}:
            return False
        from .adapters import local_key_path

        if not local_key_path().is_file():
            return False
        # Service actif : un échec de /health reste un état inconnu, pas une absence.
        if self._local_service_active():
            return True
        return self._local_health() is True

    def _local_slot_fields(self) -> dict[str, bool | None]:
        """Une seule sonde /metrics par appel de statut."""
        with self._local_lock:
            inflight = self._local_inflight
        if inflight > 0:
            return {"local_slot_busy": True, "local_slot_unknown": False}
        if not self._local_model_tracked():
            return {"local_slot_busy": None, "local_slot_unknown": False}
        health = self._local_health()
        if health is not True:
            # /health en échec ou en délai, alors que le service peut être actif.
            return {"local_slot_busy": True, "local_slot_unknown": True}
        from .adapters import local_slot_busy

        spec = (self.config.get("providers") or {}).get("local") or {}
        base = str(spec.get("base_url") or "http://127.0.0.1:8088/v1")
        try:
            probed = local_slot_busy(base)
        except Exception:
            probed = None
        return {
            "local_slot_busy": probed is not False,
            "local_slot_unknown": probed is None,
        }

    def _local_slot_busy(self) -> bool | None:
        return self._local_slot_fields()["local_slot_busy"]

    def _local_slot_unknown(self) -> bool:
        return bool(self._local_slot_fields()["local_slot_unknown"])

    def handle(self, method: str, path: str, body: dict[str, Any] | None) -> tuple[int, dict[str, Any]]:
        try:
            return self._dispatch(method, path, body or {})
        except AgenticError as exc:
            return exc.status, {"ok": False, "error": exc.message, "code": exc.code}
        except Exception:
            return 500, {"ok": False, "error": "Erreur interne du daemon.", "code": "interne"}

    def _dispatch(self, method: str, path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        parsed = urlparse(path)
        route = parsed.path.rstrip("/") or "/"
        if method == "GET" and route == "/health":
            return 200, self.health()
        if method == "GET" and route == "/v1/status":
            return 200, self.status()
        if method == "GET" and route == "/v1/profile":
            return 200, {"ok": True, **self.profiles.status()}
        if method == "PUT" and route == "/v1/profile":
            with self._profile_lock:
                profile = self.profiles.apply(str(body.get("profile") or ""))
            return 200, {"ok": True, **self.profiles.status(), "profile": profile}
        if method == "GET" and route == "/v1/conversations":
            query = parse_qs(parsed.query).get("q", [""])[0]
            return 200, {"ok": True, "conversations": self.db.list_conversations(query)}
        if method == "POST" and route == "/v1/conversations":
            conv = self.db.create_conversation(str(body.get("title") or "Conversation"))
            return 201, {"ok": True, "conversation": conv}
        if route.startswith("/v1/conversations/"):
            return self._conversation(method, route, body)
        if method == "POST" and route == "/v1/chat":
            return 200, {"ok": True, "reply": self._chat(body)}
        if method == "POST" and route == "/v1/chat/cancel":
            request_id = str(body.get("request_id") or "")
            if request_id:
                self._remember_cancel(request_id)
                cancel_stream(request_id)
            return 200, {"ok": True, "cancelled": bool(request_id)}
        if method == "GET" and route == "/v1/catalog":
            return 200, {"ok": True, **self.catalog()}
        if method == "PUT" and route.startswith("/v1/roles/"):
            role = route.split("/")[-1]
            return 200, {"ok": True, **self.set_role(role, body)}
        if method == "PUT" and route.startswith("/v1/providers/"):
            provider = route.split("/")[-1]
            return 200, {"ok": True, **self.set_provider(provider, body)}
        if method == "GET" and route == "/v1/actions":
            cid = parse_qs(parsed.query).get("conversation_id", [None])[0]
            return 200, {"ok": True, "actions": self.db.list_actions(cid)}
        if method == "POST" and route == "/v1/actions":
            action = self.db.add_action(
                str(body.get("kind") or "info"),
                str(body.get("label") or "Action"),
                str(body.get("detail") or ""),
                str(body.get("status") or "done"),
                body.get("conversation_id"),
            )
            return 201, {"ok": True, "action": action}
        if method == "GET" and route == "/v1/approvals":
            status_filter = parse_qs(parsed.query).get("status", [None])[0]
            return 200, {"ok": True, "approvals": self.db.list_approvals(status_filter)}
        if method == "POST" and route == "/v1/approvals":
            approval = self.db.create_approval(
                str(body.get("action") or "action"),
                str(body.get("detail") or ""),
                body.get("conversation_id"),
            )
            return 201, {"ok": True, "approval": approval}
        if method == "POST" and route.startswith("/v1/approvals/"):
            pid = route.split("/")[-1]
            decided = self.computer.decide_human(
                pid,
                str(body.get("decision") or ""),
                str(body.get("confirm") or ""),
            )
            return 200, {"ok": True, "approval": decided}
        if method == "GET" and route == "/v1/computer":
            return 200, {"ok": True, **self.computer.status()}
        if method == "GET" and route == "/v1/computer/status":
            return 200, {"ok": True, **self.computer.status()}
        if method == "POST" and route == "/v1/computer/observe":
            target = str(body.get("target") or "screen")
            observation = self.computer.observe(target)
            observation.pop("image_b64", None)
            return 200, {"ok": True, "observation": redact_obj(observation)}
        if method == "POST" and route == "/v1/computer/start":
            return 202, {"ok": True, **self.computer.start(body)}
        if method == "POST" and route == "/v1/computer/stop":
            reason = str(body.get("reason") or "Arrêt d'urgence")
            return 200, {"ok": True, **self.computer.stop(reason)}
        if method == "PUT" and route == "/v1/computer/autonomy":
            level = normalize_autonomy(str(body.get("autonomy") or body.get("level") or ""))
            return 200, {"ok": True, **self.computer.set_autonomy(level)}
        if method == "GET" and route == "/v1/tasks":
            return 200, {"ok": True, "tasks": self.db.list_tasks()}
        if method == "POST" and route == "/v1/tasks":
            kind = str(body.get("kind") or "chat")
            task = self.db.enqueue_task(kind, body.get("payload") or body)
            return 201, {"ok": True, "task": task}
        if method == "GET" and route.startswith("/v1/tasks/"):
            tid = route.split("/")[-1]
            return 200, {"ok": True, "task": self.db.get_task(tid)}
        if route.startswith("/v1/secrets/"):
            return self._secrets(method, route, body)
        raise AgenticError("Route inconnue.", code="route", status=404)

    def _conversation(self, method: str, route: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        parts = route.split("/")
        if len(parts) < 4:
            raise AgenticError("Route inconnue.", code="route", status=404)
        cid = parts[3]
        if method == "GET" and len(parts) == 4:
            return 200, {"ok": True, "conversation": self.db.get_conversation(cid)}
        if method == "PUT" and len(parts) == 4:
            conv = self.db.rename_conversation(cid, str(body.get("title") or ""))
            return 200, {"ok": True, "conversation": conv}
        if method == "DELETE" and len(parts) == 4:
            self.db.delete_conversation(cid)
            return 200, {"ok": True, "deleted": True, "id": cid}
        if method == "POST" and len(parts) == 5 and parts[4] == "messages":
            msg = self.db.add_message(cid, str(body.get("role") or "user"), str(body.get("content") or ""))
            return 201, {"ok": True, "message": msg}
        raise AgenticError("Route inconnue.", code="route", status=404)

    def _key_present(self, provider: str) -> bool:
        from .secrets import MemorySecretStore

        if isinstance(self.secrets, MemorySecretStore):
            try:
                return bool(self.secrets.has_key(provider))
            except AgenticError:
                return False
        return key_recorded(provider)

    def _sync_key_presence(self, provider: str) -> None:
        from .secrets import MemorySecretStore

        if isinstance(self.secrets, MemorySecretStore):
            return
        try:
            present = bool(self.secrets.has_key(provider))
        except AgenticError:
            return
        if not presence_known(provider) or key_recorded(provider) != present:
            record_presence(provider, present)
            arm_presence_baseline()

    def catalog(self) -> dict[str, Any]:
        profile = self.profiles.profile
        providers = []
        for name, spec in self.config["providers"].items():
            adapter = str(spec.get("adapter") or "")
            needs_key = adapter != "local_llama" and str(spec.get("auth") or "required") != "optional"
            present = False
            if needs_key:
                present = self._key_present(name)
            providers.append(
                {
                    "id": name,
                    "adapter": adapter,
                    "model": spec.get("model"),
                    "base_url": spec.get("base_url"),
                    "needs_key": needs_key,
                    "secret_present": present if needs_key else None,
                }
            )
        roles = {}
        for role in ROLES:
            chain = list(self.config["roles"][role][profile])
            first = chain[0]
            roles[role] = {
                "chain": chain,
                "provider": first,
                "model": self.config["providers"][first].get("model"),
            }
        return {
            "profile": profile,
            "local_server": self.profiles.status()["local_server"],
            "providers": providers,
            "roles": roles,
        }

    def set_role(self, role: str, body: dict[str, Any]) -> dict[str, Any]:
        if role not in ROLES:
            raise AgenticError(
                f"Rôle inconnu : {role}. Rôles admis : chat, vision, office, code.",
                code="role",
            )
        provider = str(body.get("provider") or "")
        if provider not in self.config["providers"]:
            raise AgenticError(f"Fournisseur inconnu : {provider}.", code="fournisseur")
        model = str(body.get("model") or self.config["providers"][provider].get("model") or "")
        profile = self.profiles.profile
        chain = [provider] + [
            item for item in self.config["roles"][role][profile] if item != provider
        ]
        overlay = {
            "providers": {provider: {"model": model}} if model else {},
            "roles": {role: {profile: chain}},
        }
        save_user_overlay(overlay)
        self.config = load_config()
        self.router = Router(self.config, self.secrets)
        return self.catalog()

    def set_provider(self, provider: str, body: dict[str, Any]) -> dict[str, Any]:
        if provider not in self.config["providers"]:
            raise AgenticError(f"Fournisseur inconnu : {provider}.", code="fournisseur")
        overlay_spec: dict[str, Any] = {}
        model = str(body.get("model") or "").strip()
        base_url = str(body.get("base_url") or "").strip()
        if model:
            overlay_spec["model"] = model
        if base_url:
            if not _allowed_base_url(base_url):
                raise AgenticError(
                    "L'URL du fournisseur doit être en https, sauf pour la boucle locale.",
                    code="config",
                )
            overlay_spec["base_url"] = base_url.rstrip("/")
            new_host = _url_host(base_url)
            has_key = self.secrets.has_key(provider)
            spec_now = dict(self.config["providers"].get(provider) or {})
            spec_now["base_url"] = base_url
            if has_key:
                try:
                    verify_key_binding(provider, spec_now, self.secrets)
                except AgenticError:
                    if not body.get("confirm_host_change"):
                        raise
                    remember_binding(provider, base_url)
                    self._key_hosts[provider] = new_host
        if not overlay_spec:
            raise AgenticError(
                "Indiquez un modèle ou une URL de fournisseur.",
                code="config",
            )
        save_user_overlay({"providers": {provider: overlay_spec}})
        self.config = load_config()
        self.router = Router(self.config, self.secrets)
        return self.catalog()

    def probe_provider(self, provider: str, ephemeral_key: str = "") -> dict[str, Any]:
        if provider not in self.config["providers"]:
            raise AgenticError(f"Fournisseur inconnu : {provider}.", code="fournisseur")
        spec = self.config["providers"][provider]
        adapter = str(spec.get("adapter") or "")
        ephemeral = (ephemeral_key or "").strip()
        if adapter != "local_llama" and not ephemeral:
            self._sync_key_presence(provider)
            require_key(self.secrets, provider)
        key = ephemeral or None
        if not key and self.secrets.has_key(provider):
            self._sync_key_presence(provider)
            verify_key_binding(provider, spec, self.secrets)
        if os.environ.get("AGENTICD_PROBE", "") == "mock":
            return {
                "ok": True,
                "provider": provider,
                "present": True,
                "verified": True,
                "reachable": True,
            }
        if not key and (adapter != "local_llama" or str(spec.get("auth") or "required") != "optional"):
            try:
                key = self.secrets.get_key(provider)
            except AgenticError:
                key = None
        headers: dict[str, str] = {}
        base = str(spec.get("base_url") or "").rstrip("/")
        if adapter == "anthropic_messages":
            if key:
                headers["x-api-key"] = key
            headers["anthropic-version"] = "2023-06-01"
            url = base + "/v1/models" if not base.endswith("/v1") else base + "/models"
        elif adapter == "local_llama":
            import urllib.error
            import urllib.request

            try:
                with urllib.request.urlopen("http://127.0.0.1:8088/health", timeout=8) as response:
                    if int(getattr(response, "status", 200) or 200) >= 400:
                        raise AgenticError(
                            "Le modèle local ne répond pas.",
                            code="reseau",
                            status=503,
                        )
            except AgenticError:
                raise
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                raise AgenticError(
                    "Le modèle local (emperor-ia-server) n'est pas joignable.",
                    code="reseau",
                    status=503,
                ) from exc
            return {
                "ok": True,
                "provider": provider,
                "present": True,
                "verified": True,
                "reachable": True,
            }
        else:
            if key:
                headers["Authorization"] = f"Bearer {key}"
            url = base + "/models" if base.endswith("/v1") else base + "/v1/models"
        request_json(provider, "GET", url, headers, None, timeout=12.0)
        return {
            "ok": True,
            "provider": provider,
            "present": True,
            "verified": True,
            "reachable": True,
        }

    def prepare_chat(self, body: dict[str, Any]) -> tuple[str, dict[str, Any], str | None, str]:
        role = str(body.get("role") or "chat")
        messages = body.get("messages")
        prompt = str(body.get("prompt") or "")
        attachments = body.get("attachments") or []
        if attachments:
            prompt = self._apply_attachments(prompt, attachments, messages)
            if body.get("prompt") is not None:
                body["prompt"] = prompt
        if not messages and prompt:
            messages = [{"role": "user", "content": prompt}]
        elif messages and attachments:
            messages = list(messages)
            last = dict(messages[-1])
            last["content"] = self._apply_attachments(
                content_as_text(last.get("content")),
                attachments,
                None,
            )
            messages[-1] = last
        payload = {
            "messages": messages,
            "model": body.get("model"),
            "max_tokens": body.get("max_tokens"),
            "temperature": body.get("temperature", 0.2),
            "attachments": attachments,
            "allow_external_fallback": bool(body.get("allow_external_fallback")),
            "request_id": str(body.get("request_id") or ""),
        }
        cid = body.get("conversation_id")
        user_text = content_as_text(
            prompt or (messages[-1]["content"] if messages else "")
        )
        return role, payload, str(cid) if cid else None, user_text

    def _apply_attachments(
        self,
        prompt: str,
        attachments: list[Any],
        _messages: Any,
    ) -> Any:
        texts = [prompt] if prompt else []
        images: list[dict[str, Any]] = []
        for item in attachments:
            if not isinstance(item, dict):
                raise AgenticError("Pièce jointe mal formée.", code="requete")
            name = str(item.get("name") or "fichier")
            mime = str(item.get("mime") or "text/plain")
            if mime.startswith("image/") and item.get("image_b64"):
                images.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime};base64,{item['image_b64']}"},
                    }
                )
                texts.append(f"[Capture d'écran jointe : {name}]")
            elif item.get("text") is not None:
                texts.append(f"--- {name} ---\n{item.get('text')}")
            else:
                raise AgenticError(
                    f"La pièce jointe {name} n'est pas lisible.",
                    code="requete",
                )
        joined = "\n\n".join(part for part in texts if part)
        if images:
            return [{"type": "text", "text": joined}, *images]
        return joined

    def _persist_user(self, cid: str | None, user_text: str, request_id: str = "") -> None:
        if not cid or not user_text:
            return
        dedup = f"{cid}\0{request_id}" if request_id else ""
        if dedup and (dedup in self._persisted_requests or self.db.request_persisted(cid, request_id)):
            self._persisted_requests.add(dedup)
            return
        self.db.add_message(cid, "user", user_text)
        if dedup:
            self._persisted_requests.add(dedup)
            self.db.remember_request(cid, request_id)
            self._trim_request_ids()

    def _persist_assistant(self, cid: str | None, reply: dict[str, Any]) -> None:
        if cid:
            self.db.add_message(cid, "assistant", str(reply.get("content") or ""))

    def _persist_chat(self, cid: str | None, user_text: str, reply: dict[str, Any]) -> None:
        self._persist_user(cid, user_text)
        self._persist_assistant(cid, reply)

    def _image_refusal(self, body: dict[str, Any]) -> str:
        if self.profiles.profile != "local":
            return ""
        for item in body.get("attachments") or []:
            if not isinstance(item, dict):
                continue
            mime = str(item.get("mime") or "")
            if mime.startswith("image/") or item.get("image_b64"):
                return (
                    "Le modèle local ne lit pas les images. "
                    "La capture n'a pas été transmise. "
                    "Décrivez-la, ou passez au profil API."
                )
        return ""

    def _chat(self, body: dict[str, Any]) -> dict[str, Any]:
        role, payload, cid, user_text = self.prepare_chat(body)
        request_id = str(body.get("request_id") or "")
        if self._cancel_pending(request_id):
            self._consume_cancel(request_id)
            raise AgenticError("Envoi arrêté.", code="annule", status=409)
        persist_user = user_text if (body.get("prompt") or body.get("attachments")) else ""
        self._persist_user(cid, persist_user, request_id)
        refusal = self._image_refusal(body)
        if refusal:
            reply = {"content": refusal, "role": role, "profile": self.profiles.profile}
            self._persist_assistant(cid, reply)
            self._forget_request(str(body.get("request_id") or ""))
            return redact_obj(reply)
        if self._cancel_pending(request_id):
            self._consume_cancel(request_id)
            raise AgenticError("Envoi arrêté.", code="annule", status=409)
        action = self.db.add_action(
            "chat",
            "Génération de la réponse",
            f"rôle {role}",
            "running",
            cid,
        )
        tracked = self._local_begin()
        try:
            try:
                reply = self.router.complete(role, self.profiles.profile, payload)
            except AgenticError as exc:
                self.db.finish_action(action["id"], "error", exc.message)
                # L'identifiant persisté reste, pour qu'un nouvel essai
                # n'enregistre pas le message utilisateur une seconde fois.
                raise
            if self._cancel_pending(request_id):
                self.db.finish_action(action["id"], "cancelled", "Envoi arrêté.")
                self._consume_cancel(request_id)
                raise AgenticError("Envoi arrêté.", code="annule", status=409)
            self.db.finish_action(action["id"], "done", str(reply.get("provider") or ""))
            if str(reply.get("content") or ""):
                self._persist_assistant(cid, reply)
            self._forget_request(str(body.get("request_id") or ""))
            return redact_obj(reply)
        finally:
            if tracked:
                self._local_end()

    def stream_chat(self, body: dict[str, Any]):
        role, payload, cid, user_text = self.prepare_chat(body)
        request_id = str(body.get("request_id") or "")
        if self._cancel_pending(request_id):
            self._consume_cancel(request_id)
            yield {"type": "error", "error": "Envoi arrêté.", "code": "annule"}
            return
        persist_user = user_text if (body.get("prompt") or body.get("attachments")) else ""
        self._persist_user(cid, persist_user, request_id)
        refusal = self._image_refusal(body)
        if refusal:
            reply = {"content": refusal, "role": role, "profile": self.profiles.profile}
            self._persist_assistant(cid, reply)
            self._forget_request(str(body.get("request_id") or ""))
            yield {"type": "done", "reply": redact_obj(reply)}
            return
        if self._cancel_pending(request_id):
            self._consume_cancel(request_id)
            yield {"type": "error", "error": "Envoi arrêté.", "code": "annule"}
            return
        action = self.db.add_action(
            "chat",
            "Génération en flux",
            f"rôle {role}",
            "running",
            cid,
        )
        yield {"type": "status", "text": "Connexion au routeur…"}
        collected: list[str] = []
        reply: dict[str, Any] | None = None
        finished = False
        request_id = str(payload.get("request_id") or "")
        payload["_should_stop"] = lambda: bool(request_id and request_id in self._cancelled)
        tracked = self._local_begin()
        try:
            for kind, item in self.router.stream(role, self.profiles.profile, payload):
                if request_id and request_id in self._cancelled:
                    self.db.finish_action(action["id"], "cancelled", "Envoi arrêté.")
                    finished = True
                    yield {"type": "error", "error": "Envoi arrêté.", "code": "annule"}
                    return
                if kind == "status":
                    label = item.get("label") if isinstance(item, dict) else str(item)
                    yield {"type": "status", "text": label}
                elif kind == "delta":
                    collected.append(str(item))
                    yield {"type": "delta", "text": str(item)}
                elif kind == "done":
                    reply = dict(item)
            if reply is None:
                reply = {
                    "content": "".join(collected),
                    "role": role,
                    "profile": self.profiles.profile,
                }
            elif not reply.get("content"):
                reply["content"] = "".join(collected)
            if request_id and request_id in self._cancelled:
                self.db.finish_action(action["id"], "cancelled", "Envoi arrêté.")
                finished = True
                yield {"type": "error", "error": "Envoi arrêté.", "code": "annule"}
                return
            self.db.finish_action(action["id"], "done", str(reply.get("provider") or ""))
            finished = True
            if str(reply.get("content") or ""):
                self._persist_assistant(cid, reply)
            yield {"type": "done", "reply": redact_obj(reply)}
        except AgenticError as exc:
            status = "cancelled" if exc.code == "annule" else "error"
            self.db.finish_action(action["id"], status, exc.message)
            finished = True
            yield {"type": "error", "error": exc.message, "code": exc.code}
        finally:
            if tracked:
                self._local_end()
            if not finished:
                self.db.finish_action(action["id"], "cancelled", "Envoi interrompu.")
            self._forget_request(request_id)
            clear_cancel(request_id)

    def _cancel_pending(self, request_id: str) -> bool:
        if not request_id:
            return False
        from .http_client import stream_cancelled

        return request_id in self._cancelled or stream_cancelled(request_id)

    def _consume_cancel(self, request_id: str) -> None:
        self._forget_request(request_id)
        clear_cancel(request_id)

    def _remember_cancel(self, request_id: str) -> None:
        self._cancelled.add(request_id)
        self._trim_request_ids()

    def _forget_request(self, request_id: str) -> None:
        if not request_id:
            return
        # L'identifiant persisté reste : un même request_id ne doit pas
        # enregistrer le message utilisateur une seconde fois.
        self._cancelled.discard(request_id)
        clear_cancel(request_id)

    def _trim_request_ids(self) -> None:
        for bucket in (self._cancelled, self._persisted_requests):
            if len(bucket) > 256:
                extra = list(bucket)[:-128]
                for item in extra:
                    bucket.discard(item)

    def _secrets(self, method: str, route: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        parts = route.split("/")
        provider = parts[3] if len(parts) > 3 else ""
        action = parts[4] if len(parts) > 4 else ""
        if method == "PUT" and not action:
            key = str(body.get("key") or "")
            self.secrets.set_key(provider, key)
            record_presence(provider)
            arm_presence_baseline()
            unlock_keyring_session(provider)
            spec = self.config["providers"].get(provider) or {}
            base = str(spec.get("base_url") or "")
            if base:
                remembered = remember_binding(provider, base)
            else:
                remembered = remember_official_binding(provider)
            self._key_hosts[provider] = str(remembered.get("host") or _url_host(base))
            payload = {"ok": True, "provider": provider, "present": True}
            notice = str(getattr(self.secrets, "last_notice", "") or "")
            if notice:
                payload["notice"] = notice
            return 200, payload
        if method == "DELETE" and not action:
            deleted = self.secrets.delete_key(provider)
            self._key_hosts.pop(provider, None)
            forget_binding(provider)
            forget_presence(provider)
            arm_presence_baseline()
            return 200, {"ok": True, "provider": provider, "deleted": deleted}
        if method == "GET" and action in {"", "status"}:
            # Le statut ne lit pas le trousseau : l'accueil peut le relire
            # au redémarrage sans créer ni déverrouiller de trousseau.
            payload = {"provider": provider, "present": self._key_present(provider)}
            spec = self.config["providers"].get(provider) or {}
            bound = binding_for(provider, spec, bool(payload.get("present")))
            host = str((bound or {}).get("host") or "")
            payload["key_host"] = host
            payload["key_host_known"] = bool(host)
            if bound:
                payload["key_port"] = int(bound.get("port") or 0)
                payload["key_scheme"] = str(bound.get("scheme") or "")
            return 200, {"ok": True, **payload}
        if method == "POST" and action == "recover":
            # Clic explicite seulement. La valeur de la clé n'est pas lue.
            present = bool(self.secrets.probe_presence(provider))
            record_presence(provider, present)
            arm_presence_baseline()
            unlock_keyring_session(provider)
            payload = {"ok": True, "provider": provider, "present": present}
            notice = str(getattr(self.secrets, "last_notice", "") or "")
            if notice:
                payload["notice"] = notice
            return 200, payload
        if method == "POST" and action == "verify":
            present = self.secrets.has_key(provider)
            if not present:
                raise AgenticError(
                    f"Aucune clé API n'est enregistrée pour le fournisseur {provider}.",
                    code="cle_absente",
                    status=404,
                )
            return 200, {"ok": True, "provider": provider, "present": True, "verified": True}
        if method == "POST" and action == "probe":
            return 200, self.probe_provider(provider, str(body.get("key") or ""))
        raise AgenticError("Route inconnue.", code="route", status=404)

    def _work_loop(self) -> None:
        while not self._worker_stop.is_set():
            with self._lock:
                task = self.db.next_queued()
            if task is None:
                self._worker_stop.wait(0.05)
                continue
            try:
                payload = task["payload"]
                if task["kind"] != "chat":
                    raise AgenticError(
                        f"Type de tâche non pris en charge : {task['kind']}.",
                        code="tache",
                    )
                result = self._chat(payload)
                self.db.finish_task(task["id"], result, None)
            except AgenticError as exc:
                self.db.finish_task(task["id"], None, exc.message)
            except Exception:
                self.db.finish_task(task["id"], None, "Erreur interne pendant la tâche.")


class Handler(BaseHTTPRequestHandler):
    server: "DaemonServer"

    def log_message(self, fmt: str, *args: object) -> None:
        message = redact_text(fmt % args)
        sys.stderr.write(f"agenticd: {message}\n")

    def _read_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > 8_000_000:
            raise AgenticError("Corps de requête trop grand.", code="requete", status=413)
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise AgenticError("JSON illisible.", code="requete") from exc
        if not isinstance(data, dict):
            raise AgenticError("Le corps JSON doit être un objet.", code="requete")
        return data

    def _authorized(self) -> bool:
        if getattr(self.server, "unix", False):
            uid = peer_uid(self.connection)
            return uid is None or uid == os.getuid()
        if self.path.split("?", 1)[0].rstrip("/") == "/health":
            return True
        header = self.headers.get("Authorization") or ""
        expected = f"Bearer {self.server.app.token}"
        return header == expected

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        blob = json.dumps(redact_obj(payload), ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(blob)))
        self.end_headers()
        self.wfile.write(blob)

    def _send_sse(self, events, request_id: str = "") -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        stop = threading.Event()

        def watch_client() -> None:
            sock = self.connection
            while not stop.wait(0.15):
                if request_id and request_id in self.server.app._cancelled:
                    cancel_stream(request_id)
                    continue
                try:
                    ready, _, _ = select.select([sock], [], [], 0)
                except (OSError, ValueError):
                    ready = [sock]
                if not ready:
                    continue
                try:
                    peek = sock.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT)
                except BlockingIOError:
                    continue
                except OSError:
                    peek = b""
                if peek == b"":
                    if request_id:
                        self.server.app._remember_cancel(request_id)
                        cancel_stream(request_id)
                    return

        watcher = None
        if request_id:
            watcher = threading.Thread(target=watch_client, name="agenticd-sse-watch", daemon=True)
            watcher.start()
        try:
            for event in events:
                blob = json.dumps(redact_obj(event), ensure_ascii=False)
                self.wfile.write(f"data: {blob}\n\n".encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            if request_id:
                self.server.app._remember_cancel(request_id)
                cancel_stream(request_id)
        finally:
            stop.set()
            close = getattr(events, "close", None)
            if callable(close):
                close()

    def _handle(self) -> None:
        try:
            if not self._authorized():
                self._send(401, {"ok": False, "error": "Jeton loopback manquant ou invalide.", "code": "auth"})
                return
            body = self._read_body() if self.command in {"POST", "PUT"} else {}
            route = self.path.split("?", 1)[0].rstrip("/") or "/"
            if self.command == "POST" and route == "/v1/chat" and body.get("stream"):
                self._send_sse(self.server.app.stream_chat(body), str(body.get("request_id") or ""))
                return
            status, payload = self.server.app.handle(self.command, self.path, body)
            self._send(status, payload)
        except AgenticError as exc:
            self._send(exc.status, {"ok": False, "error": exc.message, "code": exc.code})

    def do_GET(self) -> None:  # noqa: N802
        self._handle()

    def do_POST(self) -> None:  # noqa: N802
        self._handle()

    def do_PUT(self) -> None:  # noqa: N802
        self._handle()

    def do_DELETE(self) -> None:  # noqa: N802
        self._handle()


class UnixHTTPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    address_family = socket.AF_UNIX
    daemon_threads = True
    allow_reuse_address = True
    unix = True

    def __init__(self, path: str, app: App) -> None:
        self.app = app
        self.unix_path = path
        if os.path.exists(path):
            os.unlink(path)
        super().__init__(path, Handler)
        os.chmod(path, 0o600)

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        self.server_name = "localhost"
        self.server_port = 0

    def get_request(self):
        request, client_address = super().get_request()
        sys.stderr.write(f"agenticd: connexion unix acceptée {self.unix_path}\n")
        return request, client_address

    def server_close(self) -> None:
        super().server_close()
        try:
            os.unlink(self.unix_path)
        except FileNotFoundError:
            pass


class LoopbackHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    unix = False
    allow_reuse_address = False

    def __init__(self, host: str, port: int, app: App) -> None:
        if host != "127.0.0.1":
            raise AgenticError("L'écoute loopback n'admet que 127.0.0.1.", code="config")
        self.app = app
        super().__init__((host, port), Handler)


def bind_loopback(host: str, port: int, app: App) -> LoopbackHTTPServer:
    """Écoute 127.0.0.1. Si le port demandé est pris, en choisit un libre.

    Deux sessions simultanées ne peuvent pas partager 8090. Chaque daemon
    publie son port dans `$XDG_RUNTIME_DIR/agenticd.port`, lisible seulement
    par le même utilisateur.
    """
    try:
        return LoopbackHTTPServer(host, port, app)
    except OSError:
        return LoopbackHTTPServer(host, 0, app)


def write_port(port: int) -> Path:
    path = port_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{int(port)}\n", encoding="utf-8")
    path.chmod(0o600)
    return path


class DaemonServer:
    unix = False
    app: App


def serve(config_path: Path | None = None) -> None:
    import signal

    app = App(config=load_config(config_path) if config_path else None)
    stop = threading.Event()

    def _emergency(_signum: int, _frame: object) -> None:
        app.computer.stop("Signal d'arrêt d'urgence")

    def _terminate(_signum: int, _frame: object) -> None:
        stop.set()

    signal.signal(signal.SIGUSR1, _emergency)
    signal.signal(signal.SIGTERM, _terminate)
    signal.signal(signal.SIGINT, _terminate)
    sock = socket_path()
    sock.parent.mkdir(parents=True, exist_ok=True)
    # Le socket doit exister avant le profil : sinon un client se rabattait
    # sur le port loopback et livrait le jeton au premier écouteur.
    unix = UnixHTTPServer(str(sock), app)
    thread_unix = threading.Thread(target=unix.serve_forever, name="agenticd-unix", daemon=True)
    thread_unix.start()
    loop = None
    try:
        app.apply_startup_profile()
        app.start_worker()
        host = str(app.config["daemon"]["loopback_host"])
        port = int(app.config["daemon"]["loopback_port"])
        if os.environ.get("AGENTICD_LOOPBACK", "0") != "0":
            app.token = ensure_token(token_path(), rotate=True)
            loop = bind_loopback(host, port, app)
            write_port(loop.server_address[1])
            threading.Thread(target=loop.serve_forever, name="agenticd-loop", daemon=True).start()
        stop.wait()
    except KeyboardInterrupt:
        pass
    finally:
        app.stop_worker()
        app.computer.stop("Arrêt du daemon")
        unix.shutdown()
        unix.server_close()
        if loop is not None:
            loop.shutdown()
            loop.server_close()
        try:
            port_path().unlink()
        except FileNotFoundError:
            pass
        app.db.close()
