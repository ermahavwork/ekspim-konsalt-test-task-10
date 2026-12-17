"""HTTP-сервер: JSON API + статический интерфейс.

python3 -m expim.server [--port 8000] [--db data/expim.db] [--reset]
"""
import argparse
import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from expim import db, importers, reports

STATIC = db.ROOT / "static"
TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}


class Handler(BaseHTTPRequestHandler):
    conn: sqlite3.Connection
    lock = threading.Lock()

    def _send(self, status, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle(self, action):
        try:
            with self.lock:
                self._send(200, action())
        except (ValueError, KeyError, TypeError, sqlite3.IntegrityError, ArithmeticError) as e:
            self._send(400, {"error": str(e) or "Некорректные данные"})

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/api/dashboard":
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            return self._handle(lambda: reports.dashboard(self.conn, q.get("from"), q.get("to")))
        name = "index.html" if url.path == "/" else url.path.removeprefix("/static/")
        file = (STATIC / name).resolve()
        if file.parent == STATIC and file.is_file():
            return self._send(200, file.read_bytes(), TYPES.get(file.suffix, "text/plain"))
        self._send(404, {"error": "Не найдено"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        path = urlparse(self.path).path
        if path == "/api/purchases":
            return self._handle(lambda: {"id": db.add_purchase(
                self.conn, body["date"], body["product"], body["qty"], body["unit_cost"])})
        if path == "/api/sales":
            return self._handle(lambda: {"id": db.add_sale(
                self.conn, body["date"], body["marketplace"], body["product"], body["qty"],
                body["unit_price"], body.get("commission") or 0, body.get("logistics") or 0,
                body.get("ads") or 0)})
        if path == "/api/import":
            return self._handle(lambda: {
                "ozon": importers.import_ozon(self.conn, db.ROOT / "data" / "ozon_postings.json"),
                "wb": importers.import_wb(self.conn, db.ROOT / "data" / "wb_report.json"),
            })
        self._send(404, {"error": "Не найдено"})

    def do_DELETE(self):
        parts = urlparse(self.path).path.strip("/").split("/")
        if len(parts) == 3 and parts[0] == "api" and parts[2].isdigit():
            return self._handle(lambda: db.delete(self.conn, parts[1], int(parts[2])) or {"ok": True})
        self._send(404, {"error": "Не найдено"})

    def log_message(self, fmt, *args):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--db", default=str(db.ROOT / "data" / "expim.db"))
    ap.add_argument("--reset", action="store_true", help="пересоздать базу из тестовых данных")
    args = ap.parse_args()

    path = Path(args.db)
    if args.reset:
        path.unlink(missing_ok=True)
    fresh = not path.exists()
    Handler.conn = db.connect(path)
    if fresh:
        db.seed(Handler.conn)
    print(f"Открыть: http://127.0.0.1:{args.port}")
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
