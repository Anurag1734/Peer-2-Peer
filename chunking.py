from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from integrity import sha256_bytes, sha256_file


@dataclass(slots=True)
class ChunkInfo:
    index: int
    offset: int
    size: int
    sha256: str


@dataclass(slots=True)
class FileMetadata:
    file_id: str
    name: str
    size: int
    sha256: str
    chunk_size: int
    chunk_count: int
    chunks: list[ChunkInfo]

    def to_dict(self) -> dict:
        return asdict(self)

    def to_summary(self) -> dict:
        return {
            "file_id": self.file_id,
            "name": self.name,
            "size": self.size,
            "sha256": self.sha256,
            "chunk_count": self.chunk_count,
            "chunk_size": self.chunk_size,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "FileMetadata":
        chunks = [ChunkInfo(**chunk) for chunk in data["chunks"]]
        return cls(
            file_id=data["file_id"],
            name=data["name"],
            size=data["size"],
            sha256=data["sha256"],
            chunk_size=data["chunk_size"],
            chunk_count=data["chunk_count"],
            chunks=chunks,
        )


def build_file_metadata(path: str | Path, chunk_size: int) -> FileMetadata:
    file_path = Path(path)
    size = file_path.stat().st_size
    chunks: list[ChunkInfo] = []

    with file_path.open("rb") as handle:
        index = 0
        while True:
            offset = handle.tell()
            data = handle.read(chunk_size)
            if not data:
                break
            chunks.append(
                ChunkInfo(
                    index=index,
                    offset=offset,
                    size=len(data),
                    sha256=sha256_bytes(data),
                )
            )
            index += 1

    file_hash = sha256_file(file_path)
    file_id = file_hash

    return FileMetadata(
        file_id=file_id,
        name=file_path.name,
        size=size,
        sha256=file_hash,
        chunk_size=chunk_size,
        chunk_count=len(chunks),
        chunks=chunks,
    )


def save_metadata(metadata: FileMetadata, metadata_dir: str | Path) -> Path:
    metadata_path = Path(metadata_dir) / f"{metadata.file_id}.json"
    metadata_path.write_text(json.dumps(metadata.to_dict(), indent=2), encoding="utf-8")
    return metadata_path


def load_metadata(metadata_path: str | Path) -> FileMetadata:
    return FileMetadata.from_dict(json.loads(Path(metadata_path).read_text(encoding="utf-8")))


def read_chunk(path: str | Path, chunk: ChunkInfo) -> bytes:
    with Path(path).open("rb") as handle:
        handle.seek(chunk.offset)
        return handle.read(chunk.size)


def chunk_temp_dir(chunks_root: str | Path, file_id: str) -> Path:
    return Path(chunks_root) / file_id


def chunk_file_path(chunks_root: str | Path, file_id: str, index: int) -> Path:
    return chunk_temp_dir(chunks_root, file_id) / f"chunk_{index:05d}.part"


def assemble_file(metadata: FileMetadata, chunks_root: str | Path, output_path: str | Path) -> Path:
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp_dir = chunk_temp_dir(chunks_root, metadata.file_id)

    with destination.open("wb") as outfile:
        for chunk in metadata.chunks:
            chunk_path = temp_dir / f"chunk_{chunk.index:05d}.part"
            outfile.write(chunk_path.read_bytes())

    return destination
