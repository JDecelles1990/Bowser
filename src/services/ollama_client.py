"""Native HTTP client for local Ollama endpoints (/api/tags, /api/chat, /api/embed)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import ValidationError

from src.core.ollama_actions import (
    OLLAMA_CHAT_MODEL,
    OLLAMA_CHAT_NUM_CTX,
    OLLAMA_DEFAULT_BASE_URL,
    OLLAMA_EMBED_MODEL,
    OLLAMA_EMBED_NUM_CTX,
    OLLAMA_EMBED_NUM_GPU,
    OllamaActionSpec,
    VisionTriageResult,
    build_chat_messages,
    format_vision_triage,
    parse_vision_triage_json,
)
from src.core.vector_math import normalize_vector

_NATIVE_PATHS = frozenset({"/api/tags", "/api/chat", "/api/embed"})


class OllamaError(RuntimeError):
    """Base error for Ollama client failures."""


class OllamaUnavailableError(OllamaError):
    """Raised when local Ollama daemon is unreachable or times out."""


class OllamaResponseError(OllamaError):
    """Raised when Ollama returns malformed or invalid response content."""


@dataclass(frozen=True, slots=True)
class OllamaHealthStatus:
    """Result of probing Ollama /api/tags."""

    online: bool
    models: tuple[str, ...] = ()
    error: str | None = None


@dataclass(frozen=True, slots=True)
class ActionExecutionResult:
    """Result returned after executing an OllamaActionSpec."""

    action_id: str
    raw_text: str
    display_text: str
    structured: VisionTriageResult | None = None


class OllamaClient:
    """Strict native Ollama client (`http://127.0.0.1:11434/api/*`, never `/v1`)."""

    def __init__(
        self,
        base_url: str = OLLAMA_DEFAULT_BASE_URL,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._transport = transport

    def _make_client(self, timeout: float) -> httpx.Client:
        http_timeout = httpx.Timeout(timeout, connect=min(1.0, timeout))
        kwargs: dict[str, Any] = {"base_url": self.base_url, "timeout": http_timeout}
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.Client(**kwargs)

    @staticmethod
    def _validate_native_path(path: str) -> str:
        if path.startswith("/v1") or path not in _NATIVE_PATHS:
            raise ValueError(f"Only native Ollama endpoints {_NATIVE_PATHS} are allowed, got {path!r}")
        return path

    def check_health(self, timeout: float = 2.0) -> OllamaHealthStatus:
        """Probe `/api/tags` with a short timeout; never raises on connection failure."""
        path = self._validate_native_path("/api/tags")
        try:
            with self._make_client(timeout) as client:
                resp = client.get(path)
                resp.raise_for_status()
                payload = resp.json()
        except httpx.HTTPError as exc:
            return OllamaHealthStatus(online=False, models=(), error=str(exc))
        except ValueError as exc:
            return OllamaHealthStatus(online=False, models=(), error=str(exc))

        raw_models = payload.get("models") if isinstance(payload, dict) else []
        names: list[str] = []
        if isinstance(raw_models, list):
            for item in raw_models:
                if isinstance(item, dict) and item.get("name"):
                    names.append(str(item["name"]))
        return OllamaHealthStatus(online=True, models=tuple(names))

    def run_action(
        self,
        spec: OllamaActionSpec,
        user_text: str,
        *,
        page_title: str = "",
        page_url: str = "",
        image_bytes: bytes | None = None,
        timeout: float = 60.0,
    ) -> ActionExecutionResult:
        """Execute a declarative micro-skill against native `/api/chat`."""
        path = self._validate_native_path("/api/chat")
        messages = build_chat_messages(
            spec,
            user_text,
            page_title=page_title,
            page_url=page_url,
            image_bytes=image_bytes,
        )
        request_body: dict[str, Any] = {
            "model": OLLAMA_CHAT_MODEL,
            "think": False,
            "stream": False,
            "options": {
                "num_ctx": OLLAMA_CHAT_NUM_CTX,
                "temperature": spec.temperature,
            },
            "messages": messages,
        }
        if spec.structured_output:
            request_body["format"] = VisionTriageResult.model_json_schema()

        try:
            with self._make_client(timeout) as client:
                resp = client.post(path, json=request_body)
                resp.raise_for_status()
                data = resp.json()
        except (httpx.ConnectError, httpx.TimeoutException, httpx.TransportError) as exc:
            raise OllamaUnavailableError(f"Ollama unavailable at {self.base_url}: {exc}") from exc
        except httpx.HTTPStatusError as exc:
            raise OllamaResponseError(
                f"Ollama /api/chat returned HTTP {exc.response.status_code}"
            ) from exc
        except ValueError as exc:
            raise OllamaResponseError(f"Invalid JSON from Ollama /api/chat: {exc}") from exc

        message = data.get("message") if isinstance(data, dict) else None
        raw_content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(raw_content, str):
            raise OllamaResponseError("Missing message.content in Ollama /api/chat response")

        if spec.structured_output:
            try:
                parsed = parse_vision_triage_json(raw_content)
            except (ValidationError, ValueError) as exc:
                raise OllamaResponseError(
                    f"Failed to validate vision_triage JSON: {exc}"
                ) from exc
            return ActionExecutionResult(
                action_id=spec.action_id,
                raw_text=raw_content,
                display_text=format_vision_triage(parsed),
                structured=parsed,
            )

        return ActionExecutionResult(
            action_id=spec.action_id,
            raw_text=raw_content,
            display_text=raw_content.strip(),
            structured=None,
        )

    def embed(self, text: str, *, timeout: float = 15.0) -> list[float]:
        """Generate a CPU-pinned L2-normalized embedding vector via `/api/embed`."""
        path = self._validate_native_path("/api/embed")
        request_body: dict[str, Any] = {
            "model": OLLAMA_EMBED_MODEL,
            "input": text,
            "options": {
                "num_gpu": OLLAMA_EMBED_NUM_GPU,
                "num_ctx": OLLAMA_EMBED_NUM_CTX,
            },
        }
        try:
            with self._make_client(timeout) as client:
                resp = client.post(path, json=request_body)
                resp.raise_for_status()
                data = resp.json()
        except (httpx.ConnectError, httpx.TimeoutException, httpx.TransportError) as exc:
            raise OllamaUnavailableError(f"Ollama unavailable at {self.base_url}: {exc}") from exc
        except httpx.HTTPStatusError as exc:
            raise OllamaResponseError(
                f"Ollama /api/embed returned HTTP {exc.response.status_code}"
            ) from exc
        except ValueError as exc:
            raise OllamaResponseError(f"Invalid JSON from Ollama /api/embed: {exc}") from exc

        raw_vec: Any = None
        if isinstance(data, dict):
            embeddings = data.get("embeddings")
            if isinstance(embeddings, list) and embeddings:
                raw_vec = embeddings[0]
            elif isinstance(data.get("embedding"), list):
                raw_vec = data["embedding"]

        if not isinstance(raw_vec, list) or not raw_vec:
            raise OllamaResponseError("Missing embedding vector in Ollama /api/embed response")

        return normalize_vector([float(v) for v in raw_vec])
