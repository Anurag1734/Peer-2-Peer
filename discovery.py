from __future__ import annotations

import json
import logging
import socket
import threading
import time
from dataclasses import dataclass, field

from config import AppConfig, detect_local_ip


LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class RemotePeer:
    peer_id: str
    peer_name: str
    ip_address: str
    tcp_port: int
    files: list[dict] = field(default_factory=list)
    last_seen: float = field(default_factory=time.time)
    source: str = "broadcast"


class DiscoveryService:
    def __init__(
        self,
        config: AppConfig,
        get_files_callback,
        peer_update_callback,
        status_callback,
    ) -> None:
        self.config = config
        self.get_files_callback = get_files_callback
        self.peer_update_callback = peer_update_callback
        self.status_callback = status_callback
        self.local_ip = detect_local_ip()
        self.peers: dict[str, RemotePeer] = {}
        self._running = threading.Event()
        self._sender_thread: threading.Thread | None = None
        self._listener_thread: threading.Thread | None = None
        self._prune_thread: threading.Thread | None = None

    def start(self) -> None:
        self._running.set()
        self._sender_thread = threading.Thread(target=self._sender_loop, daemon=True)
        self._listener_thread = threading.Thread(target=self._listener_loop, daemon=True)
        self._prune_thread = threading.Thread(target=self._prune_loop, daemon=True)
        self._sender_thread.start()
        self._listener_thread.start()
        self._prune_thread.start()

    def stop(self) -> None:
        self._running.clear()

    def _build_announcement(self) -> bytes:
        payload = {
            "type": "announce",
            "peer_id": self.config.peer_id,
            "peer_name": self.config.peer_name,
            "tcp_port": self.config.tcp_port,
            "timestamp": time.time(),
            "files": self.get_files_callback(),
        }
        return json.dumps(payload).encode("utf-8")

    def _sender_loop(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(self.config.socket_timeout_seconds)
        while self._running.is_set():
            try:
                message = self._build_announcement()
                sock.sendto(
                    message,
                    (self.config.broadcast_address or "255.255.255.255", self.config.udp_port),
                )
            except OSError as exc:
                LOGGER.warning("Discovery send failed: %s", exc)
                self.status_callback(f"Discovery broadcast failed: {exc}")
            time.sleep(self.config.announce_interval_seconds)
        sock.close()

    def _listener_loop(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("", self.config.udp_port))
        except OSError as exc:
            LOGGER.warning("Discovery bind failed: %s", exc)
            self.status_callback(f"Discovery listener failed on UDP {self.config.udp_port}: {exc}")
            sock.close()
            return
        sock.settimeout(1.0)
        while self._running.is_set():
            try:
                data, addr = sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError as exc:
                LOGGER.warning("Discovery listener stopped: %s", exc)
                break

            if addr[0] == self.local_ip:
                continue

            try:
                payload = json.loads(data.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                LOGGER.warning("Malformed discovery message from %s", addr[0])
                continue

            if payload.get("type") != "announce":
                continue

            peer_id = payload.get("peer_id")
            tcp_port = payload.get("tcp_port")
            peer_name = payload.get("peer_name")
            files = payload.get("files", [])

            if not peer_id or not isinstance(tcp_port, int) or not peer_name:
                LOGGER.warning("Invalid discovery payload from %s", addr[0])
                continue

            self.peers[peer_id] = RemotePeer(
                peer_id=peer_id,
                peer_name=peer_name,
                ip_address=addr[0],
                tcp_port=tcp_port,
                files=files,
                last_seen=time.time(),
                source="broadcast",
            )
            self.peer_update_callback(self.get_peers())
        sock.close()

    def _prune_loop(self) -> None:
        while self._running.is_set():
            now = time.time()
            expired = [
                peer_id
                for peer_id, peer in self.peers.items()
                if peer.source == "broadcast"
                and now - peer.last_seen > self.config.peer_timeout_seconds
            ]
            for peer_id in expired:
                self.peers.pop(peer_id, None)
            if expired:
                self.peer_update_callback(self.get_peers())
            time.sleep(1.0)

    def add_manual_peer(self, ip_address: str, tcp_port: int) -> None:
        peer_id = f"manual-{ip_address}-{tcp_port}"
        self.peers[peer_id] = RemotePeer(
            peer_id=peer_id,
            peer_name=f"Manual {ip_address}",
            ip_address=ip_address,
            tcp_port=tcp_port,
            files=[],
            last_seen=time.time(),
            source="manual",
        )
        self.peer_update_callback(self.get_peers())

    def update_manual_peer_files(self, peer_id: str, files: list[dict], peer_name: str | None = None) -> None:
        peer = self.peers.get(peer_id)
        if not peer:
            return
        peer.files = files
        peer.last_seen = time.time()
        if peer_name:
            peer.peer_name = peer_name
        self.peer_update_callback(self.get_peers())

    def get_peers(self) -> list[RemotePeer]:
        return sorted(self.peers.values(), key=lambda peer: (peer.peer_name.lower(), peer.ip_address))
