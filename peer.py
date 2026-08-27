from __future__ import annotations

import logging
import queue
import threading
from dataclasses import dataclass
from pathlib import Path

from chunking import (
    FileMetadata,
    assemble_file,
    build_file_metadata,
    chunk_file_path,
    chunk_temp_dir,
    save_metadata,
)
from config import AppConfig, detect_local_ip, ensure_directories, load_config, write_default_config_if_missing
from discovery import DiscoveryService, RemotePeer
from integrity import sha256_bytes, sha256_file
from transfer import TransferServer, request_chunk, request_file_list, request_metadata


LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class AvailableFile:
    owner_peer_id: str
    owner_name: str
    owner_ip: str
    owner_port: int
    file_id: str
    name: str
    size: int
    chunk_count: int
    sha256: str


class PeerNode:
    def __init__(self, event_queue: queue.Queue) -> None:
        self.event_queue = event_queue
        self.config = load_config()
        ensure_directories(self.config)
        write_default_config_if_missing(self.config)
        self.local_ip = detect_local_ip()
        self._metadata_lock = threading.Lock()
        self._metadata_by_file_id: dict[str, FileMetadata] = {}
        self._file_paths_by_id: dict[str, Path] = {}
        self._download_lock = threading.Lock()

        self.discovery = DiscoveryService(
            self.config,
            get_files_callback=self.get_shared_summaries,
            peer_update_callback=self._on_peers_updated,
            status_callback=self._emit_status,
        )
        self.transfer_server = TransferServer(
            self.config,
            metadata_lookup=self.get_shared_metadata,
            file_path_lookup=self.get_file_path,
            status_callback=self._emit_status,
        )

    def start(self) -> None:
        self.refresh_shared_files()
        self.transfer_server.start()
        self.discovery.start()
        self._emit_status("Peer started")

    def stop(self) -> None:
        self.discovery.stop()
        self.transfer_server.stop()
        self._emit_status("Peer stopped")

    def _emit_status(self, message: str) -> None:
        LOGGER.info(message)
        self.event_queue.put(("status", message))

    def _on_peers_updated(self, peers: list[RemotePeer]) -> None:
        self.event_queue.put(("peers", peers))
        self.event_queue.put(("available_files", self.build_available_files(peers)))

    def refresh_shared_files(self) -> None:
        metadata_by_file_id: dict[str, FileMetadata] = {}
        file_paths_by_id: dict[str, Path] = {}

        for path in sorted(self.config.shared_path.iterdir()):
            if not path.is_file():
                continue
            metadata = build_file_metadata(path, self.config.chunk_size)
            save_metadata(metadata, self.config.metadata_path)
            metadata_by_file_id[metadata.file_id] = metadata
            file_paths_by_id[metadata.file_id] = path

        with self._metadata_lock:
            self._metadata_by_file_id = metadata_by_file_id
            self._file_paths_by_id = file_paths_by_id

        self.event_queue.put(("shared_files", list(metadata_by_file_id.values())))
        self.event_queue.put(("available_files", self.build_available_files(self.discovery.get_peers())))
        self._emit_status("Shared file list refreshed")

    def get_shared_metadata(self) -> dict[str, FileMetadata]:
        with self._metadata_lock:
            return dict(self._metadata_by_file_id)

    def get_file_path(self, file_id: str) -> Path:
        with self._metadata_lock:
            path = self._file_paths_by_id.get(file_id)
        if not path:
            raise FileNotFoundError(file_id)
        return path

    def get_shared_summaries(self) -> list[dict]:
        return [metadata.to_summary() for metadata in self.get_shared_metadata().values()]

    def build_available_files(self, peers: list[RemotePeer]) -> list[AvailableFile]:
        available: list[AvailableFile] = []
        for peer in peers:
            for file_summary in peer.files:
                if not isinstance(file_summary, dict):
                    continue
                available.append(
                    AvailableFile(
                        owner_peer_id=peer.peer_id,
                        owner_name=peer.peer_name,
                        owner_ip=peer.ip_address,
                        owner_port=peer.tcp_port,
                        file_id=file_summary["file_id"],
                        name=file_summary["name"],
                        size=file_summary["size"],
                        chunk_count=file_summary["chunk_count"],
                        sha256=file_summary["sha256"],
                    )
                )
        return available

    def add_manual_peer(self, endpoint: str) -> None:
        ip_address, port_text = endpoint.split(":", 1)
        tcp_port = int(port_text)
        self.discovery.add_manual_peer(ip_address.strip(), tcp_port)
        self.refresh_manual_peer(f"manual-{ip_address.strip()}-{tcp_port}")
        self._emit_status(f"Manual peer added: {ip_address.strip()}:{tcp_port}")

    def refresh_manual_peers(self) -> None:
        for peer in self.discovery.get_peers():
            if peer.source == "manual":
                self.refresh_manual_peer(peer.peer_id)

    def refresh_manual_peer(self, peer_id: str) -> None:
        peer = next((candidate for candidate in self.discovery.get_peers() if candidate.peer_id == peer_id), None)
        if not peer:
            return
        try:
            response = request_file_list(peer.ip_address, peer.tcp_port, self.config.socket_timeout_seconds)
        except Exception as exc:
            self._emit_status(f"Manual peer refresh failed for {peer.ip_address}:{peer.tcp_port} - {exc}")
            return

        if response.get("status") != "ok":
            self._emit_status(f"Manual peer refresh rejected by {peer.ip_address}:{peer.tcp_port}")
            return

        self.discovery.update_manual_peer_files(
            peer_id=peer_id,
            files=response.get("files", []),
            peer_name=response.get("peer_name"),
        )
        self._emit_status(f"Manual peer refreshed: {peer.ip_address}:{peer.tcp_port}")

    def download_file(self, available_file: AvailableFile) -> None:
        if not self._download_lock.acquire(blocking=False):
            self._emit_status("Another download is already running")
            return

        worker = threading.Thread(
            target=self._download_worker,
            args=(available_file,),
            daemon=True,
        )
        worker.start()

    def _download_worker(self, available_file: AvailableFile) -> None:
        try:
            self._emit_status(f"Requesting metadata for {available_file.name}")
            metadata = request_metadata(
                available_file.owner_ip,
                available_file.owner_port,
                available_file.file_id,
                self.config.socket_timeout_seconds,
            )

            temp_dir = chunk_temp_dir(self.config.chunks_path, metadata.file_id)
            temp_dir.mkdir(parents=True, exist_ok=True)

            downloaded_indices: list[int] = []
            total_chunks = metadata.chunk_count
            failed_chunks: list[int] = []

            for chunk in metadata.chunks:
                success = False
                for attempt in range(1, self.config.chunk_retry_count + 1):
                    try:
                        header, payload = request_chunk(
                            available_file.owner_ip,
                            available_file.owner_port,
                            metadata.file_id,
                            chunk.index,
                            self.config.socket_timeout_seconds,
                        )
                        received_hash = sha256_bytes(payload)
                        if header["sha256"] != chunk.sha256 or received_hash != chunk.sha256:
                            raise ValueError(f"Hash mismatch on chunk {chunk.index}")
                        chunk_path = chunk_file_path(self.config.chunks_path, metadata.file_id, chunk.index)
                        chunk_path.write_bytes(payload)
                        downloaded_indices.append(chunk.index)
                        success = True
                        self.event_queue.put(
                            (
                                "progress",
                                {
                                    "filename": metadata.name,
                                    "completed": len(downloaded_indices),
                                    "total": total_chunks,
                                    "status": f"Downloading chunk {chunk.index + 1}/{total_chunks}",
                                },
                            )
                        )
                        break
                    except Exception as exc:
                        LOGGER.warning(
                            "Chunk %s download failed on attempt %s: %s",
                            chunk.index,
                            attempt,
                            exc,
                        )
                        self._emit_status(
                            f"Retry {attempt}/{self.config.chunk_retry_count} for chunk {chunk.index} of {metadata.name}"
                        )
                if not success:
                    failed_chunks.append(chunk.index)
                    break

            if failed_chunks:
                self.event_queue.put(
                    (
                        "progress",
                        {
                            "filename": metadata.name,
                            "completed": len(downloaded_indices),
                            "total": total_chunks,
                            "status": f"Failed chunks: {failed_chunks}",
                        },
                    )
                )
                self._emit_status(f"Download failed for {metadata.name}; missing chunks {failed_chunks}")
                return

            destination = self.config.downloads_path / metadata.name
            assemble_file(metadata, self.config.chunks_path, destination)
            final_hash = sha256_file(destination)
            if final_hash != metadata.sha256:
                self._emit_status(f"Final file hash mismatch for {metadata.name}")
                self.event_queue.put(
                    (
                        "progress",
                        {
                            "filename": metadata.name,
                            "completed": total_chunks,
                            "total": total_chunks,
                            "status": "Integrity check failed after reconstruction",
                        },
                    )
                )
                return

            self.event_queue.put(
                (
                    "progress",
                    {
                        "filename": metadata.name,
                        "completed": total_chunks,
                        "total": total_chunks,
                        "status": f"Download complete: {destination}",
                    },
                )
            )
            self._emit_status(f"Download complete for {metadata.name}")
        except Exception as exc:
            LOGGER.exception("Download failed")
            self._emit_status(f"Download failed: {exc}")
        finally:
            self._download_lock.release()

    def get_runtime_info(self) -> dict:
        return {
            "peer_name": self.config.peer_name,
            "peer_id": self.config.peer_id,
            "local_ip": self.local_ip,
            "tcp_port": self.config.tcp_port,
            "udp_port": self.config.udp_port,
            "broadcast_address": self.config.broadcast_address,
            "downloads_path": str(self.config.downloads_path),
        }
