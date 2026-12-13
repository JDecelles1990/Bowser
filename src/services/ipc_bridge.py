"""Single-instance QLocalServer IPC bridge and opt-in `bowser://` URI protocol helper."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from src.core.uri_router import (
    OpenUrlRequest,
    deserialize_ipc_request,
    serialize_ipc_request,
)


def server_name_for_data_dir(data_dir: Path) -> str:
    """Derive a scoped QLocalServer pipe name from the resolved `data_dir`."""
    digest = hashlib.sha256(str(data_dir.resolve()).lower().encode("utf-8")).hexdigest()[:12]
    return f"bowser_ipc_{digest}"


class BowserSingleInstance(QObject):
    """Forwards inbound URLs from secondary launches to the running Bowser window."""

    open_request_received = Signal(object)

    def __init__(
        self,
        data_dir: Path,
        *,
        server_name: str | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.data_dir = Path(data_dir)
        self.server_name = server_name or server_name_for_data_dir(self.data_dir)
        self._server: QLocalServer | None = None

    def try_forward_to_running(self, request: OpenUrlRequest, timeout_ms: int = 500) -> bool:
        """Attempt to send `request` to an already-running instance on the scoped pipe."""
        socket = QLocalSocket(self)
        socket.connectToServer(self.server_name)
        if not socket.waitForConnected(timeout_ms):
            socket.abort()
            socket.deleteLater()
            return False

        payload = serialize_ipc_request(request)
        socket.write(payload)
        socket.flush()
        socket.waitForBytesWritten(timeout_ms)
        if socket.state() == QLocalSocket.LocalSocketState.ConnectedState:
            socket.disconnectFromServer()
            if socket.state() != QLocalSocket.LocalSocketState.UnconnectedState:
                socket.waitForDisconnected(200)
        socket.deleteLater()
        return True

    def start_listening(self) -> bool:
        """Bind `QLocalServer` on `self.server_name` to accept inbound IPC navigation."""
        if self._server is not None and self._server.isListening():
            return True

        server = QLocalServer(self)
        if not server.listen(self.server_name):
            # Remove stale pipe from a previous unclean exit and retry once.
            QLocalServer.removeServer(self.server_name)
            if not server.listen(self.server_name):
                server.deleteLater()
                return False

        server.newConnection.connect(self._on_new_connection)
        self._server = server
        return True

    @Slot()
    def _on_new_connection(self) -> None:
        if self._server is None:
            return
        while self._server.hasPendingConnections():
            client = self._server.nextPendingConnection()
            if client is None:
                continue
            client.disconnected.connect(client.deleteLater)
            if client.bytesAvailable() > 0:
                self._consume_client(client)
            else:
                client.readyRead.connect(self._on_client_ready_read)

    @Slot()
    def _on_client_ready_read(self) -> None:
        client = self.sender()
        if isinstance(client, QLocalSocket):
            self._consume_client(client)

    def _consume_client(self, client: QLocalSocket) -> None:
        raw = bytes(client.readAll())
        if raw:
            for line in raw.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    req = deserialize_ipc_request(line)
                except ValueError:
                    continue
                self.open_request_received.emit(req)
        try:
            client.readyRead.disconnect(self._on_client_ready_read)
        except Exception:
            pass
        if client.state() == QLocalSocket.LocalSocketState.ConnectedState:
            client.disconnectFromServer()

    def close(self) -> None:
        """Close the local IPC server cleanly."""
        if self._server is not None:
            server = self._server
            self._server = None
            try:
                server.newConnection.disconnect(self._on_new_connection)
            except Exception:
                pass
            server.close()
            server.deleteLater()


def register_bowser_protocol(executable_path: Path | None = None) -> tuple[bool, str]:
    """Opt-in HKCU Windows registry registration for `bowser://` custom URI handling.

    Never called automatically on startup or during tests.
    """
    if sys.platform != "win32":
        return False, "Custom URI registration is only supported on Windows."

    import winreg

    if executable_path is not None:
        cmd = f'"{executable_path.resolve()}" --open-uri "%1"'
    elif getattr(sys, "frozen", False):
        cmd = f'"{Path(sys.executable).resolve()}" --open-uri "%1"'
    else:
        cmd = f'"{Path(sys.executable).resolve()}" -m src.main --open-uri "%1"'

    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\bowser") as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "URL:Bowser Protocol")
            winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")
        with winreg.CreateKey(
            winreg.HKEY_CURRENT_USER, r"Software\Classes\bowser\shell\open\command"
        ) as cmd_key:
            winreg.SetValueEx(cmd_key, "", 0, winreg.REG_SZ, cmd)
    except OSError as exc:
        return False, f"Failed to register bowser:// protocol: {exc}"
    return True, f"Registered HKCU\\Software\\Classes\\bowser -> {cmd}"
