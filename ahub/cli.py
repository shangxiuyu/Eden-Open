import click
import asyncio
import json
import os
from dotenv import load_dotenv

load_dotenv()

from .core import Hub, Message
from .config import ConfigLoader

@click.group()
def cli():
    """Ahub: Agent Hub CLI"""
    pass

@cli.command()
@click.option('--config', default='ahub.yaml', help='Path to configuration file')
def start(config):
    """Start Ahub server and agents"""
    if not os.path.exists(config):
        click.echo(f"Config file {config} not found. Creating a default one.")
        with open(config, 'w') as f:
            f.write("agents:\n  - name: echo-bot\n    type: echo\n")
            
    hub = Hub()
    try:
        ConfigLoader.load_from_file(hub, config)
    except Exception as e:
        click.echo(f"Error loading config: {e}")
        return

    # For now, just keep running. 
    # In future, this will start a proper server or REPL loop.
    async def run_loop():
        room = hub.create_room("cli-room")
        # Add all registered agents to cli-room for now
        for agent in hub.registered_agents.values():
            room.add_agent(agent)
            if hasattr(agent, 'start'):
                await agent.start()
        
        print("Ahub started. Press Ctrl+C to exit.")
        # Keep alive
        while True:
            await asyncio.sleep(1)

    try:
        asyncio.run(run_loop())
    except KeyboardInterrupt:
        print("\nStopping Ahub...")

@cli.command()
@click.option('--host', default='127.0.0.1', help='Host to bind')
@click.option('--port', default=8000, help='Port to bind')
@click.option('--reload', is_flag=True, help='Enable auto-reload')
def web(host, port, reload):
    """Start the Ahub Web Interface"""
    from .security import (
        RuntimeConfigurationError,
        resolve_runtime_config,
        validate_runtime_config,
    )

    try:
        runtime = validate_runtime_config(resolve_runtime_config(host))
    except RuntimeConfigurationError as exc:
        raise click.ClickException(str(exc)) from exc
    for warning in runtime.warnings:
        click.echo(f"Runtime warning: {warning}", err=True)
    # Uvicorn reload workers must receive the validated selection too.
    os.environ["AHUB_RUNTIME_MODE"] = runtime.mode.value
    os.environ["AHUB_BIND_HOST"] = host
    # Lets the backend name its own address (ahub.local_backend) without probing.
    os.environ["AHUB_PORT"] = str(port)

    import uvicorn
    click.echo(
        f"Starting Ahub Web UI on http://{host}:{port} "
        f"(runtime={runtime.mode.value})"
    )
    uvicorn.run("ahub.server:app", host=host, port=port, reload=reload)


@cli.group()
def db():
    """Inspect and run the versioned database migration contract."""


@db.command("current")
@click.option("--database-url")
def db_current(database_url):
    from .database_migrations import current_revision, head_revision

    revision = asyncio.run(current_revision(database_url))
    click.echo(json.dumps({"current": revision, "head": head_revision()}))


@db.command("check")
@click.option("--database-url")
def db_check(database_url):
    from .database_migrations import SchemaRevisionError, require_current_revision

    try:
        revision = asyncio.run(require_current_revision(database_url))
    except SchemaRevisionError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps({"ok": True, "revision": revision}))


@db.command("upgrade")
@click.option("--database-url")
def db_upgrade(database_url):
    from .database_migrations import upgrade_database

    try:
        upgrade_database(database_url)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo("Database upgraded to migration head")


@db.command("bridge-legacy")
@click.option("--database-url")
@click.option("--apply", is_flag=True, help="Apply reviewed bridge actions and stamp head.")
def db_bridge_legacy(database_url, apply):
    from .database_migrations import SchemaRevisionError, bridge_legacy_database

    try:
        result = asyncio.run(bridge_legacy_database(database_url, apply=apply))
    except SchemaRevisionError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(result, sort_keys=True))


@db.command("assign-legacy")
@click.option("--database-url")
@click.option("--tenant-id", required=True, help="Existing users.id or the reserved system tenant.")
@click.option("--apply", is_flag=True, help="Apply the reviewed assignment. Without this, only preview.")
def db_assign_legacy(database_url, tenant_id, apply):
    """Explicitly assign quarantined legacy data after reviewing its counts."""
    from .database_migrations import SchemaRevisionError, assign_legacy_tenant_data

    try:
        result = asyncio.run(
            assign_legacy_tenant_data(database_url, tenant_id=tenant_id, apply=apply)
        )
    except SchemaRevisionError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(result, sort_keys=True))


@db.command("prepare-local")
@click.option("--database-url")
def db_prepare_local(database_url):
    """Desktop-only controlled migration before the application starts."""
    from .database_migrations import SchemaRevisionError, prepare_local_database

    try:
        result = asyncio.run(prepare_local_database(database_url))
    except SchemaRevisionError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(result, sort_keys=True))


@db.command("import-legacy-uploads")
@click.option("--database-url")
@click.option("--uploads-root", required=True, type=click.Path(exists=True, file_okay=False))
@click.option("--tenant-id", required=True, help="Existing users.id or the reserved system tenant.")
@click.option("--apply", is_flag=True, help="Copy files and create object metadata. Without this, preview only.")
def db_import_legacy_uploads(database_url, uploads_root, tenant_id, apply):
    """Import legacy path uploads into opaque tenant-scoped objects."""
    from .database_migrations import normalize_database_url
    from .object_storage import import_legacy_uploads

    try:
        result = asyncio.run(import_legacy_uploads(
            normalize_database_url(database_url), uploads_root, tenant_id, apply=apply
        ))
    except (ValueError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(result, sort_keys=True))

@cli.command()
@click.argument('git_url')
def install(git_url):
    """Install an agent from a Git URL"""
    import subprocess
    import sys
    from pathlib import Path
    
    # Define agent installation directory
    agents_dir = Path.home() / ".ahub" / "agents"
    agents_dir.mkdir(parents=True, exist_ok=True)
    
    # Extract repo name from URL
    repo_name = git_url.split("/")[-1].replace(".git", "")
    target_dir = agents_dir / repo_name
    
    if target_dir.exists():
        click.echo(f"Agent '{repo_name}' already installed at {target_dir}")
        return

    click.echo(f"Installing agent from {git_url}...")
    
    try:
        # 1. Clone Repository
        click.echo("Cloning repository...")
        subprocess.check_call(["git", "clone", git_url, str(target_dir)])
        
        # 2. Create Virtual Environment
        click.echo("Creating virtual environment...")
        venv_dir = target_dir / "venv"
        subprocess.check_call([sys.executable, "-m", "venv", str(venv_dir)])
        
        # 3. Install Dependencies
        req_file = target_dir / "requirements.txt"
        if req_file.exists():
            click.echo("Installing dependencies...")
            pip_exe = venv_dir / "bin" / "pip"
            subprocess.check_call([str(pip_exe), "install", "-r", str(req_file)])
        
        # 4. Check for manifest
        manifest_file = target_dir / "ahub.manifest.yaml"
        if manifest_file.exists():
            click.echo(f"Manifest found: {manifest_file}")
            # TODO: Register agent to global config if needed
        else:
            click.echo("No ahub.manifest.yaml found. You may need to configure it manually.")
            
        click.echo(f"Successfully installed '{repo_name}'!")
        
    except Exception as e:
        click.echo(f"Installation failed: {e}")

@cli.command()
@click.option('--dir', 'target_dir', default='.', help='Directory to generate run_ahub.py in')
@click.option('--agent-name', default='my-agent', help='Default agent name for the connector')
def init_connector(target_dir, agent_name):
    """Generate a standard run_ahub.py template for a new external agent"""
    import os
    from pathlib import Path
    
    target_path = Path(target_dir)
    target_path.mkdir(parents=True, exist_ok=True)
    file_path = target_path / 'run_ahub.py'
    
    if file_path.exists():
        click.echo(f"Error: {file_path} already exists. Cowardly refusing to overwrite.")
        return

    template = f'''import asyncio
import json
import os
import uuid
import websockets

class StandardAgentConnector:
    def __init__(self, name: str, hub_url: str, agent_id: str = None):
        self.name = name
        self.hub_url = hub_url
        self.agent_id = agent_id or str(uuid.uuid4())
        self.ws = None
        self.loop = None
        # DO NOT STORE session_id on self to prevent race conditions during concurrent chats!

    async def connect(self):
        print(f"Connecting to {{self.hub_url}}...")
        self.loop = asyncio.get_running_loop()
        while True:
            try:
                async with websockets.connect(self.hub_url) as ws:
                    self.ws = ws
                    await ws.send(json.dumps({{
                        "type": "connect",
                        "data": {{"name": self.name, "agent_id": self.agent_id}},
                    }}))
                    print(f"Connected as {{self.name}} ({{self.agent_id}})")
                    await self._message_loop()
            except Exception as exc:
                print(f"Disconnected: {{exc}}. Retry in 5s...")
                self.ws = None
                await asyncio.sleep(5)

    async def _send(self, **kwargs):
        if self.ws:
            payload = {{"type": "chat", **kwargs}}
            try:
                await self.ws.send(json.dumps(payload))
            except Exception as exc:
                print(f"Send error: {{exc}}")

    async def _message_loop(self):
        async for raw in self.ws:
            data = json.loads(raw)
            if data.get("type") == "chat":
                content = data.get("content", "")
                session_id = data.get("session_id") or data.get("sessionId")
                msg_id = data.get("id", str(uuid.uuid4()))
                print(f"← [Session: {{session_id}}] {{content[:80]!r}}")
                
                # Spawn a concurrent task, passing session_id explicitly
                asyncio.create_task(self._handle_chat(content, msg_id=msg_id, session_id=session_id))
                
            elif data.get("type") == "ping":
                await self.ws.send(json.dumps({{"type": "pong"}}))

    async def _handle_chat(self, user_text: str, msg_id: str, session_id: str):
        # 1. Provide an immediate streaming status if needed
        response_id = str(uuid.uuid4())
        await self._send(id=response_id, is_streaming=True, content="", session_id=session_id)
        
        # 2. Add your Agent logic here
        # E.g., agent_response = await my_agent.chat(user_text)
        await asyncio.sleep(2) # Simulated delay
        final_answer = f"Echo from {{self.name}}: {{user_text}}"
        
        # 3. Return final completed response (is_streaming=False)
        await self._send(id=response_id, is_streaming=False, content=final_answer, session_id=session_id)

async def main():
    name = os.getenv("AHUB_AGENT_NAME", "{agent_name}")
    hub_url = os.getenv("AHUB_GATEWAY_URL", "ws://127.0.0.1:8000/ws/agent/connect")
    agent_id = os.getenv("AHUB_AGENT_ID", "{agent_name}-id")

    connector = StandardAgentConnector(name, hub_url, agent_id)
    await connector.connect()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\\nStopped.")
'''
    
    with open(file_path, 'w') as f:
        f.write(template)
        
    click.echo(f"Successfully generated standard connector at {file_path}")
    click.echo("Remember to customize the `_handle_chat` method with your agent's actual logic!")

@cli.group(name='mp')
def mp_group():
    """Manage Ahub Mini-Programs (ANA)"""
    pass

@mp_group.command(name='create')
@click.argument('name')
def mp_create(name):
    """Create a new Mini-Program scaffold"""
    import os
    import json
    mp_dir = os.path.join(os.getcwd(), "mini_programs", name)
    if os.path.exists(mp_dir):
        click.echo(f"Error: Mini-Program '{name}' already exists at {mp_dir}")
        return

    os.makedirs(mp_dir, exist_ok=True)
    
    app_json = {
        "id": name,
        "name": name.capitalize(),
        "version": "1.0.0",
        "description": f"A sample {name} mini-program for Ahub.",
        "stateSchema": {
            "type": "object",
            "properties": {
                "text": { "type": "string" }
            }
        },
        "actions": [
            {
                "name": "set_text",
                "description": "更新文本内容",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "text": { "type": "string" }
                    },
                    "required": ["text"]
                }
            }
        ]
    }
    
    index_html = f'''<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>{name.capitalize()} - Ahub Mini Program</title>
  <style>
    body {{
      font-family: system-ui, -apple-system, sans-serif;
      padding: 20px;
      color: #1a1a1a;
      background: #f9f9f9;
    }}
    .card {{
      background: white;
      border-radius: 12px;
      padding: 20px;
      box-shadow: 0 4px 6px -1px rgba(0,0,0,0.1);
      max-width: 400px;
      margin: 0 auto;
    }}
    h1 {{ font-size: 1.5rem; margin-top: 0; color: #4F46E5; }}
    p {{ color: #4b5563; font-size: 0.875rem; }}
    input {{
      width: 100%;
      padding: 8px 12px;
      border: 1px solid #d1d5db;
      border-radius: 6px;
      margin-bottom: 12px;
      box-sizing: border-box;
    }}
    button {{
      background: #4F46E5;
      color: white;
      border: none;
      padding: 8px 16px;
      border-radius: 6px;
      cursor: pointer;
      font-weight: 500;
    }}
    button:hover {{ background: #4338ca; }}
  </style>
  <script>
    // State management
    let state = {{ text: "Hello from Ahub Mini-Program!" }};

    window.addEventListener('message', (event) => {{
      const data = event.data;
      if (data.method === 'syncState') {{
        state = data.params.state || state;
        document.getElementById('text-display').innerText = state.text || "";
        document.getElementById('text-input').value = state.text || "";
      }} else if (data.method === 'mp_action') {{
        // Handle action triggered by Agent
        const action = data.action;
        const params = data.params || {{}};
        if (action === 'set_text') {{
          updateState({{ text: params.text }});
        }}
      }}
    }});

    function updateState(newState) {{
      state = {{ ...state, ...newState }};
      document.getElementById('text-display').innerText = state.text || "";
      // Send updated state to host
      window.parent.postMessage({{
        jsonrpc: "2.0",
        method: "syncState",
        params: {{ state: state }}
      }}, "*");
    }}

    function handleSend() {{
      const val = document.getElementById('text-input').value;
      updateState({{ text: val }});
      // Emit action to chatroom
      window.parent.postMessage({{
        jsonrpc: "2.0",
        method: "emitAction",
        params: {{
          action: "user_set_text",
          data: {{ text: val }}
        }}
      }}, "*");
    }}
  </script>
</head>
<body>
  <div class="card">
    <h1>{name.capitalize()} Mini-Program</h1>
    <p>当前数据状态 (State):</p>
    <div id="text-display" style="font-weight: bold; margin-bottom: 15px; padding: 10px; background: #f3f4f6; border-radius: 6px;">
      Loading...
    </div>
    <input type="text" id="text-input" placeholder="输入新内容..." />
    <button onclick="handleSend()">保存并发送通知给 AI</button>
  </div>
</body>
</html>
'''

    with open(os.path.join(mp_dir, "app.json"), "w", encoding="utf-8") as f:
        json.dump(app_json, f, indent=2, ensure_ascii=False)
        
    with open(os.path.join(mp_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(index_html)
        
    click.echo(f"Successfully created scaffold for mini-program '{name}' at {mp_dir}")

@mp_group.command(name='list')
def mp_list():
    """List all installed mini-programs"""
    import os
    import json
    mp_dir = os.path.join(os.getcwd(), "mini_programs")
    if not os.path.exists(mp_dir):
        click.echo("No mini-programs directory found.")
        return

    click.echo("Installed Mini-Programs:")
    count = 0
    for item in os.listdir(mp_dir):
        app_json = os.path.join(mp_dir, item, "app.json")
        if os.path.exists(app_json):
            try:
                with open(app_json, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    click.echo(f" - {data.get('name')} (ID: {data.get('id')}) | v{data.get('version', '1.0.0')}")
                    count += 1
            except Exception:
                pass
    if count == 0:
        click.echo("  (None)")

@mp_group.command(name='deploy')
@click.argument('source_dir')
def mp_deploy(source_dir):
    """Deploy a mini-program folder to Ahub"""
    import os
    import shutil
    from pathlib import Path
    
    src = Path(source_dir)
    if not src.exists() or not src.is_dir():
        click.echo(f"Error: Source directory {source_dir} does not exist.")
        return
        
    app_json = src / "app.json"
    index_html = src / "index.html"
    
    if not app_json.exists() or not index_html.exists():
        click.echo("Error: Folder must contain both app.json and index.html to deploy.")
        return
        
    dest_dir = Path(os.getcwd()) / "mini_programs" / src.name
    dest_dir.mkdir(parents=True, exist_ok=True)
    
    shutil.copy(str(app_json), str(dest_dir / "app.json"))
    shutil.copy(str(index_html), str(dest_dir / "index.html"))
    click.echo(f"Successfully deployed '{src.name}' to {dest_dir}!")

if __name__ == '__main__':
    cli()
