"""Lightweight local TCP inference server for BazaarAdvisor."""
from __future__ import annotations

import argparse
import json
import socket
import threading
import time
from pathlib import Path
from typing import Any

from model_registry import ModelRegistry
from protocol import PROTOCOL_VERSION, recv_msg, send_msg


class AdvisorServer:
    def __init__(self, host: str, port: int, vocab_dir: Path, models_dir: Path) -> None:
        self.host = host
        self.port = port
        self.vocab_dir = vocab_dir
        self.models_dir = models_dir

        vocab_path = vocab_dir / "vocab.json"
        catalog_path = vocab_dir / "catalog.json"
        self.vocab = json.loads(vocab_path.read_text(encoding="utf-8")) if vocab_path.exists() else {}
        self.catalog = json.loads(catalog_path.read_text(encoding="utf-8")) if catalog_path.exists() else {}
        self.registry = ModelRegistry(models_dir, self.catalog, self.vocab)

        self._sock: socket.socket | None = None
        self._stop = threading.Event()
        self._clients_lock = threading.Lock()
        self._clients: set[socket.socket] = set()

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any]:
        op = req.get("op")
        if op == "ping":
            return {"ok": True, "op": "ping"}
        if op == "hello":
            hero = str(req.get("hero") or "")
            active = self.registry.select("auto", hero)
            return {
                "ok": True,
                "protocol_version": PROTOCOL_VERSION,
                "vocab_hash": self.vocab.get("vocab_hash", ""),
                "catalog_hash": self.catalog.get("catalog_hash", ""),
                "active_model": active,
                "available_models": self.registry.refresh(),
            }
        if op == "select_model":
            spec = str(req.get("model") or "auto")
            hero = str(req.get("hero") or "")
            active = self.registry.select(spec, hero)
            return {
                "ok": True,
                "active_model": active,
                "available_models": self.registry.refresh(),
            }
        if op == "infer":
            t0 = time.perf_counter()
            frame = req.get("frame")
            if not isinstance(frame, dict):
                return {"ok": False, "error": "missing or invalid 'frame' object"}
            lang = str(req.get("lang") or "en")
            out = self.registry.infer(frame, lang=lang)
            out["ok"] = True
            out["latency_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
            return out
        return {"ok": False, "error": f"unknown op: {op!r}"}

    def _serve_client(self, conn: socket.socket) -> None:
        with self._clients_lock:
            self._clients.add(conn)
        try:
            with conn:
                while not self._stop.is_set():
                    fatal_framing_error = False
                    try:
                        req = recv_msg(conn)
                        if req is None:
                            break
                        resp = self.handle_request(req)
                    except ValueError as exc:
                        fatal_framing_error = True
                        resp = {"ok": False, "error": str(exc)}
                    except Exception as exc:
                        resp = {"ok": False, "error": str(exc)}
                    try:
                        send_msg(conn, resp)
                    except OSError:
                        break
                    if fatal_framing_error:
                        break
        finally:
            with self._clients_lock:
                self._clients.discard(conn)

    def start(self) -> int:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((self.host, self.port))
        s.listen(8)
        s.settimeout(0.5)
        self._sock = s
        bound_port = int(s.getsockname()[1])
        return bound_port

    def serve_forever(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            t = threading.Thread(target=self._serve_client, args=(conn,), daemon=True)
            t.start()

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        with self._clients_lock:
            clients = list(self._clients)
        for conn in clients:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                conn.close()
            except OSError:
                pass


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="BazaarAdvisor local TCP inference server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=47900)
    parser.add_argument("--vocab-dir", default=str(root / "vocab"))
    parser.add_argument("--models-dir", default=str(root / "models"))
    args = parser.parse_args()

    srv = AdvisorServer(args.host, args.port, Path(args.vocab_dir), Path(args.models_dir))
    port = srv.start()
    print(f"listening on tcp://{args.host}:{port} (vocab_hash={srv.vocab.get('vocab_hash', 'none')})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.stop()


if __name__ == "__main__":
    main()
