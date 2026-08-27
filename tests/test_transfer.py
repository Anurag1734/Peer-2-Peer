from __future__ import annotations

import unittest

from chunking import FileMetadata


class MetadataShapeTests(unittest.TestCase):
    def test_round_trip_dict(self) -> None:
        metadata = FileMetadata.from_dict(
            {
                "file_id": "abc",
                "name": "file.txt",
                "size": 10,
                "sha256": "deadbeef",
                "chunk_size": 4,
                "chunk_count": 2,
                "chunks": [
                    {"index": 0, "offset": 0, "size": 4, "sha256": "111"},
                    {"index": 1, "offset": 4, "size": 6, "sha256": "222"},
                ],
            }
        )
        self.assertEqual(metadata.to_dict()["name"], "file.txt")
        self.assertEqual(metadata.chunk_count, 2)


if __name__ == "__main__":
    unittest.main()
