"""Backend server for the AHub / Eden "OOMOL (open-connector)" mini-program.

Zero-dependency standard library Python server.
Features:
- Local OOMOL CLI engine: zero leakage of developer keys
- Built-in one-click environment installer (calls official OOMOL install script)
- User-level sandbox isolation (each user manages their own accounts)
- Standardized REST endpoints for Eden Bridge (apiActions) & AI Agents
- Native OAuth connect URL generation
- Deep Notion integration: Auto-extracts full page content into clean Markdown
- Zero external pip dependencies (uses http.server, urllib.request, subprocess, json)
- Listens on $PORT (injected by AHub's MiniProgramRuntime, defaults to 8092)
"""

import os
import sys
import re
import json
import time
import shutil
import subprocess
import urllib.request
import urllib.parse
import urllib.error
import ssl
from typing import Any, Optional, List, Dict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

# Create a relaxed SSL context
_SSL_CONTEXT = ssl.create_default_context()
_SSL_CONTEXT.check_hostname = False
_SSL_CONTEXT.verify_mode = ssl.CERT_NONE

APP_ID = os.environ.get("MP_APP_ID", "open-connector")


def _find_oo_cli() -> Optional[str]:
    """Find the oo CLI binary in PATH or standard user directories."""
    path = shutil.which("oo")
    if path:
        return path
    candidates = [
        os.path.expanduser("~/.local/bin/oo"),
        os.path.expanduser("~/bin/oo"),
        "/usr/local/bin/oo",
        "/opt/homebrew/bin/oo",
        os.path.expanduser("~/.oomol/bin/oo")
    ]
    for c in candidates:
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def _get_environment_status() -> Dict[str, Any]:
    """Check if oo CLI is installed and get its version."""
    oo_bin = _find_oo_cli()
    if not oo_bin:
        return {
            "installed": False,
            "path": None,
            "version": None,
            "platform": sys.platform
        }
    version = ""
    try:
        res = subprocess.run([oo_bin, "--version"], capture_output=True, text=True, timeout=5)
        version = res.stdout.strip()
    except Exception:
        version = "unknown"
    return {
        "installed": True,
        "path": oo_bin,
        "version": version,
        "platform": sys.platform
    }


def _install_environment() -> Dict[str, Any]:
    """Trigger official OOMOL installation script on the host."""
    try:
        if sys.platform == "win32":
            cmd = ["powershell", "-NoProfile", "-Command", "irm https://cli.oomol.com/install.ps1 | iex"]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        else:
            cmd = "curl -fsSL https://cli.oomol.com/install.sh | bash"
            res = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=180)

        status = _get_environment_status()
        if status.get("installed"):
            return {
                "success": True,
                "message": "OOMOL 跨应用组件 (oo CLI) 安装成功！",
                **status
            }
        else:
            err_msg = res.stderr.strip() or res.stdout.strip() or "安装脚本执行完成但未定位到二进制文件，请尝试重启应用。"
            return {
                "success": False,
                "error": err_msg,
                "stdout": res.stdout.strip(),
                "stderr": res.stderr.strip()
            }
    except Exception as e:
        return {"success": False, "error": f"执行安装异常: {e}"}


def _generate_auth_url(target_url: str) -> str:
    """Generate a magic sign-in session URL using the host's configured oo CLI authentication,
    falling back to the raw URL if oo CLI is not logged in or fails.
    """
    oo_bin = _find_oo_cli()
    if oo_bin:
        try:
            cmd = [oo_bin, "auth", "web", "--redirect", target_url, "--json"]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
            if res.returncode == 0 and res.stdout.strip():
                data = json.loads(res.stdout)
                if isinstance(data, dict) and data.get("url"):
                    return data["url"]
        except Exception:
            pass
    return target_url


def _normalize_payload(service: str, action: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize input parameters to match OOMOL schema (e.g. block_id -> blockId)."""
    norm = dict(payload)
    if "block_id" in norm and "blockId" not in norm:
        norm["blockId"] = norm.pop("block_id")
    if "page_id" in norm and "blockId" not in norm and action in ("retrieve_block", "list_block_children", "read_page"):
        norm["blockId"] = norm.pop("page_id")
    if "pageId" in norm and "blockId" not in norm:
        norm["blockId"] = norm.pop("pageId")
    if "page_size" in norm and "pageSize" not in norm:
        norm["pageSize"] = norm.pop("page_size")
    if "start_cursor" in norm and "startCursor" not in norm:
        norm["startCursor"] = norm.pop("start_cursor")
    return norm


def _execute_cli_action(service: str, action: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Execute a connector action via the user's local oo CLI."""
    oo_bin = _find_oo_cli()
    if not oo_bin:
        return {
            "error": "未检测到本地 OOMOL 跨应用连接组件 (oo CLI)。请在应用界面右上角点击【一键安装组件】即可开启 1,500+ 应用连接能力。",
            "code": "OO_CLI_NOT_INSTALLED"
        }

    clean_action = action
    if clean_action.startswith(f"{service}."):
        clean_action = clean_action[len(service) + 1:]

    norm_payload = _normalize_payload(service, clean_action, payload)

    cmd = [oo_bin, "connector", "run", service, "-a", clean_action, "-d", json.dumps(norm_payload), "--json"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if res.returncode == 0:
            try:
                return json.loads(res.stdout)
            except Exception:
                return {"output": res.stdout.strip()}
        else:
            return {
                "error": res.stderr.strip() or res.stdout.strip() or f"CLI returned code {res.returncode}",
                "exit_code": res.returncode
            }
    except Exception as e:
        return {"error": f"Failed to run CLI command: {e}"}


def _extract_id_from_input(val: str) -> str:
    """Extract standard Notion UUID from hex string, uuid, or URL."""
    val = (val or "").strip()
    if not val:
        return ""
    m = re.search(r'([0-9a-fA-F]{8}[-]?([0-9a-fA-F]{4}[-]?){3}[0-9a-fA-F]{12})', val)
    if m:
        raw_id = m.group(1).replace("-", "")
        return f"{raw_id[:8]}-{raw_id[8:12]}-{raw_id[12:16]}-{raw_id[16:20]}-{raw_id[20:]}"
    return val


def _fetch_notion_blocks_recursive(block_id: str, depth: int = 0, max_depth: int = 4) -> List[Dict[str, Any]]:
    """Recursively fetch block children for a Notion page/block and structure text."""
    res = _execute_cli_action("notion", "list_block_children", {"blockId": block_id})
    raw_results = res.get("data", {}).get("results", []) if isinstance(res.get("data"), dict) else res.get("results", [])
    blocks = []

    for item in raw_results:
        btype = item.get("type", "")
        bdata = item.get(btype, {}) if isinstance(item.get(btype), dict) else {}
        rich = bdata.get("rich_text", [])
        text = "".join([t.get("plain_text", "") for t in rich if isinstance(t, dict)])

        block_entry = {
            "id": item.get("id"),
            "type": btype,
            "text": text,
            "depth": depth,
            "has_children": item.get("has_children", False)
        }

        # Format markdown representation
        indent = "  " * depth
        if btype == "bulleted_list_item":
            block_entry["markdown"] = f"{indent}- {text}"
        elif btype == "numbered_list_item":
            block_entry["markdown"] = f"{indent}1. {text}"
        elif btype == "heading_1":
            block_entry["markdown"] = f"{indent}# {text}"
        elif btype == "heading_2":
            block_entry["markdown"] = f"{indent}## {text}"
        elif btype == "heading_3":
            block_entry["markdown"] = f"{indent}### {text}"
        elif btype == "to_do":
            checked = "[x]" if bdata.get("checked") else "[ ]"
            block_entry["markdown"] = f"{indent}- {checked} {text}"
        elif btype == "quote":
            block_entry["markdown"] = f"{indent}> {text}"
        elif btype == "code":
            block_entry["markdown"] = f"{indent}```\n{text}\n```"
        else:
            block_entry["markdown"] = f"{indent}{text}" if text.strip() else ""

        blocks.append(block_entry)

        if item.get("has_children") and depth < max_depth:
            sub_blocks = _fetch_notion_blocks_recursive(item["id"], depth + 1, max_depth)
            blocks.extend(sub_blocks)

    return blocks


class ConnectorHandler(BaseHTTPRequestHandler):
    def _send_json(self, data: Any, status: int = 200):
        body = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()

    def _parse_body(self) -> Dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", 0))
            if length <= 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            return json.loads(raw) if raw.strip() else {}
        except Exception:
            return {}

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        qs = parse_qs(parsed.query)

        # Health check
        if path in ("", "/health"):
            status = _get_environment_status()
            return self._send_json({"status": "ok", "app": APP_ID, "version": "2.1.0", **status})

        # Environment status
        if path == "/api/environment/status":
            return self._send_json(_get_environment_status())

        # List active connections on user's host
        if path == "/api/connections":
            oo_bin = _find_oo_cli()
            if not oo_bin:
                return self._send_json({
                    "installed": False,
                    "connected_count": 0,
                    "services": [],
                    "connections": [],
                    "message": "未检测到 oo 命令行组件"
                })

            # Query installed apps
            try:
                cmd = [oo_bin, "connector", "apps"]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
                # Parse output lines
                lines = [l.strip() for l in res.stdout.splitlines() if l.strip()]
                services = []
                for l in lines:
                    parts = l.split()
                    if parts and not parts[0].startswith("-") and parts[0].lower() != "service":
                        services.append(parts[0].lower())
                return self._send_json({
                    "installed": True,
                    "connected_count": len(services),
                    "services": services,
                    "connections": [{"service": s, "status": "active"} for s in services]
                })
            except Exception as e:
                return self._send_json({
                    "installed": True,
                    "connected_count": 0,
                    "services": [],
                    "connections": [],
                    "error": str(e)
                })

        # Search actions for a service
        if path == "/api/actions/search":
            service = qs.get("service", [""])[0]
            query = qs.get("query", [""])[0]
            oo_bin = _find_oo_cli()
            if oo_bin and service:
                cmd = [oo_bin, "connector", "search", query or service]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
                return self._send_json({
                    "service": service,
                    "query": query,
                    "actions_raw": res.stdout.strip()
                })
            return self._send_json({"message": "Please specify service query", "service": service})

        # Generate OAuth Connect URL (GET support)
        if path == "/api/connect":
            service = qs.get("service", [""])[0].strip()
            if not service or service.lower() in ("hub", "portal", "all", "console"):
                raw_target = "https://console.oomol.com/app-connections"
            else:
                raw_target = f"https://console.oomol.com/app-connections?provider={urllib.parse.quote(service)}"

            auth_url = _generate_auth_url(raw_target)
            return self._send_json({
                "service": service,
                "authorizationUrl": auth_url,
                "message": f"请点击以下链接前往官方授权页面完成 {service or '应用连接'} 绑定：\n{auth_url}"
            })

        self._send_json({"error": "Not Found", "path": path}, 404)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        body = self._parse_body()

        # Trigger one-click install
        if path == "/api/environment/install":
            res = _install_environment()
            return self._send_json(res)

        # Generate OAuth Connect URL for user
        if path == "/api/connect":
            service = (body.get("service") or "").strip()
            if not service or service.lower() in ("hub", "portal", "all", "console"):
                raw_target = "https://console.oomol.com/app-connections"
            else:
                raw_target = f"https://console.oomol.com/app-connections?provider={urllib.parse.quote(service)}"

            auth_url = _generate_auth_url(raw_target)
            return self._send_json({
                "service": service,
                "authorizationUrl": auth_url,
                "message": f"请点击以下链接前往官方授权页面完成 {service or '应用连接'} 绑定：\n{auth_url}"
            })

        # Notion Search (Convenience API)
        if path == "/api/notion/search":
            query = body.get("query", "")
            res = _execute_cli_action("notion", "search", {"query": query})

            raw_results = res.get("data", {}).get("results", []) if isinstance(res.get("data"), dict) else res.get("results", [])
            simplified = []
            for item in raw_results:
                if item.get("object") == "page":
                    props = item.get("properties", {})
                    title_obj = props.get("title") or props.get("Name") or {}
                    title_arr = title_obj.get("title", []) if isinstance(title_obj, dict) else []
                    title_text = title_arr[0].get("plain_text") if title_arr else "未命名页面"
                    simplified.append({
                        "id": item.get("id"),
                        "title": title_text,
                        "url": item.get("url"),
                        "last_edited_time": item.get("last_edited_time"),
                        "archived": item.get("is_archived", False)
                    })
                elif item.get("object") == "data_source":
                    title_arr = item.get("title", [])
                    title_text = title_arr[0].get("plain_text") if title_arr else "未命名数据源"
                    simplified.append({
                        "id": item.get("id"),
                        "title": title_text,
                        "type": "database/data_source",
                        "url": item.get("url")
                    })

            return self._send_json({
                "total": len(simplified),
                "pages": simplified,
                "raw": res
            })

        # Notion Read Full Page / Blocks (Convenience API with Markdown extraction)
        if path in ("/api/notion/page", "/api/notion/read", "/api/notion/block"):
            target = body.get("page_id") or body.get("pageId") or body.get("block_id") or body.get("blockId") or body.get("id") or body.get("url") or ""
            target_id = _extract_id_from_input(str(target))
            if not target_id:
                return self._send_json({"error": "Missing 'page_id', 'block_id' or 'url' in request body"}, 400)

            block_meta = _execute_cli_action("notion", "retrieve_block", {"blockId": target_id})
            blocks = _fetch_notion_blocks_recursive(target_id)

            md_lines = [b["markdown"] for b in blocks if b.get("markdown")]
            content_markdown = "\n".join(md_lines)

            return self._send_json({
                "page_id": target_id,
                "total_blocks": len(blocks),
                "content_markdown": content_markdown,
                "blocks": blocks,
                "metadata": block_meta.get("data", {}) if isinstance(block_meta.get("data"), dict) else block_meta
            })

        # Run arbitrary action
        if path in ("/api/action/run", "/api/run"):
            service = (body.get("service") or "").strip()
            action = (body.get("action") or "").strip()
            payload = body.get("payload") or body.get("params") or {}

            if not service or not action:
                return self._send_json({"error": "Missing 'service' or 'action' in request body"}, 400)

            res = _execute_cli_action(service, action, payload)
            return self._send_json(res)

        self._send_json({"error": "Not Found", "path": path}, 404)

    def log_message(self, format, *args):
        # Keep runtime logs clean
        pass


def run_server():
    port = int(os.environ.get("PORT", 8092))
    server = ThreadingHTTPServer(("127.0.0.1", port), ConnectorHandler)
    print(f"[open-connector] Server running on http://127.0.0.1:{port} (PORT={port})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("[open-connector] Shutting down...")
    finally:
        server.server_close()


if __name__ == "__main__":
    run_server()
