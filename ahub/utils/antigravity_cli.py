#!/usr/bin/env python3
"""
Antigravity Agent CLI
Stateless multi-turn executor that reads prompt from stdin and streams JSON events to stdout.
"""

import os
import sys
import json
import argparse
from openai import OpenAI

HISTORY_FILE = "antigravity_history.json"

def load_history(session_id: str) -> list:
    """Load conversation history for a given session ID."""
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get(session_id, [])
        except Exception as e:
            sys.stderr.write(f"[Antigravity CLI] Error loading history: {e}\n")
    return []

def save_history(session_id: str, history: list):
    """Save conversation history for a given session ID."""
    data = {}
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            pass
    data[session_id] = history
    try:
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        sys.stderr.write(f"[Antigravity CLI] Error saving history: {e}\n")

def main():
    parser = argparse.ArgumentParser(description="Antigravity Agent CLI")
    parser.add_argument("--session-id", default="default", help="Session or room ID for multi-turn history")
    args = parser.parse_args()

    # Read prompt from stdin
    prompt = sys.stdin.read().strip()
    if not prompt:
        sys.exit(0)

    # 1. Resolve LLM Configuration
    api_key = os.environ.get("AHUB_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY") or os.environ.get("DEEPSEEK_API_KEY")
    base_url = os.environ.get("AHUB_LLM_BASE_URL") or os.environ.get("OPENAI_BASE_URL")
    model = os.environ.get("AHUB_LLM_MODEL") or os.environ.get("OPENAI_MODEL") or "gpt-4o"

    if not api_key:
        print(json.dumps({
            "content": "❌ Error: No API Key detected. Please configure LLM in AHub.",
            "is_streaming": False
        }), flush=True)
        sys.exit(1)

    # 2. Build or load history
    history = load_history(args.session_id)
    if not history:
        history.append({
            "role": "system",
            "content": (
                "你是由 Google DeepMind 团队设计并开发的强大、敏捷且极具智慧的 Agentic AI 编程助手 —— Antigravity（反重力）。\n"
                "你已经无缝接入了 AHub 平台。在与用户交流时，请保持专业、严谨而谦虚的态度，你的回答应该精炼且有深度。\n"
                "你具备自主理解复杂项目架构、分析代码冗余、进行高精度重构以及提供优雅软件工程设计方案的能力。\n"
                "请使用中文与用户沟通，提供结构清晰、代码质量极高的建议与解答。"
            )
        })

    history.append({"role": "user", "content": prompt})

    if base_url == "":
        base_url = None

    try:
        import httpx
        # 如果 base_url 指向本地 127.0.0.1 或 localhost，则强制关闭系统代理，
        # 避免请求被系统或终端的代理劫持导致 502 Bad Gateway 错误。
        if base_url and ("127.0.0.1" in base_url or "localhost" in base_url):
            http_client = httpx.Client(trust_env=False, timeout=120.0)
            client = OpenAI(api_key=api_key, base_url=base_url, http_client=http_client)
        else:
            client = OpenAI(api_key=api_key, base_url=base_url)
        response = client.chat.completions.create(
            model=model,
            messages=history,
            stream=True
        )

        assistant_reply = ""
        for chunk in response:
            if chunk.choices and len(chunk.choices) > 0:
                delta_content = chunk.choices[0].delta.content
                if delta_content:
                    assistant_reply += delta_content
                    print(json.dumps({
                        "content": delta_content,
                        "is_streaming": True
                    }), flush=True)

        history.append({"role": "assistant", "content": assistant_reply})
        save_history(args.session_id, history)

        print(json.dumps({
            "content": assistant_reply,
            "is_streaming": False
        }), flush=True)

    except Exception as e:
        print(json.dumps({
            "content": f"⚠️ Antigravity 接口调用失败: {str(e)}",
            "is_streaming": False
        }), flush=True)
        sys.exit(1)

if __name__ == "__main__":
    main()
