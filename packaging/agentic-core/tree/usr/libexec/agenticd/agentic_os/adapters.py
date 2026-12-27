# Adaptateurs protocolaires. GNU GPL v3.
"""chat_completions, anthropic_messages, responses, local_llama."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .errors import AgenticError, missing_key_error
from .http_client import request_json
from .secrets import SecretStore


def _messages(payload: dict[str, Any]) -> list[dict[str, str]]:
    messages = payload.get("messages")
    if not isinstance(messages, list) or not messages:
        raise AgenticError("La liste des messages est vide.", code="requete")
    cleaned = []
    for item in messages:
        if not isinstance(item, dict):
            raise AgenticError("Message mal formé.", code="requete")
        role = str(item.get("role") or "")
        content = item.get("content")
        if role not in {"system", "user", "assistant"} or not isinstance(content, str):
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


def _auth_optional(spec: dict[str, Any]) -> bool:
    return str(spec.get("auth") or "required") == "optional"


def _api_key(provider: str, spec: dict[str, Any], store: SecretStore) -> str | None:
    key = store.get_key(provider)
    if key:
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


class AnthropicMessagesAdapter(Adapter):
    name = "anthropic_messages"

    def complete(self, provider, spec, payload, store):
        key = _api_key(provider, spec, store)
        messages = _messages(payload)
        system = None
        converted = []
        for item in messages:
            if item["role"] == "system":
                system = item["content"] if system is None else system + "\n" + item["content"]
            else:
                converted.append(item)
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
        messages = _messages(payload)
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


class LocalLlamaAdapter(Adapter):
    name = "local_llama"

    def complete(self, provider, spec, payload, store):
        keyfile = local_key_path()
        if not keyfile.is_file():
            raise AgenticError(
                "La clé locale emperor-ia est absente. Lancez emperor-ia setup.",
                code="local",
                status=503,
            )
        key = keyfile.read_text(encoding="utf-8").strip()
        headers = {"Authorization": f"Bearer {key}"}
        body = {
            "model": payload.get("model") or spec.get("model") or "emperor-ia",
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
