from __future__ import annotations

import json
import logging
import socket
import struct
import threading
from pathlib import Path

from chunking import FileMetadata, read_chunk
from config import AppConfig


LOGGER = logging.getLogger(__name__)


def send_json(sock: socket.socket, payload: dict) -> None:
    encoded = json.dumps(payload).encode("utf-8")
    sock.sendall(struct.pack("!I", len(encoded)))
    sock.sendall(encoded)


def recv_exact(sock: socket.socket, byte_count: int) -> bytes:
    received = bytearray()
    while len(received) < byte_count:
        chunk = sock.recv(byte_count - len(received))
        if not chunk:
            raise ConnectionError("Connection closed before receiving expected data")
        received.extend(chunk)
    return bytes(received)


def recv_json(sock: socket.socket) -> dict:
    header = recv_exact(sock, 4)
    length = struct.unpack("!I", header)[0]
    payload = recv_exact(sock, length)
    return json.loads(payload.decode("utf-8"))


class TransferServer:
    def __init__(
        self,
        config: AppConfig,
        metadata_lookup,
        file_path_lookup,
        status_callback,
    ) -> None:
        self.config = config
        self.metadata_lookup = metadata_lookup
        self.file_path_lookup = file_path_lookup
        self.status_callback = status_callback
        self._running = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._running.set()
        self._thread = threading.Thread(target=self._serve_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running.clear()

    def _serve_loop(self) -> None:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            server.bind(("", self.config.tcp_port))
        except OSError as exc:
            LOGGER.warning("Transfer bind failed: %s", exc)
            self.status_callback(f"TCP server failed on port {self.config.tcp_port}: {exc}")
            server.close()
            return
        server.listen()
        server.settimeout(1.0)
        while self._running.is_set():
            try:
                conn, addr = server.accept()
            except socket.timeout:
                continue
            except OSError as exc:
                LOGGER.warning("Transfer server stopped: %s", exc)
                break

            worker = threading.Thread(
                target=self._handle_client,
                args=(conn, addr),
                daemon=True,
            )
            worker.start()
        server.close()

    def _handle_client(self, conn: socket.socket, addr) -> None:
        conn.settimeout(self.config.socket_timeout_seconds)
        try:
            request = recv_json(conn)
            action = request.get("action")

            if action == "list_files":
                summaries = [metadata.to_summary() for metadata in self.metadata_lookup().values()]
                send_json(
                    conn,
                    {
                        "status": "ok",
                        "peer_name": self.config.peer_name,
                        "peer_id": self.config.peer_id,
                        "files": summaries,
                    },
                )
                return

            file_id = request.get("file_id")
            metadata = self.metadata_lookup().get(file_id)
            if not metadata:
                send_json(conn, {"status": "error", "message": "Unknown file_id"})
                return

            if action == "metadata":
                send_json(conn, {"status": "ok", "metadata": metadata.to_dict()})
                return

            if action != "chunk":
                send_json(conn, {"status": "error", "message": "Unsupported action"})
                return

            chunk_index = request.get("chunk_index")
            if not isinstance(chunk_index, int) or chunk_index < 0 or chunk_index >= metadata.chunk_count:
                send_json(conn, {"status": "error", "message": "Invalid chunk index"})
                return

            chunk = metadata.chunks[chunk_index]
            path = self.file_path_lookup(file_id)
            data = read_chunk(path, chunk)
            send_json(
                conn,
                {
                    "status": "ok",
                    "chunk_index": chunk.index,
                    "size": chunk.size,
                    "sha256": chunk.sha256,
                },
            )
            conn.sendall(data)
            self.status_callback(f"Uploaded {metadata.name} chunk {chunk.index} to {addr[0]}")
        except Exception as exc:
            LOGGER.warning("Transfer error for %s: %s", addr, exc)
        finally:
            conn.close()


def request_file_list(ip_address: str, tcp_port: int, timeout: float) -> dict:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((ip_address, tcp_port))
        send_json(sock, {"action": "list_files"})
        return recv_json(sock)
    finally:
        sock.close()


def request_metadata(ip_address: str, tcp_port: int, file_id: str, timeout: float) -> FileMetadata:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((ip_address, tcp_port))
        send_json(sock, {"action": "metadata", "file_id": file_id})
        response = recv_json(sock)
        if response.get("status") != "ok":
            raise RuntimeError(response.get("message", "Metadata request failed"))
        return FileMetadata.from_dict(response["metadata"])
    finally:
        sock.close()


def request_chunk(ip_address: str, tcp_port: int, file_id: str, chunk_index: int, timeout: float) -> tuple[dict, bytes]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((ip_address, tcp_port))
        send_json(sock, {"action": "chunk", "file_id": file_id, "chunk_index": chunk_index})
        header = recv_json(sock)
        if header.get("status") != "ok":
            raise RuntimeError(header.get("message", "Chunk request failed"))
        payload = recv_exact(sock, header["size"])
        return header, payload
    finally:
        sock.close()
