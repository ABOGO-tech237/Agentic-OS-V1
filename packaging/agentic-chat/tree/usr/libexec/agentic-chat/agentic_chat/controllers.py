# Contrôleurs testables, sans GTK. GNU GPL v3.
"""Conversations, envoi, réglages et validations."""

from __future__ import annotations

import threading
from typing import Any, Protocol

from .attachments import load_attachment
from .errors import ChatError
from .markdown import split_blocks

PROFILES = ("api", "local", "hybrid")
PROFILE_LABELS = {
    "api": "API (sans modèle local en mémoire)",
    "local": "Local (hors-ligne)",
    "hybrid": "Hybride",
}
ROLES = ("chat", "vision", "office", "code")
ROLE_LABELS = {
    "chat": "Discussion",
    "vision": "Vision",
    "office": "Bureautique",
    "code": "Code",
}
AUTONOMY_LEVELS = ("observation", "assiste", "autonome_borne")
AUTONOMY_LABELS = {
    "observation": "Observation (lecture seule)",
    "assiste": "Assisté (validation des actions sensibles)",
    "autonome_borne": "Autonome borné",
}


class DaemonAPI(Protocol):
    def list_conversations(self, query: str = "") -> list[dict[str, Any]]: ...
    def create_conversation(self, title: str = "Conversation") -> dict[str, Any]: ...
    def get_conversation(self, cid: str) -> dict[str, Any]: ...
    def rename_conversation(self, cid: str, title: str) -> dict[str, Any]: ...
    def delete_conversation(self, cid: str) -> None: ...
    def stream_chat(self, body: dict[str, Any]): ...
    def request(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]: ...
    def get_profile(self) -> dict[str, Any]: ...
    def set_profile(self, profile: str) -> dict[str, Any]: ...
    def catalog(self) -> dict[str, Any]: ...
    def set_role(self, role: str, provider: str, model: str) -> dict[str, Any]: ...
    def secret_status(self, provider: str) -> dict[str, Any]: ...
    def secret_set(self, provider: str, key: str) -> dict[str, Any]: ...
    def secret_delete(self, provider: str) -> dict[str, Any]: ...
    def secret_verify(self, provider: str) -> dict[str, Any]: ...
    def list_actions(self, conversation_id: str | None = None) -> list[dict[str, Any]]: ...
    def list_approvals(self, status: str | None = "pending") -> list[dict[str, Any]]: ...
    def decide_approval(self, pid: str, decision: str) -> dict[str, Any]: ...
    def health(self) -> dict[str, Any]: ...
    def computer_status(self) -> dict[str, Any]: ...
    def computer_start(
        self,
        prompt: str,
        conversation_id: str | None = None,
        autonomy: str = "assiste",
        target: str = "screen",
    ) -> dict[str, Any]: ...
    def computer_stop(self, reason: str = "Arrêt demandé") -> dict[str, Any]: ...
    def computer_autonomy(self, level: str) -> dict[str, Any]: ...


class ConversationController:
    def __init__(self, client: DaemonAPI) -> None:
        self.client = client
        self.query = ""
        self.current_id: str | None = None
        self.conversations: list[dict[str, Any]] = []
        self.messages: list[dict[str, Any]] = []
        self.attachments: list[dict[str, Any]] = []
        self.draft = ""
        self.streaming = False
        self.cancelled = False
        self.send_token = 0
        self._pending_request_id = ""
        self._pending_prompt = ""
        self.error = ""
        self.actions: list[dict[str, Any]] = []
        self.approvals: list[dict[str, Any]] = []
        self.autonomy = "assiste"
        self.computer: dict[str, Any] = {"running": False, "indicator": False}

    def refresh(self) -> list[dict[str, Any]]:
        self.conversations = self.client.list_conversations(self.query)
        return self.conversations

    def search(self, query: str) -> list[dict[str, Any]]:
        self.query = query
        return self.refresh()

    def create(self, title: str = "Nouvelle conversation") -> dict[str, Any]:
        conv = self.client.create_conversation(title)
        self.current_id = str(conv["id"])
        # Ne pas vider l'affichage ici : le premier message reste visible
        # jusqu'à la réponse, via le marqueur pending côté fenêtre.
        self.messages = list(conv.get("messages") or [])
        self.refresh()
        return conv

    def open(self, cid: str) -> dict[str, Any]:
        conv = self.client.get_conversation(cid)
        self.current_id = cid
        self.messages = list(conv.get("messages") or [])
        self.refresh_journal()
        return conv

    def rename(self, cid: str, title: str) -> dict[str, Any]:
        conv = self.client.rename_conversation(cid, title)
        if self.current_id == cid:
            self.open(cid)
        else:
            self.refresh()
        return conv

    def delete(self, cid: str) -> None:
        self.client.delete_conversation(cid)
        if self.current_id == cid:
            self.current_id = None
            self.messages = []
        self.refresh()

    def attach_path(self, path) -> dict[str, Any]:
        item = load_attachment(path)
        self.attachments.append(item)
        return item

    def clear_attachments(self) -> None:
        self.attachments = []

    def refresh_journal(self) -> None:
        if not self.current_id:
            self.actions = []
            self.approvals = self.client.list_approvals("pending")
            return
        self.actions = self.client.list_actions(self.current_id)
        self.approvals = [
            item
            for item in self.client.list_approvals("pending")
            if not item.get("conversation_id") or item.get("conversation_id") == self.current_id
        ]

    def decide(self, pid: str, allow: bool) -> dict[str, Any]:
        decided = self.client.decide_approval(pid, "allow" if allow else "deny")
        self.refresh_journal()
        return decided

    def refresh_computer(self) -> dict[str, Any]:
        try:
            self.computer = self.client.computer_status()
        except ChatError:
            self.computer = {"running": False, "indicator": False}
        return self.computer

    def set_autonomy(self, level: str) -> dict[str, Any]:
        if level not in AUTONOMY_LEVELS:
            raise ChatError(
                "Niveau d’autonomie inconnu. Choisissez observation, assiste ou autonome_borne.",
                code="autonomie",
            )
        data = self.client.computer_autonomy(level)
        self.autonomy = str(data.get("autonomy") or level)
        return data

    def start_computer(self, prompt: str, target: str = "screen") -> dict[str, Any]:
        text = (prompt or "").strip()
        if not text:
            raise ChatError("Décrivez la tâche à accomplir sur l’écran.", code="requete")
        if not self.current_id:
            self.create(text[:48] or "Computer Use")
        data = self.client.computer_start(text, self.current_id, self.autonomy, target)
        self.refresh_journal()
        self.refresh_computer()
        return data

    def stop_computer(self, reason: str = "Arrêt demandé depuis le chat") -> dict[str, Any]:
        data = self.client.computer_stop(reason)
        self.refresh_journal()
        self.refresh_computer()
        return data

    def cancel_send(self) -> None:
        self.cancelled = True
        self._pending_request_id = ""
        self._pending_prompt = ""
        cancel = getattr(self.client, "cancel_stream", None)
        if callable(cancel):
            cancel()
        request_id = getattr(self, "_request_id", "")
        cancel_chat = getattr(self.client, "cancel_chat", None)
        if request_id and callable(cancel_chat):
            def notify() -> None:
                try:
                    cancel_chat(request_id)
                except ChatError:
                    pass

            threading.Thread(target=notify, name="agentic-chat-cancel", daemon=True).start()

    def send(
        self,
        text: str,
        role: str = "chat",
        allow_external_fallback: bool = False,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        prompt = (text or "").strip()
        target = conversation_id or self.current_id
        foreign = bool(conversation_id) and conversation_id != self.current_id
        if not prompt and (foreign or not self.attachments):
            raise ChatError("Écrivez un message ou joignez un fichier.", code="requete")
        if self.streaming:
            raise ChatError("Un envoi est déjà en cours.", code="occupe")
        self.cancelled = False
        self.send_token += 1
        token = self.send_token
        if not target:
            title = prompt[:48] or "Nouvelle conversation"
            self.create(title)
            target = self.current_id
            if self.cancelled or token != self.send_token:
                raise ChatError("Envoi arrêté.", code="annule")
        self.streaming = True
        reset = getattr(self.client, "reset_cancel", None)
        if callable(reset):
            reset()
        self.error = ""
        # L'affichage temporaire reste hors de cette liste : l'historique
        # envoyé ne reprend que les messages déjà enregistrés.
        source = self.messages
        if foreign and target:
            source = list(self.client.get_conversation(target).get("messages") or [])
        history = [
            {"role": str(item.get("role") or "user"), "content": item.get("content") or ""}
            for item in source
            if str(item.get("role") or "") in {"user", "assistant", "system"}
            and not item.get("pending")
        ]
        history.append({"role": "user", "content": prompt})
        if (
            self._pending_request_id
            and self._pending_prompt == prompt
            and getattr(self, "_pending_conversation", None) == target
        ):
            request_id = self._pending_request_id
        else:
            request_id = f"chat-{token}-{id(self)}"
        self._pending_request_id = request_id
        self._pending_prompt = prompt
        self._pending_conversation = target
        self._request_id = request_id
        attachments = []
        if not foreign:
            attachments = [
                {k: v for k, v in item.items() if k != "kind"} for item in self.attachments
            ]
        body: dict[str, Any] = {
            "role": role,
            "prompt": prompt,
            "conversation_id": target,
            "messages": history,
            "request_id": request_id,
            "allow_external_fallback": bool(allow_external_fallback),
            "attachments": attachments,
        }
        collected: list[str] = []
        reply: dict[str, Any] = {}
        try:
            streamed = False
            finished = False
            try:
                for event in self.client.stream_chat(body):
                    if self.cancelled or token != self.send_token:
                        raise ChatError("Envoi arrêté.", code="annule")
                    streamed = True
                    kind = event.get("type")
                    if kind == "delta":
                        collected.append(str(event.get("text") or ""))
                    elif kind == "done":
                        reply = dict(event.get("reply") or {})
                        finished = True
                    elif kind == "error":
                        raise ChatError(
                            str(event.get("error") or "Erreur pendant la génération."),
                            code=str(event.get("code") or "routage"),
                        )
            except ChatError:
                raise
            except Exception:
                if self.cancelled or token != self.send_token:
                    raise ChatError("Envoi arrêté.", code="annule")
                streamed = False
                finished = False
            if self.cancelled or token != self.send_token:
                raise ChatError("Envoi arrêté.", code="annule")
            if not streamed:
                if self.cancelled or token != self.send_token:
                    raise ChatError("Envoi arrêté.", code="annule")
                timeout = float(getattr(self.client, "chat_timeout", 360.0))
                data = self.client.request("POST", "/v1/chat", body, timeout=timeout)
                if self.cancelled or token != self.send_token:
                    raise ChatError("Envoi arrêté.", code="annule")
                reply = dict(data.get("reply") or {})
                collected = [str(reply.get("content") or "")]
                finished = True
            if not finished:
                raise ChatError(
                    "L’envoi s’est interrompu avant la réponse. Réessayez.",
                    code="reponse",
                )
            content = str(reply.get("content") or "".join(collected))
            reply["content"] = content
            reply["blocks"] = split_blocks(content)
            if not foreign:
                self.clear_attachments()
            self._pending_request_id = ""
            self._pending_prompt = ""
            if self.current_id:
                self.open(self.current_id)
            return reply
        except ChatError as exc:
            self.error = exc.message
            raise
        finally:
            if token == self.send_token:
                self.streaming = False


class SettingsController:
    def __init__(self, client: DaemonAPI) -> None:
        self.client = client
        self.profile = "local"
        self.catalog: dict[str, Any] = {}
        self.error = ""

    def refresh(self) -> dict[str, Any]:
        info = self.client.get_profile()
        self.profile = str(info.get("profile") or "local")
        self.catalog = self.client.catalog()
        return self.catalog

    def set_profile(self, profile: str) -> dict[str, Any]:
        if profile not in PROFILES:
            raise ChatError(
                "Profil inconnu. Choisissez api, local ou hybrid.",
                code="profil",
            )
        data = self.client.set_profile(profile)
        self.profile = str(data.get("profile") or profile)
        self.catalog = self.client.catalog()
        return data

    def set_provider(
        self, provider: str, base_url: str, confirm_host_change: bool = False
    ) -> dict[str, Any]:
        setter = getattr(self.client, "set_provider", None)
        if not callable(setter):
            raise ChatError("Le réglage du fournisseur est indisponible.", code="config")
        self.catalog = setter(provider, base_url=base_url, confirm_host_change=confirm_host_change)
        return self.catalog

    def set_role(self, role: str, provider: str, model: str) -> dict[str, Any]:
        if role not in ROLES:
            raise ChatError("Rôle inconnu.", code="role")
        self.catalog = self.client.set_role(role, provider, model)
        return self.catalog

    def secret_present(self, provider: str) -> bool:
        info = self.client.secret_status(provider)
        return bool(info.get("present"))

    def recover_secret(self, provider: str) -> dict[str, Any]:
        recover = getattr(self.client, "secret_recover", None)
        if not callable(recover):
            raise ChatError("La recherche de clé est indisponible.", code="coffre")
        result = recover(provider)
        if "key" in result:
            raise ChatError("Le coffre-fort a renvoyé une donnée sensible.", code="coffre")
        return result

    def save_secret(self, provider: str, key: str) -> dict[str, Any]:
        if not key or not key.strip():
            raise ChatError("La clé API est vide.", code="cle")
        result = self.client.secret_set(provider, key.strip())
        if "key" in result or key.strip() in str(result):
            raise ChatError("Le coffre-fort a renvoyé une donnée sensible.", code="coffre")
        return result

    def delete_secret(self, provider: str) -> dict[str, Any]:
        return self.client.secret_delete(provider)

    def test_secret(self, provider: str) -> dict[str, Any]:
        result = self.client.secret_verify(provider)
        dumped = str(result)
        if "key" in result:
            raise ChatError("Le test a renvoyé une donnée sensible.", code="coffre")
        _ = dumped
        return result
