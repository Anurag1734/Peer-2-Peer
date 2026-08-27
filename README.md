# P2P File Sharing

Simple peer-to-peer file sharing for computers on the same LAN. Each running peer can:

- announce itself with UDP broadcast
- discover other peers on the local network
- advertise files from a controlled `shared/` folder
- serve file metadata and file chunks over TCP
- download files into `downloads/`
- verify every chunk and the final file with SHA-256

The project keeps the original idea of UDP peer discovery plus TCP chunk transfer, but wraps it into a single runnable application.

## Architecture

Each peer runs all roles at once inside one process:

```text
                    UDP broadcast
        +-----------------------------------+
        |                                   v
+----------------+                  +----------------+
|   Peer A       |                  |   Peer B       |
|                |                  |                |
| Tkinter UI     |                  | Tkinter UI     |
| Peer service   |<-- TCP chunks -->| Peer service   |
| Discovery loop |                  | Discovery loop |
| TCP server     |                  | TCP server     |
+----------------+                  +----------------+
        ^                                   |
        +-----------------------------------+
                    UDP broadcast
```

## Features

- Single command startup with `python app.py`
- Tkinter desktop UI
- Background UDP peer discovery
- Manual peer fallback if broadcast discovery is unavailable
- File metadata exchange over TCP
- Chunked downloads with retries
- SHA-256 verification for chunks and final files
- Separate directories for shared files, downloaded files, temporary chunks, metadata, and logs
- Basic automated tests for chunking, hashing, metadata, and reconstruction

## Requirements

- Python 3.10+ recommended
- Tkinter available in your Python installation

## Installation

1. Clone or download this repository.
2. Open a terminal in the project folder.
3. Install dependencies:

```bash
pip install -r requirements.txt
```

## Network Assumptions

- Peers are expected to be on the same LAN.
- UDP broadcast is used for discovery by default.
- TCP is used for metadata requests and chunk transfers.
- The app attempts to detect the local LAN IP automatically.
- The app uses a configurable broadcast address.
- If broadcast discovery does not work on your network, you can add a peer manually by IP and TCP port from the UI.

Default network settings:

- UDP discovery port: `50500`
- TCP transfer port: `50600`
- Broadcast address: auto-inferred from the local IP using a `/24` assumption, or `255.255.255.255` as fallback

You can override settings with `config.json` in the project root. Example:

```json
{
  "peer_name": "MyLaptop",
  "udp_port": 50500,
  "tcp_port": 50600,
  "broadcast_address": "192.168.0.255",
  "chunk_size": 262144,
  "chunk_retry_count": 3
}
```

## How To Start A Peer

Run:

```bash
python app.py
```

The application creates these directories automatically if they do not exist:

- `shared/`
- `downloads/`
- `chunks/`
- `metadata/`
- `logs/`

## How To Share A File

1. Start the application with `python app.py`.
2. Place the file you want to share inside `shared/`.
3. Click `Refresh Shared Files` if needed.
4. Keep the application running so other peers can discover you and request chunks.

## How Another Peer Downloads It

1. Start the application on the second computer with `python app.py`.
2. Wait for the first peer to appear in `Discovered Peers`.
3. Select an available file from `Available Files`.
4. Click `Download Selected`.
5. The file is downloaded to `downloads/` after chunk verification and reconstruction.

If discovery does not work:

1. Click `Add Peer`.
2. Enter `IP:PORT` for the remote peer, for example `192.168.0.15:50600`.
3. Click `Refresh Peers`.

## Two-Computer Testing Instructions

Example:

Machine A:

1. Start `python app.py`
2. Put `test_file.txt` into `shared/`
3. Keep the application open

Machine B:

1. Start `python app.py`
2. Wait for Machine A to appear, or add it manually with `IP:PORT`
3. Select `test_file.txt`
4. Click `Download Selected`

Verify on Machine B:

1. File exists in `downloads/`
2. File size matches the source file
3. SHA-256 status shows success in the UI/log
4. File contents match the original

Recommended manual tests:

- small text file
- larger binary file
- stop the sender during transfer to verify graceful failure
- temporarily corrupt a downloaded chunk in `chunks/` during development to see hash rejection logic

## Project Structure

```text
app.py
config.py
gui.py
peer.py
discovery.py
transfer.py
chunking.py
integrity.py
tests/
shared/
downloads/
chunks/
metadata/
logs/
```

Legacy prototype scripts are still present:

- `Chunk_Uploader.py`
- `Chunk_Announcer.py`
- `Chunk_Discovery.py`
- `Chunk_Downloader.py`

They show the original prototype stages, but the supported runnable application is `app.py`.

## Protocol / Architecture Explanation

UDP discovery:

- Each peer periodically sends a JSON announcement by UDP broadcast.
- The message includes peer ID, peer name, TCP port, and summary information about shared files.
- Listening peers update a local registry of known peers and their advertised files.
- Peers that stop announcing are removed after a timeout.

TCP transfer:

- A downloader connects to the remote peer's TCP server.
- It first requests full metadata for a file.
- Then it requests chunks by chunk index.
- Each chunk is verified against the expected SHA-256.
- After all chunks are valid, the receiver reconstructs the file and verifies the final SHA-256.

Chunking:

- Files are split logically into fixed-size chunks.
- Chunk metadata contains index, byte offset, byte size, and SHA-256.
- The sender serves bytes directly from the shared file using the chunk metadata.

Why this architecture:

- UDP broadcast is simple for LAN discovery.
- TCP is reliable for file transfer.
- Separate discovery and transfer paths keep the design easy to explain in an interview.
- Background threads keep the UI responsive.

## Known Limitations

- Broadcast discovery may be blocked on some networks or OS/firewall setups.
- Automatic broadcast inference assumes a common `/24` LAN when no manual broadcast address is configured.
- The app currently performs one active download at a time from the UI.
- Chunk downloads are sequential for simplicity and explainability.
- There is no authentication or encryption.

## Troubleshooting

- If no peers appear:
  - ensure both computers are on the same LAN
  - allow Python through the firewall
  - try `Add Peer` with the remote `IP:PORT`
  - set `broadcast_address` manually in `config.json`

- If downloads fail:
  - confirm the sender still has the file in `shared/`
  - check that both machines use compatible `tcp_port` / `udp_port` settings
  - inspect `logs/app.log`

- If Tkinter does not start:
  - install a Python build that includes Tkinter

## What Was Audited In The Original Prototype

The original repository contained:

- `Chunk_Uploader.py` for slicing a selected file and serving chunks over TCP
- `Chunk_Announcer.py` for UDP broadcast announcements
- `Chunk_Discovery.py` for collecting announcements into `json_files/contentDictionary.json`
- `Chunk_Downloader.py` for requesting chunks and reconstructing files

Problems found during audit:

- hardcoded broadcast IP `10.0.31.255`
- duplicated network configuration
- blocking infinite loops
- downloader reconstruction bug that read from `sliced_files/` instead of the receiver's downloaded chunks
- no chunk integrity verification
- no single entry point
- no GUI
