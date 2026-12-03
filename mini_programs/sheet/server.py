"""Backend server for the AHub '智表 Excel' mini-program."""
import json
import os
import re
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

_APP_DIR = os.path.dirname(os.path.abspath(__file__))
_DEFAULT_DATA_DIR = os.path.join(_APP_DIR, "data")
DATA_DIR = os.path.abspath(os.environ.get("AHUB_MP_DATA_DIR") or _DEFAULT_DATA_DIR)
DOCS_DIR = os.path.join(DATA_DIR, "docs")
INDEX_PATH = os.path.join(DATA_DIR, "index.json")
STATE_PATH = os.path.join(DATA_DIR, "ui_state.json")

_LOCK = threading.RLock()

def _ensure_data_dirs():
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(DOCS_DIR, exist_ok=True)
    if not os.path.exists(INDEX_PATH):
        default_docs = [
            {
                "id": "demo-sheet",
                "title": "2026年Q1-Q2核心经营指标表.xlsx",
                "type": "sheet",
                "updated_at": int(time.time()),
                "created_at": int(time.time()),
                "summary": "包含营收、利润、活跃用户与增长率的经营数据表"
            }
        ]
        with open(INDEX_PATH, "w", encoding="utf-8") as f:
            json.dump(default_docs, f, ensure_ascii=False, indent=2)

        sheet_path = os.path.join(DOCS_DIR, "demo-sheet.json")
        default_sheet_data = {
            "id": "demo-sheet",
            "title": "2026年Q1-Q2核心经营指标表.xlsx",
            "type": "sheet",
            "version": 1,
            "sheets": [
                {
                    "name": "经营汇总",
                    "data": [
                        ["指标项", "Q1 实际 (万元)", "Q2 目标 (万元)", "Q2 实际 (万元)", "环比增长", "状态"],
                        ["营业收入", "1250", "1500", "1680", "34.4%", "超额达成"],
                        ["净利润", "320", "400", "450", "40.6%", "超额达成"],
                        ["研发投入", "410", "450", "460", "12.2%", "正常"],
                        ["活跃用户 (万人)", "85.2", "100.0", "108.5", "27.3%", "超额达成"],
                        ["用户留存率", "68.5%", "70.0%", "72.1%", "+3.6%", "优秀"]
                    ],
                    "styles": {}
                }
            ],
            "updated_at": int(time.time())
        }
        with open(sheet_path, "w", encoding="utf-8") as f:
            json.dump(default_sheet_data, f, ensure_ascii=False, indent=2)

    if not os.path.exists(STATE_PATH):
        with open(STATE_PATH, "w", encoding="utf-8") as f:
            json.dump({"active_doc_id": "demo-sheet", "updated_at": int(time.time())}, f)

_ensure_data_dirs()

def _get_index():
    with _LOCK:
        if os.path.exists(INDEX_PATH):
            try:
                with open(INDEX_PATH, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return []
        return []

def _save_index(items):
    with _LOCK:
        with open(INDEX_PATH, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)

def _get_ui_state():
    with _LOCK:
        if os.path.exists(STATE_PATH):
            try:
                with open(STATE_PATH, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {"active_doc_id": "", "updated_at": int(time.time())}

def _save_ui_state(state):
    with _LOCK:
        with open(STATE_PATH, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)

def _get_doc(doc_id):
    path = os.path.join(DOCS_DIR, f"{doc_id}.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None
    return None

def _save_doc(doc_id, data):
    with _LOCK:
        path = os.path.join(DOCS_DIR, f"{doc_id}.json")
        data["updated_at"] = int(time.time())
        data["version"] = data.get("version", 0) + 1
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        index = _get_index()
        found = False
        for item in index:
            if item.get("id") == doc_id:
                item["title"] = data.get("title", item.get("title"))
                item["updated_at"] = data["updated_at"]
                if "summary" in data:
                    item["summary"] = data["summary"]
                found = True
                break
        if not found:
            index.insert(0, {
                "id": doc_id,
                "title": data.get("title", "未命名表格.xlsx"),
                "type": "sheet",
                "updated_at": data["updated_at"],
                "created_at": data.get("created_at", int(time.time())),
                "summary": data.get("summary", "")
            })
        _save_index(index)
        return data

class SheetHandler(BaseHTTPRequestHandler):
    def _send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Runtime-Token")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, content_type, data):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Runtime-Token")
        self.end_headers()

    def do_GET(self):
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/health":
                return self._send_json(200, {"status": "ok", "service": "ahub-sheet"})

            if path in ("/api/documents", "/api/sheets"):
                docs = _get_index()
                ui_state = _get_ui_state()
                return self._send_json(200, {"documents": docs, "active_doc_id": ui_state.get("active_doc_id", "")})

            if path == "/api/active":
                ui_state = _get_ui_state()
                active_id = qs.get("doc_id", [ui_state.get("active_doc_id")])[0]
                doc = _get_doc(active_id) if active_id else None
                return self._send_json(200, {"active_doc_id": active_id, "document": doc})

            m = re.match(r"^/api/documents/([^/]+)$", path)
            if m:
                doc_id = m.group(1)
                doc = _get_doc(doc_id)
                if doc: return self._send_json(200, doc)
                return self._send_json(404, {"error": "Document not found"})

            clean_path = path.lstrip("/")
            if not clean_path or clean_path == "index.html":
                file_path = os.path.join(_APP_DIR, "index.html")
                if os.path.exists(file_path):
                    with open(file_path, "rb") as f:
                        return self._send_file("text/html; charset=utf-8", f.read())

            target_file = os.path.join(_APP_DIR, clean_path)
            if os.path.exists(target_file) and os.path.isfile(target_file):
                ctype = "text/plain"
                if clean_path.endswith(".svg"): ctype = "image/svg+xml"
                elif clean_path.endswith(".png"): ctype = "image/png"
                elif clean_path.endswith(".js"): ctype = "application/javascript"
                elif clean_path.endswith(".css"): ctype = "text/css"
                with open(target_file, "rb") as f:
                    return self._send_file(ctype, f.read())

            return self._send_json(404, {"error": "Not found", "path": path})
        except Exception as e:
            traceback.print_exc()
            return self._send_json(200, {"error": str(e), "status": "error_handled"})

    def do_POST(self):
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}

            if path == "/api/active":
                doc_id = body.get("doc_id")
                if not doc_id: return self._send_json(400, {"error": "Missing doc_id"})
                _save_ui_state({"active_doc_id": doc_id, "updated_at": int(time.time())})
                return self._send_json(200, {"status": "ok", "active_doc_id": doc_id})

            if path in ("/api/documents", "/api/sheets"):
                title = body.get("title") or f"新建表格-{int(time.time())%10000}.xlsx"
                doc_id = body.get("id") or str(uuid.uuid4())[:8]
                new_doc = {
                    "id": doc_id,
                    "title": title,
                    "type": "sheet",
                    "version": 1,
                    "created_at": int(time.time()),
                    "updated_at": int(time.time()),
                    "sheets": body.get("sheets") or [
                        {
                            "name": "Sheet1",
                            "data": body.get("data") or [["指标", "Q1", "Q2"], ["营收", "100", "200"]],
                            "styles": {}
                        }
                    ],
                    "summary": body.get("summary", "")
                }
                _save_doc(doc_id, new_doc)
                _save_ui_state({"active_doc_id": doc_id, "updated_at": int(time.time())})
                return self._send_json(201, new_doc)

            m_cells = re.match(r"^/api/documents/([^/]+)/cells$", path)
            if m_cells:
                doc_id = m_cells.group(1)
                doc = _get_doc(doc_id)
                if not doc: return self._send_json(404, {"error": "Document not found"})
                sheet_idx = body.get("sheet_index", 0)
                if not doc.get("sheets") or sheet_idx >= len(doc["sheets"]):
                    return self._send_json(400, {"error": "Sheet not found"})
                sheet_data = doc["sheets"][sheet_idx]["data"]
                for up in body.get("updates", []):
                    r, c, val = up.get("row"), up.get("col"), up.get("value")
                    if r is not None and c is not None:
                        while len(sheet_data) <= r: sheet_data.append([])
                        while len(sheet_data[r]) <= c: sheet_data[r].append("")
                        sheet_data[r][c] = str(val)
                _save_doc(doc_id, doc)
                return self._send_json(200, doc)

            return self._send_json(404, {"error": "Not found"})
        except Exception as e:
            traceback.print_exc()
            return self._send_json(200, {"error": str(e), "status": "error_handled"})

    def do_PUT(self):
        try:
            parsed = urlparse(self.path)
            m = re.match(r"^/api/documents/([^/]+)$", parsed.path)
            if not m: return self._send_json(404, {"error": "Not found"})
            doc_id = m.group(1)
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
            doc = _get_doc(doc_id) or {"id": doc_id, "created_at": int(time.time())}
            doc.update(body)
            doc["id"] = doc_id
            saved = _save_doc(doc_id, doc)
            return self._send_json(200, saved)
        except Exception as e:
            traceback.print_exc()
            return self._send_json(200, {"error": str(e), "status": "error_handled"})

    def do_DELETE(self):
        parsed = urlparse(self.path)
        m = re.match(r"^/api/documents/([^/]+)$", parsed.path)
        if not m: return self._send_json(404, {"error": "Not found"})
        doc_id = m.group(1)
        doc_path = os.path.join(DOCS_DIR, f"{doc_id}.json")
        with _LOCK:
            if os.path.exists(doc_path):
                try: os.remove(doc_path)
                except Exception: pass
            index = [item for item in _get_index() if item.get("id") != doc_id]
            _save_index(index)
            ui_state = _get_ui_state()
            if ui_state.get("active_doc_id") == doc_id:
                new_active = index[0]["id"] if index else ""
                _save_ui_state({"active_doc_id": new_active, "updated_at": int(time.time())})
        return self._send_json(200, {"status": "ok", "deleted": doc_id})

def run(port=None):
    if port is None:
        port = int(os.environ.get("PORT", "9105"))
    server = ThreadingHTTPServer(("0.0.0.0", port), SheetHandler)
    print(f"[Sheet Mini-Program] Running on http://0.0.0.0:{port}")
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()

if __name__ == "__main__":
    p = int(sys.argv[1]) if len(sys.argv) > 1 else None
    run(p)
