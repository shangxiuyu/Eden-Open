"""Backend server for the AHub '智演 PPT' mini-program."""
import json
import os
import re
import sys
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

_APP_DIR = os.path.dirname(os.path.abspath(__file__))
_DEFAULT_DATA_DIR = os.path.join(_APP_DIR, "data")
DATA_DIR = os.path.abspath(os.environ.get("AHUB_MP_DATA_DIR") or _DEFAULT_DATA_DIR)
DOCS_DIR = os.path.join(DATA_DIR, "docs")
IMAGES_DIR = os.path.join(DATA_DIR, "images")
INDEX_PATH = os.path.join(DATA_DIR, "index.json")
STATE_PATH = os.path.join(DATA_DIR, "ui_state.json")

_LOCK = threading.RLock()

def _ensure_data_dirs():
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(DOCS_DIR, exist_ok=True)
    os.makedirs(IMAGES_DIR, exist_ok=True)
    if not os.path.exists(INDEX_PATH):
        default_docs = [
            {
                "id": "welcome-ppt",
                "title": "AHub 智演 2026：无模板原生设计演示.pptx",
                "type": "ppt",
                "updated_at": int(time.time()),
                "created_at": int(time.time()),
                "summary": "包含 HTML/CSS 自由设计页、图片全景海报页与多模态混排展示"
            }
        ]
        with open(INDEX_PATH, "w", encoding="utf-8") as f:
            json.dump(default_docs, f, ensure_ascii=False, indent=2)

        ppt_path = os.path.join(DOCS_DIR, "welcome-ppt.json")
        default_ppt_data = {
            "id": "welcome-ppt",
            "title": "AHub 智演 2026：无模板原生设计演示.pptx",
            "type": "ppt",
            "version": 1,
            "slides": [
                {
                    "type": "html",
                    "title": "AHub 智演：无模板设计革命",
                    "html": """
<div style="width:100%;height:100%;display:flex;flex-direction:column;justify-content:center;align-items:flex-start;padding:80px 100px;background:radial-gradient(ellipse at 80% 20%, #1e1b4b 0%, #090d16 60%, #020617 100%);color:#ffffff;font-family:system-ui,-apple-system,sans-serif;position:relative;overflow:hidden;box-sizing:border-box;">
  <div style="position:absolute;top:-100px;right:-100px;width:500px;height:500px;background:radial-gradient(circle, rgba(99,102,241,0.25) 0%, transparent 70%);border-radius:50%;filter:blur(60px);pointer-events:none;"></div>
  <div style="display:inline-flex;align-items:center;gap:8px;padding:6px 14px;background:rgba(99,102,241,0.18);border:1px solid rgba(129,140,248,0.4);border-radius:999px;font-size:16px;color:#a5b4fc;font-weight:600;margin-bottom:28px;letter-spacing:1px;text-transform:uppercase;">
    <span>⚡ NEXT-GEN PRESENTATION</span>
  </div>
  <h1 style="font-size:64px;font-weight:800;line-height:1.15;margin:0 0 20px 0;background:linear-gradient(135deg, #ffffff 0%, #cbd5e1 50%, #94a3b8 100%);-webkit-background-clip:text;-webkit-text-fill-color:transparent;">
    代码即设计 · Code as Design
  </h1>
  <p style="font-size:24px;color:#94a3b8;line-height:1.5;max-width:850px;margin:0 0 48px 0;">
    彻底摒弃僵硬的传统内置模板。每一页幻灯片都是由 AI 自由创作的高性能 Web 画面，支持任意现代 CSS 质感与整页海报级大图。
  </p>
  <div style="display:flex;gap:20px;">
    <div style="background:rgba(255,255,255,0.06);backdrop-filter:blur(16px);border:1px solid rgba(255,255,255,0.12);padding:18px 28px;border-radius:14px;display:flex;align-items:center;gap:14px;">
      <div style="font-size:28px;">🎨</div>
      <div>
        <div style="font-size:16px;font-weight:700;color:#f8fafc;">100% 自由排版</div>
        <div style="font-size:13px;color:#64748b;">无需套用死板固定模具</div>
      </div>
    </div>
    <div style="background:rgba(255,255,255,0.06);backdrop-filter:blur(16px);border:1px solid rgba(255,255,255,0.12);padding:18px 28px;border-radius:14px;display:flex;align-items:center;gap:14px;">
      <div style="font-size:28px;">🖼️</div>
      <div>
        <div style="font-size:16px;font-weight:700;color:#f8fafc;">全幅海报与图片</div>
        <div style="font-size:13px;color:#64748b;">支持一页即一图与架构展示</div>
      </div>
    </div>
  </div>
</div>
""",
                    "css": "",
                    "notes": "开场向全场观众介绍：传统 PPT 工具强行让用户在成千上万套模板里找版式，往往削足适履。而 AHub 智演采用 Code as Design 架构，让 AI 真正按需设计每页视觉。"
                },
                {
                  "type": "image",
                  "title": "全景视觉海报：一张图即一页",
                  "imageUrl": "assets/poster-demo.svg",
                  "imageFit": "contain",
                  "notes": "当有一张清晰的高清架构图、思维导图或概念海报时，直接作为整页展示，保持视口 16:9 无损居中。"
                },
                {
                  "type": "html",
                  "title": "三维核心指标矩阵",
                  "html": """
<div style="width:100%;height:100%;display:flex;flex-direction:column;justify-content:center;padding:70px 90px;background:#0f172a;color:#f8fafc;font-family:system-ui,-apple-system,sans-serif;box-sizing:border-box;">
  <div style="margin-bottom:40px;">
    <span style="font-size:14px;color:#38bdf8;font-weight:700;letter-spacing:2px;text-transform:uppercase;">Performance & Architecture</span>
    <h2 style="font-size:46px;font-weight:800;margin:8px 0 0 0;color:#ffffff;">工业级轻量化内核指标</h2>
  </div>
  <div style="display:grid;grid-template-columns:repeat(3, 1fr);gap:24px;">
    <div style="background:rgba(30,41,59,0.7);border:1px solid #334155;border-radius:16px;padding:32px;display:flex;flex-direction:column;justify-content:space-between;">
      <div style="font-size:52px;font-weight:900;color:#38bdf8;line-height:1;">0 ms</div>
      <div>
        <div style="font-size:20px;font-weight:700;margin-bottom:8px;">脱机秒开引擎</div>
        <div style="font-size:14px;color:#94a3b8;line-height:1.5;">零打包开销，基于原生轻量沙箱即开即用。</div>
      </div>
    </div>
    <div style="background:rgba(30,41,59,0.7);border:1px solid #334155;border-radius:16px;padding:32px;display:flex;flex-direction:column;justify-content:space-between;">
      <div style="font-size:52px;font-weight:900;color:#a855f7;line-height:1;">1920</div>
      <div>
        <div style="font-size:20px;font-weight:700;margin-bottom:8px;">全屏无损等比缩放</div>
        <div style="font-size:14px;color:#94a3b8;line-height:1.5;">基于 16:9 Matrix 缩放，小窗到巨幕永不爆框。</div>
      </div>
    </div>
    <div style="background:rgba(30,41,59,0.7);border:1px solid #334155;border-radius:16px;padding:32px;display:flex;flex-direction:column;justify-content:space-between;">
      <div style="font-size:52px;font-weight:900;color:#34d399;line-height:1;">100%</div>
      <div>
        <div style="font-size:20px;font-weight:700;margin-bottom:8px;">本地隐私沉淀</div>
        <div style="font-size:14px;color:#94a3b8;line-height:1.5;">文稿数据与图片沉淀在本地，数据无忧。</div>
      </div>
    </div>
  </div>
</div>
""",
                  "css": "",
                  "notes": "重点展示三大关键性能指标：0ms 脱机启动、1920x1080 视口自动等比矩阵缩放、100% 本地隐私安全。"
                }
            ],
            "updated_at": int(time.time())
        }
        with open(ppt_path, "w", encoding="utf-8") as f:
            json.dump(default_ppt_data, f, ensure_ascii=False, indent=2)

    if not os.path.exists(STATE_PATH):
        with open(STATE_PATH, "w", encoding="utf-8") as f:
            json.dump({"active_doc_id": "welcome-ppt", "updated_at": int(time.time())}, f)

_ensure_data_dirs()

def _get_index():
    with _LOCK:
        items = []
        if os.path.exists(INDEX_PATH):
            try:
                with open(INDEX_PATH, "r", encoding="utf-8") as f:
                    items = json.load(f)
            except Exception: pass
        
        # 补齐页数与首页微缩封面元数据
        for item in items:
            if "slide_count" not in item or "cover_slide" not in item:
                d = _get_doc(item.get("id"))
                if d and "slides" in d:
                    item["slide_count"] = len(d["slides"])
                    if d["slides"]:
                        s0 = d["slides"][0]
                        item["cover_slide"] = {
                            "type": s0.get("type", "html"),
                            "title": s0.get("title", ""),
                            "imageUrl": s0.get("imageUrl", ""),
                            "imageFit": s0.get("imageFit", "contain"),
                            "html": s0.get("html", ""),
                            "css": s0.get("css", "")
                        }
        return items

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

def _escape_html(s):
    if not s: return ""
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&#039;")

def _normalize_slide(slide, index=1):
    if not isinstance(slide, dict):
        slide = {"title": f"幻灯片 {index}", "content": str(slide)}
    
    title = slide.get("title") or f"幻灯片 {index}"
    notes = slide.get("notes") or ""
    image_url = slide.get("imageUrl") or slide.get("image_url") or ""
    stype = slide.get("type")
    
    if not stype:
        stype = "image" if image_url else "html"
    
    slide["type"] = stype
    slide["title"] = title
    slide["notes"] = notes
    
    if stype == "image":
        slide["imageUrl"] = image_url
        slide["imageFit"] = slide.get("imageFit") or slide.get("image_fit") or "contain"
        return slide
        
    html = slide.get("html")
    if not html:
        content = slide.get("content") or ""
        bullets = slide.get("bullets") or []
        subtitle = slide.get("subtitle") or ""
        
        items = []
        if bullets and isinstance(bullets, list):
            items = [str(b).strip() for b in bullets if str(b).strip()]
        elif content:
            lines = [l.strip() for l in str(content).split("\n") if l.strip()]
            items = lines
            
        if not items:
            items = ["核心愿景与产品定位", "关键战略落地路径", "业务指标与成效预期"]
            
        cards_html = ""
        if len(items) == 1:
            cards_html = f"""<div style="background:rgba(255,255,255,0.04);border:1px solid rgba(255,255,255,0.08);backdrop-filter:blur(16px);border-radius:18px;padding:36px 44px;font-size:26px;line-height:1.7;color:#e2e8f0;max-width:1100px;">{_escape_html(items[0])}</div>"""
        elif len(items) <= 3:
            col_count = len(items)
            inner_cards = "".join([f"""<div style="background:rgba(255,255,255,0.04);border:1px solid rgba(255,255,255,0.08);backdrop-filter:blur(16px);border-radius:18px;padding:32px;display:flex;flex-direction:column;gap:12px;"><div style="width:36px;height:36px;border-radius:10px;background:rgba(249,115,22,0.15);color:#fb923c;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:16px;">0{i+1}</div><div style="font-size:22px;font-weight:600;color:#f8fafc;line-height:1.5;">{_escape_html(it)}</div></div>""" for i, it in enumerate(items)])
            cards_html = f"""<div style="display:grid;grid-template-columns:repeat({col_count}, 1fr);gap:24px;width:100%;max-width:1500px;">{inner_cards}</div>"""
        else:
            inner_cards = "".join([f"""<div style="background:rgba(255,255,255,0.04);border:1px solid rgba(255,255,255,0.08);backdrop-filter:blur(16px);border-radius:16px;padding:22px 26px;display:flex;align-items:flex-start;gap:16px;"><div style="min-width:32px;height:32px;border-radius:8px;background:rgba(249,115,22,0.15);color:#fb923c;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:15px;">{i+1}</div><div style="font-size:20px;font-weight:500;color:#f8fafc;line-height:1.6;">{_escape_html(it)}</div></div>""" for i, it in enumerate(items)])
            cards_html = f"""<div style="display:grid;grid-template-columns:repeat(2, 1fr);gap:20px;width:100%;max-width:1500px;">{inner_cards}</div>"""

        badge_sub = f"""<div style="display:inline-flex;align-items:center;gap:8px;padding:6px 14px;background:rgba(249,115,22,0.15);border:1px solid rgba(251,146,60,0.35);border-radius:999px;font-size:15px;color:#fb923c;font-weight:700;letter-spacing:1px;text-transform:uppercase;margin-bottom:24px;"><span>⚡ KEYNOTE 2026</span></div>"""
        sub_html = f"""<p style="font-size:24px;color:#94a3b8;margin:0 0 36px 0;max-width:950px;line-height:1.5;">{_escape_html(subtitle)}</p>""" if subtitle else """<div style="margin-bottom:24px;"></div>"""
        
        slide["html"] = f"""<div style="width:100%;height:100%;display:flex;flex-direction:column;justify-content:center;align-items:flex-start;padding:80px 110px;background:radial-gradient(ellipse at 85% 15%, #1c1917 0%, #09090b 100%);color:#f8fafc;font-family:system-ui,-apple-system,sans-serif;box-sizing:border-box;position:relative;overflow:hidden;"><div style="position:absolute;top:-150px;right:-150px;width:600px;height:600px;background:radial-gradient(circle, rgba(249,115,22,0.14) 0%, transparent 70%);border-radius:50%;pointer-events:none;"></div>{badge_sub}<h1 style="font-size:58px;font-weight:800;line-height:1.2;margin:0 0 16px 0;background:linear-gradient(135deg, #ffffff 0%, #e2e8f0 60%, #94a3b8 100%);-webkit-background-clip:text;-webkit-text-fill-color:transparent;">{_escape_html(title)}</h1>{sub_html}{cards_html}</div>"""
        
    return slide

def _save_doc(doc_id, data):
    with _LOCK:
        path = os.path.join(DOCS_DIR, f"{doc_id}.json")
        data["updated_at"] = int(time.time())
        data["version"] = data.get("version", 0) + 1
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        slides = data.get("slides", [])
        cover_slide = None
        if slides:
            s0 = slides[0]
            cover_slide = {
                "type": s0.get("type", "html"),
                "title": s0.get("title", ""),
                "imageUrl": s0.get("imageUrl", ""),
                "imageFit": s0.get("imageFit", "contain"),
                "html": s0.get("html", ""),
                "css": s0.get("css", "")
            }
        index = _get_index()
        found = False
        for item in index:
            if item.get("id") == doc_id:
                item["title"] = data.get("title", item.get("title"))
                item["updated_at"] = data["updated_at"]
                item["slide_count"] = len(slides)
                if cover_slide: item["cover_slide"] = cover_slide
                if "summary" in data: item["summary"] = data["summary"]
                found = True
                break
        if not found:
            index.insert(0, {
                "id": doc_id,
                "title": data.get("title", "未命名演示文稿.pptx"),
                "type": "ppt",
                "slide_count": len(slides),
                "cover_slide": cover_slide,
                "updated_at": data["updated_at"],
                "created_at": data.get("created_at", int(time.time())),
                "summary": data.get("summary", "")
            })
        _save_index(index)
        return data

class SlideHandler(BaseHTTPRequestHandler):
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
                return self._send_json(200, {"status": "ok", "service": "ahub-slide"})

            if path in ("/api/documents", "/api/slides"):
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

            if path.startswith("/images/"):
                img_name = os.path.basename(path[len("/images/"):])
                target = os.path.join(IMAGES_DIR, img_name)
                if os.path.exists(target) and os.path.isfile(target):
                    ctype = "image/png"
                    if target.endswith(".svg"): ctype = "image/svg+xml"
                    elif target.endswith((".jpg", ".jpeg")): ctype = "image/jpeg"
                    elif target.endswith(".webp"): ctype = "image/webp"
                    elif target.endswith(".gif"): ctype = "image/gif"
                    with open(target, "rb") as f:
                        return self._send_file(ctype, f.read())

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
                elif clean_path.endswith((".png", ".jpg", ".jpeg", ".webp")): ctype = "image/png"
                elif clean_path.endswith(".js"): ctype = "application/javascript"
                elif clean_path.endswith(".css"): ctype = "text/css"
                with open(target_file, "rb") as f:
                    return self._send_file(ctype, f.read())

            return self._send_json(404, {"error": "Not found", "path": path})
        except Exception as e:
            import traceback
            traceback.print_exc()
            return self._send_json(200, {"error": str(e), "status": "error_handled"})

    def do_POST(self):
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}

            if path == "/api/upload":
                import base64
                filename = body.get("filename") or f"img_{int(time.time()*1000)}.png"
                safe_name = os.path.basename(filename)
                data_str = body.get("data", "")
                if "," in data_str:
                    data_str = data_str.split(",", 1)[1]
                try:
                    img_bytes = base64.b64decode(data_str) if data_str else b""
                except Exception:
                    img_bytes = b""
                target_path = os.path.join(IMAGES_DIR, safe_name)
                with open(target_path, "wb") as f:
                    f.write(img_bytes)
                return self._send_json(200, {
                    "status": "ok",
                    "url": f"/images/{safe_name}",
                    "filename": safe_name
                })

            if path == "/api/active":
                doc_id = body.get("doc_id")
                if not doc_id: return self._send_json(400, {"error": "Missing doc_id"})
                _save_ui_state({"active_doc_id": doc_id, "updated_at": int(time.time())})
                return self._send_json(200, {"status": "ok", "active_doc_id": doc_id})

            if path in ("/api/documents", "/api/slides"):
                title = body.get("title") or f"新建演示文稿-{int(time.time())%10000}.pptx"
                doc_id = body.get("id") or str(uuid.uuid4())[:8]
                raw_slides = body.get("slides") or []
                if not raw_slides:
                    raw_slides = [
                        {
                            "title": title.replace(".pptx", ""),
                            "subtitle": "核心论题与发布纲要",
                            "bullets": ["愿景与市场契机", "工业级产品与技术架构", "演进路径与商业价值"],
                            "notes": "开场向大家问好，点明本次发布会的核心看点。"
                        }
                    ]
                normalized_slides = [_normalize_slide(s, idx + 1) for idx, s in enumerate(raw_slides)]
                new_doc = {
                    "id": doc_id,
                    "title": title,
                    "type": "ppt",
                    "version": 1,
                    "created_at": int(time.time()),
                    "updated_at": int(time.time()),
                    "slides": normalized_slides,
                    "summary": body.get("summary", "")
                }
                _save_doc(doc_id, new_doc)
                _save_ui_state({"active_doc_id": doc_id, "updated_at": int(time.time())})
                return self._send_json(201, new_doc)

            m_slide = re.match(r"^/api/documents/([^/]+)/slides$", path)
            if m_slide:
                doc_id = m_slide.group(1)
                if doc_id == "{doc_id}":
                    doc_id = body.get("doc_id") or _get_ui_state().get("active_doc_id")
                doc = _get_doc(doc_id)
                if not doc: return self._send_json(404, {"error": "Document not found"})
                slide = body.get("slide")
                if not slide: return self._send_json(400, {"error": "Missing slide object"})
                if "slides" not in doc: doc["slides"] = []
                doc["slides"].append(_normalize_slide(slide, len(doc["slides"]) + 1))
                _save_doc(doc_id, doc)
                _save_ui_state({"active_doc_id": doc_id, "updated_at": int(time.time())})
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
            if doc_id == "{doc_id}":
                doc_id = body.get("doc_id") or _get_ui_state().get("active_doc_id")
            doc = _get_doc(doc_id) or {"id": doc_id, "created_at": int(time.time())}
            doc.update(body)
            doc["id"] = doc_id
            if "slides" in doc and isinstance(doc["slides"], list):
                doc["slides"] = [_normalize_slide(s, idx + 1) for idx, s in enumerate(doc["slides"])]
            saved = _save_doc(doc_id, doc)
            _save_ui_state({"active_doc_id": doc_id, "updated_at": int(time.time())})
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
        port = int(os.environ.get("PORT", "9107"))
    server = ThreadingHTTPServer(("0.0.0.0", port), SlideHandler)
    print(f"[Slide Mini-Program] Running on http://0.0.0.0:{port}")
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()

if __name__ == "__main__":
    p = int(sys.argv[1]) if len(sys.argv) > 1 else None
    run(p)
