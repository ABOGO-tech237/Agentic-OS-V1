# Adaptateurs protocolaires. GNU GPL v3.
"""chat_completions, anthropic_messages, responses, local_llama."""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .errors import AgenticError, missing_key_error
from .http_client import request_json, request_sse, stream_cancelled
from .key_bindings import verify_key_binding
from .secrets import SecretStore


def _content_ok(content: Any) -> bool:
    if isinstance(content, str):
        return True
    if not isinstance(content, list) or not content:
        return False
    for part in content:
        if not isinstance(part, dict):
            return False
        kind = str(part.get("type") or "")
        if kind == "text" and isinstance(part.get("text"), str):
            continue
        if kind == "image_url" and isinstance(part.get("image_url"), dict):
            continue
        return False
    return True


def content_as_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
            elif isinstance(item, dict) and item.get("type") == "image_url":
                parts.append("[image jointe]")
        return "\n".join(part for part in parts if part)
    return str(content or "")


def _messages(payload: dict[str, Any]) -> list[dict[str, Any]]:
    messages = payload.get("messages")
    if not isinstance(messages, list) or not messages:
        raise AgenticError("La liste des messages est vide.", code="requete")
    cleaned = []
    for item in messages:
        if not isinstance(item, dict):
            raise AgenticError("Message mal formé.", code="requete")
        role = str(item.get("role") or "")
        content = item.get("content")
        if role not in {"system", "user", "assistant"} or not _content_ok(content):
            raise AgenticError("Message mal formé.", code="requete")
        cleaned.append({"role": role, "content": content})
    return cleaned


def _join_url(base: str, suffix: str) -> str:
    return base.rstrip("/") + suffix


class Adapter:
    name = "base"

    def complete(
        self,
        provider: str,
        spec: dict[str, Any],
        payload: dict[str, Any],
        store: SecretStore,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def stream(
        self,
        provider: str,
        spec: dict[str, Any],
        payload: dict[str, Any],
        store: SecretStore,
    ) -> Iterator[str]:
        result = self.complete(provider, spec, payload, store)
        text = str(result.get("content") or "")
        if text:
            yield text


def _auth_optional(spec: dict[str, Any]) -> bool:
    return str(spec.get("auth") or "required") == "optional"


def _api_key(provider: str, spec: dict[str, Any], store: SecretStore) -> str | None:
    key = store.get_key(provider)
    if key:
        verify_key_binding(provider, spec, store)
        return key
    if _auth_optional(spec):
        return None
    raise missing_key_error(provider)


class ChatCompletionsAdapter(Adapter):
    name = "chat_completions"

    def complete(self, provider, spec, payload, store):
        key = _api_key(provider, spec, store)
        headers: dict[str, str] = {}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        body = {
            "model": payload.get("model") or spec.get("model"),
            "messages": _messages(payload),
            "temperature": payload.get("temperature", 0.2),
        }
        if payload.get("max_tokens"):
            body["max_tokens"] = int(payload["max_tokens"])
        data = request_json(
            provider,
            "POST",
            _join_url(str(spec["base_url"]), "/chat/completions"),
            headers,
            body,
        )
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AgenticError(
                f"Réponse chat_completions incomplète pour {provider}.",
                code="reponse",
                status=502,
            ) from exc
        return {
            "provider": provider,
            "adapter": self.name,
            "model": data.get("model") or body["model"],
            "content": content,
            "raw_id": data.get("id"),
        }

    def stream(self, provider, spec, payload, store):
        key = _api_key(provider, spec, store)
        headers: dict[str, str] = {}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        body = {
            "model": payload.get("model") or spec.get("model"),
            "messages": _messages(payload),
            "temperature": payload.get("temperature", 0.2),
            "stream": True,
        }
        if payload.get("max_tokens"):
            body["max_tokens"] = int(payload["max_tokens"])
        yielded = False
        for raw in request_sse(
            provider,
            _join_url(str(spec["base_url"]), "/chat/completions"),
            headers,
            body,
            request_id=str(payload.get("request_id") or ""),
            should_stop=payload.get("_should_stop"),
        ):
            try:
                data = json.loads(raw)
                delta = data["choices"][0].get("delta") or {}
                piece = delta.get("content") or ""
            except (json.JSONDecodeError, KeyError, IndexError, TypeError):
                continue
            if piece:
                yielded = True
                yield str(piece)
        should_stop = payload.get("_should_stop")
        request_id = str(payload.get("request_id") or "")
        cancelled = stream_cancelled(request_id) or (callable(should_stop) and should_stop())
        if cancelled:
            raise AgenticError("Envoi arrêté.", code="annule")
        if not yielded:
            result = self.complete(provider, spec, payload, store)
            text = str(result.get("content") or "")
            if text:
                yield text


class AnthropicMessagesAdapter(Adapter):
    name = "anthropic_messages"

    def complete(self, provider, spec, payload, store):
        key = _api_key(provider, spec, store)
        messages = _messages(payload)
        system = None
        converted = []
        for item in messages:
            text = content_as_text(item["content"])
            if item["role"] == "system":
                system = text if system is None else system + "\n" + text
            else:
                converted.append({"role": item["role"], "content": text})
        body: dict[str, Any] = {
            "model": payload.get("model") or spec.get("model"),
            "max_tokens": int(payload.get("max_tokens") or 1024),
            "messages": converted,
        }
        if system:
            body["system"] = system
        headers = {
            "x-api-key": key or "",
            "anthropic-version": "2023-06-01",
        }
        data = request_json(
            provider,
            "POST",
            _join_url(str(spec["base_url"]), "/v1/messages"),
            headers,
            body,
        )
        try:
            blocks = data["content"]
            content = "".join(
                block.get("text", "") for block in blocks if isinstance(block, dict)
            )
        except (KeyError, TypeError) as exc:
            raise AgenticError(
                f"Réponse Anthropic incomplète pour {provider}.",
                code="reponse",
                status=502,
            ) from exc
        return {
            "provider": provider,
            "adapter": self.name,
            "model": data.get("model") or body["model"],
            "content": content,
            "raw_id": data.get("id"),
        }


class ResponsesAdapter(Adapter):
    name = "responses"

    def complete(self, provider, spec, payload, store):
        key = _api_key(provider, spec, store)
        headers: dict[str, str] = {}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        messages = [
            {"role": item["role"], "content": content_as_text(item["content"])}
            for item in _messages(payload)
        ]
        body = {
            "model": payload.get("model") or spec.get("model"),
            "input": messages,
        }
        data = request_json(
            provider,
            "POST",
            _join_url(str(spec["base_url"]), "/responses"),
            headers,
            body,
        )
        content = data.get("output_text")
        if not content:
            try:
                parts = []
                for item in data.get("output") or []:
                    for block in item.get("content") or []:
                        if isinstance(block, dict) and block.get("text"):
                            parts.append(str(block["text"]))
                content = "".join(parts)
            except (AttributeError, TypeError) as exc:
                raise AgenticError(
                    f"Réponse Responses incomplète pour {provider}.",
                    code="reponse",
                    status=502,
                ) from exc
        if not content:
            raise AgenticError(
                f"Réponse Responses vide pour {provider}.",
                code="reponse",
                status=502,
            )
        return {
            "provider": provider,
            "adapter": self.name,
            "model": data.get("model") or body["model"],
            "content": content,
            "raw_id": data.get("id"),
        }


def local_key_path() -> Path:
    env = os.environ.get("EMPEROR_IA_KEY_FILE")
    if env:
        return Path(env)
    return Path.home() / ".local/share/emperor-ia/api-key"


def apparmor_confinement_ready() -> bool:
    state = os.environ.get("AGENTIC_APPARMOR_STATE") or "/run/emperor-ia/apparmor.state"
    check = os.environ.get("AGENTIC_APPARMOR_CHECK") or "/usr/libexec/emperor-ia/check-apparmor-state"
    if not Path(check).is_file():
        return False
    try:
        done = subprocess.run(
            [check, state],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def local_server_started(base_url: str) -> bool | None:
    """Vrai si /health répond. None si la sonde échoue ou dépasse le délai.

    Un refus de connexion reste un arrêt. Un délai ou une erreur réseau
    ne prouve pas que le modèle est absent.
    """
    import urllib.error
    import urllib.request
    from urllib.parse import urlparse

    parsed = urlparse(base_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 8088
    url = f"http://{host}:{port}/health"
    try:
        with urllib.request.urlopen(url, timeout=1.5) as response:
            return int(getattr(response, "status", 200) or 200) < 500
    except urllib.error.HTTPError:
        return True
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        if isinstance(reason, ConnectionRefusedError):
            return False
        return None
    except (TimeoutError, OSError):
        return None


_METRICS_LOCK = threading.Lock()
_METRICS_INFLIGHT = False
_METRICS_RESULT: bool | None = None
_METRICS_DONE = False
_METRICS_KNOWN = False
_METRICS_AT = 0.0
# Génération de la dernière transition de requête locale, et génération
# au départ de la sonde qui a produit le résultat en cache.
_METRICS_GEN = 0
_METRICS_PROBE_GEN = 0
# Le Chat relit toutes les 2 s. Le cache reste valable plus longtemps.
_METRICS_TTL = 6.0


def note_local_slot_change() -> None:
    """Une requête locale commence ou se termine : un libre antérieur ne vaut plus."""
    global _METRICS_GEN, _METRICS_KNOWN, _METRICS_RESULT
    with _METRICS_LOCK:
        _METRICS_GEN += 1
        if _METRICS_RESULT is False:
            _METRICS_KNOWN = False
            _METRICS_RESULT = None


def local_slot_busy(base_url: str = "http://127.0.0.1:8088/v1") -> bool | None:
    """Vrai si une requête est encore traitée. None si l'état est inconnu.

    /slots reste désactivé (--no-slots) : il exposerait le contenu des prompts.
    b8681 publie llamacpp:requests_processing et llamacpp:requests_deferred
    sur /metrics, seulement avec --metrics et la clé API. 401, 501 ou une
    réponse inattendue ne veulent pas dire que le slot est libre.
    """
    import urllib.error
    import urllib.request
    from urllib.parse import urlparse

    parsed = urlparse(base_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 8088
    url = f"http://{host}:{port}/metrics"
    headers = {}
    keyfile = local_key_path()
    try:
        key = keyfile.read_text(encoding="utf-8").strip()
    except OSError:
        key = ""
    if not key:
        return None
    headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(url, headers=headers)
    global _METRICS_INFLIGHT, _METRICS_RESULT, _METRICS_DONE, _METRICS_KNOWN, _METRICS_AT
    global _METRICS_PROBE_GEN
    with _METRICS_LOCK:
        fresh_free = _METRICS_KNOWN and _METRICS_RESULT is False and _METRICS_PROBE_GEN == _METRICS_GEN
        if _METRICS_INFLIGHT:
            # Une sonde est déjà en cours. On ne la relance pas et on ne l'annule pas.
            # Un libre n'est servi que s'il vient d'une sonde de la génération courante.
            if _METRICS_RESULT is False and not fresh_free:
                return None
            return _METRICS_RESULT if _METRICS_KNOWN else None
        if _METRICS_KNOWN and (time.monotonic() - _METRICS_AT) < _METRICS_TTL:
            if _METRICS_RESULT is False and not fresh_free:
                return None
            return _METRICS_RESULT
        _METRICS_INFLIGHT = True
        _METRICS_DONE = False
        probe_gen = _METRICS_GEN
        known = None if _METRICS_RESULT is False and not fresh_free else (
            _METRICS_RESULT if _METRICS_KNOWN else None
        )

    def probe() -> None:
        global _METRICS_INFLIGHT, _METRICS_RESULT, _METRICS_DONE, _METRICS_KNOWN, _METRICS_AT
        global _METRICS_PROBE_GEN
        parsed_busy: bool | None = None
        try:
            # /metrics attend la fin de l'ubatch. Le délai est long pour ne pas
            # annuler la tâche METRICS de llama-server.
            with urllib.request.urlopen(request, timeout=90.0) as response:
                raw = response.read().decode("utf-8", errors="replace")
            parsed_busy = _parse_metrics(raw)
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError):
            parsed_busy = None
        with _METRICS_LOCK:
            _METRICS_INFLIGHT = False
            _METRICS_DONE = True
            _METRICS_AT = time.monotonic()
            # Une sonde partie avant la fin de la dernière requête ne certifie pas un libre.
            if parsed_busy is False and probe_gen != _METRICS_GEN:
                _METRICS_RESULT = None
                _METRICS_KNOWN = False
                return
            _METRICS_RESULT = parsed_busy
            _METRICS_KNOWN = True
            _METRICS_PROBE_GEN = probe_gen

    threading.Thread(target=probe, name="agenticd-metrics", daemon=True).start()
    return known


def _parse_metrics(raw: str) -> bool | None:
    processing = None
    deferred = None
    for line in raw.splitlines():
        if line.startswith("#") or not line.strip():
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        name = parts[0]
        try:
            value = float(parts[1])
        except ValueError:
            return None
        if name == "llamacpp:requests_processing":
            processing = value
        elif name == "llamacpp:requests_deferred":
            deferred = value
    if processing is None or deferred is None:
        return None
    return processing > 0 or deferred > 0


def require_local_server(base_url: str) -> None:
    if not apparmor_confinement_ready():
        raise AgenticError(
            "Confinement AppArmor indisponible : le modèle local ne peut pas démarrer.",
            code="local",
            status=503,
        )
    if local_server_started(base_url) is not True:
        raise AgenticError(
            "Le modèle local n'est pas démarré.",
            code="local",
            status=503,
        )


class LocalLlamaAdapter(Adapter):
    name = "local_llama"

    def complete(self, provider, spec, payload, store):
        require_local_server(str(spec.get("base_url") or "http://127.0.0.1:8088/v1"))
        keyfile = local_key_path()
        if not keyfile.is_file():
            raise AgenticError(
                "La clé locale emperor-ia est absente. Lancez emperor-ia setup.",
                code="local",
                status=503,
            )
        key = keyfile.read_text(encoding="utf-8").strip()
        headers = {"Authorization": f"Bearer {key}"}
        messages = [
            {"role": item["role"], "content": content_as_text(item["content"])}
            for item in _messages(payload)
        ]
        body = {
            "model": payload.get("model") or spec.get("model") or "emperor-ia",
            "messages": messages,
            "temperature": payload.get("temperature", 0.2),
        }
        if payload.get("max_tokens"):
            body["max_tokens"] = int(payload["max_tokens"])
        data = request_json(
            provider,
            "POST",
            _join_url(str(spec["base_url"]), "/chat/completions"),
            headers,
            body,
            timeout=300.0,
        )
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AgenticError(
                "Réponse du modèle local incomplète.",
                code="reponse",
                status=502,
            ) from exc
        return {
            "provider": provider,
            "adapter": self.name,
            "model": data.get("model") or body["model"],
            "content": content,
            "raw_id": data.get("id"),
        }

    def stream(self, provider, spec, payload, store):
        require_local_server(str(spec.get("base_url") or "http://127.0.0.1:8088/v1"))
        keyfile = local_key_path()
        if not keyfile.is_file():
            raise AgenticError(
                "La clé locale emperor-ia est absente. Lancez emperor-ia setup.",
                code="local",
                status=503,
            )
        key = keyfile.read_text(encoding="utf-8").strip()
        headers = {"Authorization": f"Bearer {key}"}
        messages = [
            {"role": item["role"], "content": content_as_text(item["content"])}
            for item in _messages(payload)
        ]
        body = {
            "model": payload.get("model") or spec.get("model") or "emperor-ia",
            "messages": messages,
            "temperature": payload.get("temperature", 0.2),
            "stream": True,
        }
        if payload.get("max_tokens"):
            body["max_tokens"] = int(payload["max_tokens"])
        yielded = False
        for raw in request_sse(
            provider,
            _join_url(str(spec["base_url"]), "/chat/completions"),
            headers,
            body,
            timeout=300.0,
            request_id=str(payload.get("request_id") or ""),
            should_stop=payload.get("_should_stop"),
        ):
            try:
                data = json.loads(raw)
                delta = data["choices"][0].get("delta") or {}
                piece = delta.get("content") or ""
            except (json.JSONDecodeError, KeyError, IndexError, TypeError):
                continue
            if piece:
                yielded = True
                yield str(piece)
        should_stop = payload.get("_should_stop")
        request_id = str(payload.get("request_id") or "")
        cancelled = stream_cancelled(request_id) or (callable(should_stop) and should_stop())
        if cancelled:
            raise AgenticError("Envoi arrêté.", code="annule")
        if not yielded:
            result = self.complete(provider, spec, payload, store)
            text = str(result.get("content") or "")
            if text:
                yield text


ADAPTERS: dict[str, Adapter] = {
    "chat_completions": ChatCompletionsAdapter(),
    "anthropic_messages": AnthropicMessagesAdapter(),
    "responses": ResponsesAdapter(),
    "local_llama": LocalLlamaAdapter(),
}


def get_adapter(name: str) -> Adapter:
    adapter = ADAPTERS.get(name)
    if adapter is None:
        raise AgenticError(f"Adaptateur inconnu : {name}.", code="adaptateur")
    return adapter
