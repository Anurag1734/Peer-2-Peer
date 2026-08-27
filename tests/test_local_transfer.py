from __future__ import annotations

import socket
import tempfile
import time
import unittest
from pathlib import Path

from chunking import build_file_metadata
from config import AppConfig
from integrity import sha256_bytes
from transfer import TransferServer, request_chunk, request_metadata


def _free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class LocalTransferTests(unittest.TestCase):
    def test_metadata_and_chunk_request(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            shared_file = root / "example.txt"
            shared_file.write_bytes(b"peer-to-peer transfer test data" * 64)
            metadata = build_file_metadata(shared_file, chunk_size=128)

            tcp_port = _free_port()
            config = AppConfig(
                peer_name="TestPeer",
                peer_id="peer-1",
                udp_port=_free_port(),
                tcp_port=tcp_port,
                broadcast_address="127.255.255.255",
                shared_dir="shared",
                downloads_dir="downloads",
                chunks_dir="chunks",
                metadata_dir="metadata",
                logs_dir="logs",
            )
            server = TransferServer(
                config=config,
                metadata_lookup=lambda: {metadata.file_id: metadata},
                file_path_lookup=lambda file_id: shared_file,
                status_callback=lambda message: None,
            )
            server.start()
            time.sleep(0.2)
            try:
                remote_metadata = request_metadata("127.0.0.1", tcp_port, metadata.file_id, timeout=2.0)
                self.assertEqual(remote_metadata.sha256, metadata.sha256)

                header, payload = request_chunk("127.0.0.1", tcp_port, metadata.file_id, 0, timeout=2.0)
                self.assertEqual(header["sha256"], metadata.chunks[0].sha256)
                self.assertEqual(sha256_bytes(payload), metadata.chunks[0].sha256)
            finally:
                server.stop()


if __name__ == "__main__":
    unittest.main()
