from __future__ import annotations

import logging
import queue
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from peer import AvailableFile, PeerNode


def configure_logging(logs_dir: str) -> None:
    logging.basicConfig(
        filename=f"{logs_dir}/app.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )


class AppGUI:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("P2P File Share")
        self.root.geometry("980x700")

        self.events: queue.Queue = queue.Queue()
        self.peer_node = PeerNode(self.events)
        configure_logging(str(self.peer_node.config.logs_path))

        self.available_files: list[AvailableFile] = []

        self.status_text = tk.StringVar(value="Starting...")
        self.transfer_text = tk.StringVar(value="Idle")
        self.progress_value = tk.IntVar(value=0)

        self._build_layout()
        self._populate_runtime_info()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.peer_node.start()
        self.root.after(300, self._process_events)

    def _build_layout(self) -> None:
        root = self.root
        root.columnconfigure(0, weight=1)
        root.rowconfigure(2, weight=1)

        header = ttk.Label(root, text="P2P File Share", font=("Segoe UI", 18, "bold"))
        header.grid(row=0, column=0, padx=16, pady=(16, 8), sticky="w")

        info_frame = ttk.LabelFrame(root, text="My Peer")
        info_frame.grid(row=1, column=0, padx=16, pady=8, sticky="ew")
        for column in range(4):
            info_frame.columnconfigure(column, weight=1)

        self.info_labels: dict[str, ttk.Label] = {}
        labels = [
            ("Peer Name", "peer_name"),
            ("Peer ID", "peer_id"),
            ("Local IP", "local_ip"),
            ("TCP Port", "tcp_port"),
            ("UDP Port", "udp_port"),
            ("Broadcast", "broadcast_address"),
            ("Downloads", "downloads_path"),
        ]
        for index, (title, key) in enumerate(labels):
            ttk.Label(info_frame, text=f"{title}:").grid(row=index // 2, column=(index % 2) * 2, padx=8, pady=4, sticky="w")
            label = ttk.Label(info_frame, text="-")
            label.grid(row=index // 2, column=(index % 2) * 2 + 1, padx=8, pady=4, sticky="w")
            self.info_labels[key] = label

        content = ttk.Frame(root)
        content.grid(row=2, column=0, padx=16, pady=8, sticky="nsew")
        content.columnconfigure(0, weight=1)
        content.columnconfigure(1, weight=1)
        content.rowconfigure(0, weight=1)
        content.rowconfigure(1, weight=1)

        peers_frame = ttk.LabelFrame(content, text="Discovered Peers")
        peers_frame.grid(row=0, column=0, padx=(0, 8), pady=(0, 8), sticky="nsew")
        peers_frame.columnconfigure(0, weight=1)
        peers_frame.rowconfigure(0, weight=1)
        self.peers_tree = ttk.Treeview(peers_frame, columns=("name", "ip", "port", "source"), show="headings", height=8)
        for column, title, width in (
            ("name", "Peer", 180),
            ("ip", "IP", 150),
            ("port", "TCP Port", 90),
            ("source", "Source", 90),
        ):
            self.peers_tree.heading(column, text=title)
            self.peers_tree.column(column, width=width, anchor="w")
        self.peers_tree.grid(row=0, column=0, sticky="nsew")

        shared_frame = ttk.LabelFrame(content, text="My Shared Files")
        shared_frame.grid(row=0, column=1, padx=(8, 0), pady=(0, 8), sticky="nsew")
        shared_frame.columnconfigure(0, weight=1)
        shared_frame.rowconfigure(0, weight=1)
        self.shared_tree = ttk.Treeview(shared_frame, columns=("name", "size", "chunks"), show="headings", height=8)
        for column, title, width in (
            ("name", "Name", 220),
            ("size", "Size", 100),
            ("chunks", "Chunks", 80),
        ):
            self.shared_tree.heading(column, text=title)
            self.shared_tree.column(column, width=width, anchor="w")
        self.shared_tree.grid(row=0, column=0, sticky="nsew")

        available_frame = ttk.LabelFrame(content, text="Available Files")
        available_frame.grid(row=1, column=0, columnspan=2, sticky="nsew")
        available_frame.columnconfigure(0, weight=1)
        available_frame.rowconfigure(0, weight=1)
        self.available_tree = ttk.Treeview(
            available_frame,
            columns=("name", "size", "owner", "ip", "chunks"),
            show="headings",
            height=12,
        )
        for column, title, width in (
            ("name", "Name", 260),
            ("size", "Size", 100),
            ("owner", "Peer", 180),
            ("ip", "IP", 140),
            ("chunks", "Chunks", 70),
        ):
            self.available_tree.heading(column, text=title)
            self.available_tree.column(column, width=width, anchor="w")
        self.available_tree.grid(row=0, column=0, sticky="nsew")

        controls = ttk.Frame(root)
        controls.grid(row=3, column=0, padx=16, pady=8, sticky="ew")
        for column in range(5):
            controls.columnconfigure(column, weight=1)

        ttk.Button(controls, text="Refresh Shared Files", command=self.peer_node.refresh_shared_files).grid(row=0, column=0, padx=4, pady=4, sticky="ew")
        ttk.Button(controls, text="Refresh Peers", command=self.peer_node.refresh_manual_peers).grid(row=0, column=1, padx=4, pady=4, sticky="ew")
        ttk.Button(controls, text="Add Peer", command=self._add_peer).grid(row=0, column=2, padx=4, pady=4, sticky="ew")
        ttk.Button(controls, text="Download Selected", command=self._download_selected).grid(row=0, column=3, padx=4, pady=4, sticky="ew")

        transfer_frame = ttk.LabelFrame(root, text="Transfer")
        transfer_frame.grid(row=4, column=0, padx=16, pady=8, sticky="ew")
        transfer_frame.columnconfigure(0, weight=1)
        ttk.Label(transfer_frame, textvariable=self.transfer_text).grid(row=0, column=0, padx=8, pady=(8, 4), sticky="w")
        ttk.Progressbar(transfer_frame, variable=self.progress_value, maximum=100).grid(row=1, column=0, padx=8, pady=(4, 8), sticky="ew")

        footer = ttk.Label(root, textvariable=self.status_text)
        footer.grid(row=5, column=0, padx=16, pady=(0, 16), sticky="ew")

    def _populate_runtime_info(self) -> None:
        info = self.peer_node.get_runtime_info()
        for key, label in self.info_labels.items():
            label.configure(text=str(info.get(key, "-")))

    def _process_events(self) -> None:
        while True:
            try:
                event_name, payload = self.events.get_nowait()
            except queue.Empty:
                break

            if event_name == "status":
                self.status_text.set(payload)
            elif event_name == "shared_files":
                self._render_shared_files(payload)
            elif event_name == "peers":
                self._render_peers(payload)
            elif event_name == "available_files":
                self._render_available_files(payload)
            elif event_name == "progress":
                self._render_progress(payload)

        self.root.after(300, self._process_events)

    def _render_peers(self, peers) -> None:
        self.peers_tree.delete(*self.peers_tree.get_children())
        for peer in peers:
            self.peers_tree.insert("", "end", values=(peer.peer_name, peer.ip_address, peer.tcp_port, peer.source))

    def _render_shared_files(self, shared_files) -> None:
        self.shared_tree.delete(*self.shared_tree.get_children())
        for metadata in shared_files:
            self.shared_tree.insert("", "end", values=(metadata.name, _format_size(metadata.size), metadata.chunk_count))

    def _render_available_files(self, available_files: list[AvailableFile]) -> None:
        self.available_files = available_files
        self.available_tree.delete(*self.available_tree.get_children())
        for index, file in enumerate(available_files):
            self.available_tree.insert(
                "",
                "end",
                iid=str(index),
                values=(file.name, _format_size(file.size), file.owner_name, file.owner_ip, file.chunk_count),
            )

    def _render_progress(self, progress: dict) -> None:
        total = max(progress.get("total", 1), 1)
        completed = progress.get("completed", 0)
        percent = int((completed / total) * 100)
        self.progress_value.set(percent)
        self.transfer_text.set(progress.get("status", "Idle"))

    def _add_peer(self) -> None:
        endpoint = simpledialog.askstring("Add Peer", "Enter peer as IP:PORT", parent=self.root)
        if not endpoint:
            return
        try:
            self.peer_node.add_manual_peer(endpoint)
        except Exception as exc:
            messagebox.showerror("Invalid Peer", str(exc), parent=self.root)

    def _download_selected(self) -> None:
        selection = self.available_tree.selection()
        if not selection:
            messagebox.showinfo("Select File", "Select a file to download.", parent=self.root)
            return
        file = self.available_files[int(selection[0])]
        self.progress_value.set(0)
        self.transfer_text.set(f"Starting download: {file.name}")
        self.peer_node.download_file(file)

    def _on_close(self) -> None:
        self.peer_node.stop()
        self.root.destroy()


def _format_size(size: int) -> str:
    units = ["B", "KB", "MB", "GB"]
    value = float(size)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} {unit}"
        value /= 1024
    return f"{size} B"


def launch_app() -> None:
    root = tk.Tk()
    style = ttk.Style(root)
    if "vista" in style.theme_names():
        style.theme_use("vista")
    AppGUI(root)
    root.mainloop()
