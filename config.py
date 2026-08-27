from __future__ import annotations

import json
import socket
from dataclasses import asdict, dataclass
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"


@dataclass(slots=True)
class AppConfig:
    peer_name: str
    peer_id: str
    udp_port: int = 50500
    tcp_port: int = 50600
    broadcast_address: str | None = None
    chunk_size: int = 256 * 1024
    chunk_retry_count: int = 3
    announce_interval_seconds: float = 3.0
    peer_timeout_seconds: float = 10.0
    socket_timeout_seconds: float = 5.0
    shared_dir: str = "shared"
    downloads_dir: str = "downloads"
    chunks_dir: str = "chunks"
    metadata_dir: str = "metadata"
    logs_dir: str = "logs"

    @property
    def shared_path(self) -> Path:
        return BASE_DIR / self.shared_dir

    @property
    def downloads_path(self) -> Path:
        return BASE_DIR / self.downloads_dir

    @property
    def chunks_path(self) -> Path:
        return BASE_DIR / self.chunks_dir

    @property
    def metadata_path(self) -> Path:
        return BASE_DIR / self.metadata_dir

    @property
    def logs_path(self) -> Path:
        return BASE_DIR / self.logs_dir

    def to_json_dict(self) -> dict:
        return asdict(self)


def detect_local_ip() -> str:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def infer_broadcast_address(local_ip: str) -> str:
    try:
        octets = local_ip.split(".")
        if len(octets) == 4:
            return ".".join(octets[:3] + ["255"])
    except Exception:
        pass
    return "255.255.255.255"


def make_default_peer_name() -> str:
    hostname = socket.gethostname() or "peer"
    return hostname


def make_default_peer_id(local_ip: str, tcp_port: int) -> str:
    safe_ip = local_ip.replace(".", "-")
    return f"{safe_ip}-{tcp_port}"


def load_config() -> AppConfig:
    local_ip = detect_local_ip()
    defaults = AppConfig(
        peer_name=make_default_peer_name(),
        peer_id=make_default_peer_id(local_ip, 50600),
        broadcast_address=infer_broadcast_address(local_ip),
    )

    if CONFIG_PATH.exists():
        user_data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        merged = {**defaults.to_json_dict(), **user_data}
        if "peer_id" not in user_data:
            merged["peer_id"] = make_default_peer_id(local_ip, merged["tcp_port"])
        return AppConfig(**merged)

    defaults.peer_id = make_default_peer_id(local_ip, defaults.tcp_port)
    return defaults


def write_default_config_if_missing(config: AppConfig) -> None:
    if CONFIG_PATH.exists():
        return
    CONFIG_PATH.write_text(
        json.dumps(config.to_json_dict(), indent=2),
        encoding="utf-8",
    )


def ensure_directories(config: AppConfig) -> None:
    config.shared_path.mkdir(parents=True, exist_ok=True)
    config.downloads_path.mkdir(parents=True, exist_ok=True)
    config.chunks_path.mkdir(parents=True, exist_ok=True)
    config.metadata_path.mkdir(parents=True, exist_ok=True)
    config.logs_path.mkdir(parents=True, exist_ok=True)
