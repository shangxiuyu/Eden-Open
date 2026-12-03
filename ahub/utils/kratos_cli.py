#!/usr/bin/env python3
"""
Kratos Agent CLI Bridge
Loads Kratos AgentLoop and runs a turn, streaming SSE events to stdout as JSON lines.
"""

import sys
import os
import argparse
import json

# Setup paths to kratos
KRATOS_PATH = "/path/to/user/Downloads/kratos-main"
sys.path.insert(0, os.path.join(KRATOS_PATH, "src"))
sys.path.insert(0, KRATOS_PATH)

# Change working directory so Kratos resolves relative paths (project, sessions) properly
os.chdir(KRATOS_PATH)

# Map AHub environment variables to Kratos configuration
if "AHUB_LLM_MODEL" in os.environ:
    os.environ["MODEL_ID"] = os.environ["AHUB_LLM_MODEL"]
if "AHUB_LLM_API_KEY" in os.environ:
    os.environ["API_KEY"] = os.environ["AHUB_LLM_API_KEY"]
if "AHUB_LLM_BASE_URL" in os.environ:
    # If using local minimax or other custom base url
    os.environ["API_BASE"] = os.environ["AHUB_LLM_BASE_URL"]

from data_agent.agent.loop import AgentLoop
from data_agent.session.history import load_session

def main():
    parser = argparse.ArgumentParser(description="Kratos Agent CLI Bridge")
    parser.add_argument("--session-id", default="default", help="Session ID")
    args = parser.parse_args()

    # Read query from stdin
    prompt = sys.stdin.read().strip()
    if not prompt:
        sys.exit(0)

    try:
        # Load existing session messages if available
        session_data = load_session(args.session_id)
        
        loop = AgentLoop(session_id=args.session_id)
        if session_data:
            loop.messages = session_data.get("messages", [])
            loop._last_jsonl_idx = len(session_data.get("messages", []))
            loop._last_data_file = session_data.get("data_file", "")
            loop.restore_object_context()

        # Run stream_turn generator
        final_response_content = ""
        for event in loop.stream_turn(prompt):
            evt_type = event.get("type")
            if evt_type == "text_delta":
                text = event.get("text", "")
                if text:
                    print(json.dumps({"content": text, "is_streaming": True}, ensure_ascii=False), flush=True)
            elif evt_type == "tool_call":
                name = event.get("name", "")
                args_dict = event.get("arguments", {})
                arg_str = json.dumps(args_dict, ensure_ascii=False)
                # Format a friendly tool call message in the stream
                tool_msg = f"\n\n🛠️ **[运行工具]** `{name}({arg_str})`\n"
                print(json.dumps({"content": tool_msg, "is_streaming": True}, ensure_ascii=False), flush=True)
            elif evt_type == "tool_result":
                # Print tool finish confirmation
                print(json.dumps({"content": "✅ **[工具执行完毕]**\n\n", "is_streaming": True}, ensure_ascii=False), flush=True)
            elif evt_type == "error":
                err_msg = f"\n\n❌ **[执行错误]** {event.get('message')}\n"
                print(json.dumps({"content": err_msg, "is_streaming": True}, ensure_ascii=False), flush=True)
            elif evt_type == "suspended":
                # Handle user confirmation suspension by converting to a readable question
                question = event.get("question", "")
                options = event.get("options", [])
                options_text = ""
                if options:
                    options_text = "\n" + "\n".join(f"* {opt.get('text')}" for opt in options)
                sus_msg = f"\n\n❓ **[需要确认]** {question}{options_text}\n"
                print(json.dumps({"content": sus_msg, "is_streaming": True}, ensure_ascii=False), flush=True)

        # Retrieve the final assistant message content
        if loop.messages:
            last_msg = loop.messages[-1]
            if last_msg.get("role") == "assistant":
                final_response_content = last_msg.get("content", "")

        # Send the final complete message to close stream
        print(json.dumps({"content": final_response_content, "is_streaming": False}, ensure_ascii=False), flush=True)

    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        err_out = f"⚠️ Kratos 执行出错:\n{e}\n{tb}"
        print(json.dumps({"content": err_out, "is_streaming": False}, ensure_ascii=False), flush=True)
        sys.exit(1)

if __name__ == "__main__":
    main()
