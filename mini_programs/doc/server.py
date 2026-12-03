"""Backend server for the AHub '智文 Word' mini-program."""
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
                "id": "welcome-doc",
                "title": "AHub 产品发展规划与技术白皮书.docx",
                "type": "doc",
                "updated_at": int(time.time()),
                "created_at": int(time.time()),
                "summary": "介绍 AHub 智能人机协同与办公小程序体系的技术白皮书"
            }
        ]
        with open(INDEX_PATH, "w", encoding="utf-8") as f:
            json.dump(default_docs, f, ensure_ascii=False, indent=2)

        doc_path = os.path.join(DOCS_DIR, "welcome-doc.json")
        default_doc_data = {
            "id": "welcome-doc",
            "title": "AHub 产品发展规划与技术白皮书.docx",
            "type": "doc",
            "version": 1,
            "content": """# AHub 智能人机协同白皮书

欢迎使用内置在 AHub 中的沉浸式公文与方案写作工作台！

## 一、 核心特性
1. **沉浸式 A4 排版**：还原经典纸张排版质感，支持多级标题、代码块、高亮引用与表格。
2. **本地文件秒开**：点击上方「打开本地文档」或直接拖拽 `.docx`/`.md`/`.txt` 文件进入工作台即可本地编辑。
3. **AI 智能协同**：在 AHub 聊天室中，AI 可以随时读取您当前打开的文档，帮您续写、润色、纠错或生成全文总结。

## 二、 快捷操作指南
* 点击顶部格式栏可一键插入标题与列表。
* 编写完成后，点击「导出为本地文件」即可保存至您的电脑。
""",
            "updated_at": int(time.time())
        }
        with open(doc_path, "w", encoding="utf-8") as f:
            json.dump(default_doc_data, f, ensure_ascii=False, indent=2)

    if not os.path.exists(STATE_PATH):
        with open(STATE_PATH, "w", encoding="utf-8") as f:
            json.dump({"active_doc_id": "welcome-doc", "updated_at": int(time.time())}, f)

_ensure_data_dirs()

def _get_index():
    with _LOCK:
        if os.path.exists(INDEX_PATH):
            try:
                with open(INDEX_PATH, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception: pass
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
            except Exception: pass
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
        except Exception: pass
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
                if "summary" in data: item["summary"] = data["summary"]
                found = True
                break
        if not found:
            index.insert(0, {
                "id": doc_id,
                "title": data.get("title", "未命名文档.docx"),
                "type": "doc",
                "updated_at": data["updated_at"],
                "created_at": data.get("created_at", int(time.time())),
                "summary": data.get("summary", "")
            })
        _save_index(index)
        return data

class DocHandler(BaseHTTPRequestHandler):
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
                return self._send_json(200, {"status": "ok", "service": "ahub-doc"})

            if path in ("/api/documents", "/api/docs"):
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

            if path in ("/api/documents", "/api/docs"):
                title = body.get("title") or f"新建文档-{int(time.time())%10000}.docx"
                doc_id = body.get("id") or str(uuid.uuid4())[:8]
                new_doc = {
                    "id": doc_id,
                    "title": title,
                    "type": "doc",
                    "version": 1,
                    "created_at": int(time.time()),
                    "updated_at": int(time.time()),
                    "content": body.get("content") or f"# {title}\n\n请在此处开始撰写内容...",
                    "summary": body.get("summary", "")
                }
                _save_doc(doc_id, new_doc)
                _save_ui_state({"active_doc_id": doc_id, "updated_at": int(time.time())})
                return self._send_json(201, new_doc)

            m_append = re.match(r"^/api/documents/([^/]+)/append$", path)
            if m_append:
                doc_id = m_append.group(1)
                doc = _get_doc(doc_id)
                if not doc: return self._send_json(404, {"error": "Document not found"})
                text_to_append = body.get("text", "")
                current = doc.get("content", "")
                doc["content"] = current + ("\n\n" if current else "") + text_to_append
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
        port = int(os.environ.get("PORT", "9106"))
    server = ThreadingHTTPServer(("0.0.0.0", port), DocHandler)
    print(f"[Doc Mini-Program] Running on http://0.0.0.0:{port}")
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()

if __name__ == "__main__":
    p = int(sys.argv[1]) if len(sys.argv) > 1 else None
    run(p)
