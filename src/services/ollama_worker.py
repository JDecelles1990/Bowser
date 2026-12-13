"""Non-blocking QThread worker orchestration for Ollama actions, health, and search embeds."""

from __future__ import annotations

from typing import Callable, Literal

from PySide6.QtCore import QObject, QThread, Signal, Slot

from src.core.ollama_actions import OllamaActionSpec
from src.services.ollama_client import (
    ActionExecutionResult,
    OllamaClient,
    OllamaError,
    OllamaHealthStatus,
)

TaskKind = Literal["action", "health", "embed"]


class _CallableThread(QThread):
    """Runs a blocking callable off the GUI thread and emits result or error."""

    completed = Signal(int, object)
    failed = Signal(int, str)

    def __init__(
        self,
        request_id: int,
        kind: TaskKind,
        fn: Callable[[], object],
        *,
        action_id: str = "",
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.request_id = request_id
        self.kind = kind
        self.action_id = action_id
        self._fn = fn

    def run(self) -> None:
        try:
            result = self._fn()
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(self.request_id, str(exc))
            return
        self.completed.emit(self.request_id, result)


class OllamaWorkerManager(QObject):
    """Coordinates background Ollama QThreads with monotonic request-ID cancellation."""

    action_started = Signal(int, str)
    action_completed = Signal(int, object)
    action_failed = Signal(int, str, str)
    health_updated = Signal(object)
    query_embedded = Signal(int, object)

    def __init__(self, client: OllamaClient, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.client = client
        self._active_action_id: int = 0
        self._active_embed_id: int = 0
        self._health_seq: int = 0
        self._threads: dict[int, _CallableThread] = {}
        self._seq_counter: int = 0
        self._shutting_down: bool = False

    @property
    def active_action_id(self) -> int:
        return self._active_action_id

    @property
    def active_thread_count(self) -> int:
        return len(self._threads)

    def _launch_thread(
        self,
        *,
        request_id: int,
        kind: TaskKind,
        fn: Callable[[], object],
        action_id: str = "",
    ) -> None:
        self._seq_counter += 1
        token = self._seq_counter
        thread = _CallableThread(
            request_id,
            kind,
            fn,
            action_id=action_id,
            parent=None,
        )
        self._threads[token] = thread
        # Connect strictly to QObject bound @Slot methods so Qt queues onto main thread.
        thread.completed.connect(self._on_worker_completed)
        thread.failed.connect(self._on_worker_failed)
        thread.finished.connect(self._on_worker_finished)
        thread.start()

    @Slot(int, object)
    def _on_worker_completed(self, request_id: int, result: object) -> None:
        if self._shutting_down:
            return
        sender = self.sender()
        if not isinstance(sender, _CallableThread):
            return
        if sender.kind == "action":
            if request_id == self._active_action_id:
                self.action_completed.emit(request_id, result)
        elif sender.kind == "health":
            self.health_updated.emit(result)
        elif sender.kind == "embed":
            if request_id == self._active_embed_id:
                self.query_embedded.emit(request_id, result)

    @Slot(int, str)
    def _on_worker_failed(self, request_id: int, error_msg: str) -> None:
        if self._shutting_down:
            return
        sender = self.sender()
        if not isinstance(sender, _CallableThread):
            return
        if sender.kind == "action":
            if request_id == self._active_action_id:
                self.action_failed.emit(request_id, sender.action_id, error_msg)
        elif sender.kind == "health":
            self.health_updated.emit(
                OllamaHealthStatus(online=False, models=(), error=error_msg)
            )
        elif sender.kind == "embed":
            if request_id == self._active_embed_id:
                self.query_embedded.emit(request_id, None)

    @Slot()
    def _on_worker_finished(self) -> None:
        sender = self.sender()
        if isinstance(sender, _CallableThread):
            sender.wait(2000)
            for token, thread in list(self._threads.items()):
                if thread is sender:
                    self._threads.pop(token, None)

    def submit_action(
        self,
        spec: OllamaActionSpec,
        user_text: str,
        *,
        page_title: str = "",
        page_url: str = "",
        image_bytes: bytes | None = None,
    ) -> int:
        """Start an Ollama chat action on a QThread, superseding any older in-flight action."""
        self._active_action_id += 1
        req_id = self._active_action_id
        self.action_started.emit(req_id, spec.action_id)

        def _task() -> ActionExecutionResult:
            return self.client.run_action(
                spec,
                user_text,
                page_title=page_title,
                page_url=page_url,
                image_bytes=image_bytes,
            )

        self._launch_thread(
            request_id=req_id,
            kind="action",
            fn=_task,
            action_id=spec.action_id,
        )
        return req_id

    def cancel_active_action(self) -> None:
        """Invalidate the current action ID so any in-flight worker result is discarded."""
        self._active_action_id += 1

    def probe_health_async(self, timeout: float = 2.0) -> int:
        """Run non-blocking `/api/tags` probe and emit `health_updated`."""
        self._health_seq += 1
        seq = self._health_seq

        def _task() -> OllamaHealthStatus:
            return self.client.check_health(timeout=timeout)

        self._launch_thread(request_id=seq, kind="health", fn=_task)
        return seq

    def submit_query_embed(self, query: str) -> int:
        """Compute a query embedding asynchronously, superseding older search queries."""
        self._active_embed_id += 1
        seq = self._active_embed_id

        def _task() -> list[float] | None:
            try:
                return self.client.embed(query, timeout=5.0)
            except OllamaError:
                return None

        self._launch_thread(request_id=seq, kind="embed", fn=_task)
        return seq

    def shutdown(self, timeout_ms: int = 5000) -> None:
        """Cancel pending deliveries and wait for active Ollama QThreads to finish."""
        self._shutting_down = True
        self._active_action_id += 1
        self._active_embed_id += 1
        for thread in list(self._threads.values()):
            if thread.isRunning():
                thread.quit()
                thread.wait(timeout_ms)
        self._threads.clear()
