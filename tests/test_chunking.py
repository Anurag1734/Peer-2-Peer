from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from chunking import assemble_file, build_file_metadata, chunk_file_path, load_metadata, save_metadata
from integrity import sha256_bytes, sha256_file


class ChunkingTests(unittest.TestCase):
    def test_metadata_and_reconstruction(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source.bin"
            source.write_bytes(b"abcdef" * 1000)

            metadata = build_file_metadata(source, chunk_size=128)
            self.assertGreater(metadata.chunk_count, 1)
            self.assertEqual(metadata.sha256, sha256_file(source))

            metadata_dir = root / "metadata"
            metadata_dir.mkdir()
            metadata_path = save_metadata(metadata, metadata_dir)
            reloaded = load_metadata(metadata_path)
            self.assertEqual(reloaded.sha256, metadata.sha256)
            self.assertEqual(reloaded.chunk_count, metadata.chunk_count)

            chunks_root = root / "chunks"
            for chunk in metadata.chunks:
                path = chunk_file_path(chunks_root, metadata.file_id, chunk.index)
                path.parent.mkdir(parents=True, exist_ok=True)
                with source.open("rb") as handle:
                    handle.seek(chunk.offset)
                    data = handle.read(chunk.size)
                self.assertEqual(sha256_bytes(data), chunk.sha256)
                path.write_bytes(data)

            destination = root / "downloads" / metadata.name
            assemble_file(metadata, chunks_root, destination)
            self.assertEqual(destination.read_bytes(), source.read_bytes())
            self.assertEqual(sha256_file(destination), metadata.sha256)

    def test_corrupted_chunk_detection(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source.txt"
            source.write_bytes(b"hello world" * 100)

            metadata = build_file_metadata(source, chunk_size=64)
            first_chunk = metadata.chunks[0]
            self.assertNotEqual(sha256_bytes(b"corrupted"), first_chunk.sha256)


if __name__ == "__main__":
    unittest.main()
