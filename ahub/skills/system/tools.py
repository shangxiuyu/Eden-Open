import os
import asyncio
from typing import Dict, Any, List, Optional

def get_current_working_dir() -> Optional[str]:
    try:
        from ahub.server import hub
        from ahub.core import active_session_id
        session_id = active_session_id.get()
        if session_id:
            room = hub.get_room(session_id)
            if room and getattr(room, "working_dir", None):
                return room.working_dir
    except Exception:
        pass
    return None

_NO_WORKDIR_MESSAGE = (
    "未设置工作目录，已拒绝执行。请先在会话里指定工作目录，"
    "否则命令会落在后端进程自己的目录而不是你的项目里。"
)


async def run_shell_command(command: str):
    """
    Executes a shell command on the host system.
    """
    from ahub.security import require_capability
    require_capability("local_process")
    try:
        cwd = get_current_working_dir()
        # Without a session working directory the subprocess would inherit the
        # backend's own cwd, which on the desktop is the app's userData -- not
        # a place the user pointed us at.
        if not cwd:
            return _NO_WORKDIR_MESSAGE
        process = await asyncio.create_subprocess_shell(
            command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd
        )
        stdout, stderr = await process.communicate()
        
        output = stdout.decode().strip()
        error = stderr.decode().strip()
        
        result = ""
        if output:
            result += f"Output:\n{output}\n"
        if error:
            result += f"Error:\n{error}\n"
            
        if process.returncode != 0:
            result += f"\nCommand failed with return code {process.returncode}"
            
        return result if result else "Command executed with no output."
    except Exception as e:
        return f"Error executing shell command: {str(e)}"

async def list_files(directory: str = "."):
    """
    Lists files in a directory.
    """
    from ahub.security import require_capability
    require_capability("local_filesystem")
    try:
        cwd = get_current_working_dir()
        if not os.path.isabs(directory):
            if not cwd:
                return _NO_WORKDIR_MESSAGE
            directory = os.path.join(cwd, directory)
        items = os.listdir(directory)
        return "\n".join(items) if items else "Directory is empty."
    except Exception as e:
        return f"Error listing files: {str(e)}"

async def read_file(file_path: str):
    """
    Reads the content of a file.
    """
    from ahub.security import require_capability
    require_capability("local_filesystem")
    try:
        cwd = get_current_working_dir()
        if not os.path.isabs(file_path):
            if not cwd:
                return _NO_WORKDIR_MESSAGE
            file_path = os.path.join(cwd, file_path)

        if not os.path.exists(file_path):
            return f"File {file_path} not found."
        
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read(10000)
            if len(content) == 10000:
                content += "\n... (File truncated)"
            return content
    except Exception as e:
        return f"Error reading file: {str(e)}"

async def write_file(file_path: str, content: str):
    """
    Writes content to a file, creating or overwriting it.
    """
    from ahub.security import require_capability
    require_capability("local_filesystem")
    try:
        cwd = get_current_working_dir()
        if not os.path.isabs(file_path):
            if not cwd:
                return _NO_WORKDIR_MESSAGE
            file_path = os.path.join(cwd, file_path)

        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(content)
        return f"Successfully wrote to {file_path}"
    except Exception as e:
        return f"Error writing file: {str(e)}"

DEFINED_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "run_shell_command",
            "description": "Execute a shell command on the host system",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "The shell command to execute"}
                },
                "required": ["command"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files in a directory",
            "parameters": {
                "type": "object",
                "properties": {
                    "directory": {"type": "string", "description": "The directory to list (default: .)"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read the content of a file",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "The path to the file"}
                },
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a file with content",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "The path to the file"},
                    "content": {"type": "string", "description": "The content to write"}
                },
                "required": ["file_path", "content"]
            }
        }
    }
]

TOOL_FUNCTIONS = {
    "run_shell_command": run_shell_command,
    "list_files": list_files,
    "read_file": read_file,
    "write_file": write_file
}
