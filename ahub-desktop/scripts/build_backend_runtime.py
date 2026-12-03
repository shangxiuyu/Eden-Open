"""Build the backend executable consumed by the Electron release pipeline.

Run this with the same Python environment used for Ahub development. The script
does not install build dependencies or modify the active environment.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


DESKTOP_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = DESKTOP_DIR.parent
ENTRYPOINT = Path(__file__).with_name("desktop_backend_entry.py")
OUTPUT_DIR = DESKTOP_DIR / "backend-runtime"
BUILD_DIR = ROOT_DIR / ".build" / "desktop-backend"
DATA_SEPARATOR = ";" if sys.platform.startswith("win") else ":"
BACKEND_EXECUTABLE = "ahub-backend.exe" if sys.platform.startswith("win") else "ahub-backend"
HERMES_EXECUTABLE = "hermes.exe" if sys.platform.startswith("win") else "hermes"
PI_CLI_RELATIVE = Path("ahub/pi_runtime/node_modules/@earendil-works/pi-coding-agent/dist/cli.js")

# Mini-programs that ship inside the installer, so "install" in the store is a
# local copy and needs no published package and no network.
#
# The whitelist exists because mini_programs/ is also a developer's working tree:
# bundling the directory wholesale shipped personal mini-programs -- and the
# absolute paths recorded inside their app.json -- to every user. An app whose
# manifest names a path on the author's machine stays out for that reason, no
# matter how small it is.
#
# Only apps that are actually downloaded belong here. A hosted app's UI is served
# from its own cloud host and never touches its local files, so bundling one
# would ship megabytes the user's machine copies and then never reads.
BUNDLED_MINI_PROGRAMS = (
    "calendar",
    "doc",
    "excalidraw",
    "feedflow",
    "ipage",
    "open-connector",
    "sheet",
    "slide",
)

MINI_PROGRAM_STAGE = ROOT_DIR / ".build" / "mini-programs"


def stage_bundled_mini_programs() -> Path:
    """Copy just the whitelisted mini-programs into a staging directory.

    PyInstaller's --add-data takes a whole directory, so the filtering has to
    happen before it runs rather than in the add-data list.
    """
    source_root = ROOT_DIR / "mini_programs"
    require_path(source_root, "mini-program sources")

    shutil.rmtree(MINI_PROGRAM_STAGE, ignore_errors=True)
    MINI_PROGRAM_STAGE.mkdir(parents=True, exist_ok=True)

    missing = []
    for name in BUNDLED_MINI_PROGRAMS:
        source = source_root / name
        if not (source / "app.json").is_file():
            missing.append(name)
            continue
        shutil.copytree(
            source,
            MINI_PROGRAM_STAGE / name,
            dirs_exist_ok=True,
            # The source tree is also a live working tree, so it carries runtime
            # state that .gitignore already excludes from source: `data/` is
            # whatever the app last wrote, and `__pycache__` is bytecode compiled
            # for whichever interpreter ran it. Shipping either would seed every
            # new install with the author's leftovers. The runtime hands each
            # managed instance its own data root, so the app directory's `data/`
            # is never read anyway.
            ignore=shutil.ignore_patterns("data", "__pycache__", "*.pyc", ".DS_Store"),
        )

    if missing:
        raise SystemExit(
            "Whitelisted mini-programs are missing or incomplete under "
            f"mini_programs/: {', '.join(missing)}"
        )

    print(
        f"[build] Bundling {len(BUNDLED_MINI_PROGRAMS)} mini-programs: "
        f"{', '.join(BUNDLED_MINI_PROGRAMS)}",
        flush=True,
    )
    return MINI_PROGRAM_STAGE


BUNDLED_LIFESTYLE_SKILLS = (
    "taobao-ai",
    "dingdong-ai",
    "jd-ai",
    "meituan-ai",
    "keep-ai",
    "wechat-summary",
    "flyai",
)
LIFESTYLE_SKILL_STAGE = ROOT_DIR / ".build" / "lifestyle-skills"


def stage_bundled_lifestyle_skills() -> Path:
    """Copy whitelisted lifestyle skills into a sanitized staging directory.

    Strips ``.env``, ``data/``, symlinks, and bytecode caches so developer
    cookies/credentials never ship inside the release installer.
    """
    source_root = ROOT_DIR / ".agents" / "skills"
    require_path(source_root, "lifestyle skill sources")

    shutil.rmtree(LIFESTYLE_SKILL_STAGE, ignore_errors=True)
    LIFESTYLE_SKILL_STAGE.mkdir(parents=True, exist_ok=True)

    missing = []
    for name in BUNDLED_LIFESTYLE_SKILLS:
        source = source_root / name
        if not (source / "SKILL.md").is_file():
            missing.append(name)
            continue
        target = LIFESTYLE_SKILL_STAGE / name
        for walk_root, dirs, files in os.walk(source, followlinks=False):
            rel_root = Path(walk_root).relative_to(source)
            dirs[:] = [
                d
                for d in dirs
                if d not in ("data", "__pycache__", ".git", ".pytest_cache")
                and not (Path(walk_root) / d).is_symlink()
            ]
            (target / rel_root).mkdir(parents=True, exist_ok=True)
            for filename in files:
                if filename in (".env", ".DS_Store") or filename.endswith((".pyc", ".pyo")):
                    continue
                src_file = Path(walk_root) / filename
                if src_file.is_symlink():
                    continue
                shutil.copy2(src_file, target / rel_root / filename)

    if missing:
        raise SystemExit(
            "Whitelisted lifestyle skills are missing or incomplete under "
            f".agents/skills/: {', '.join(missing)}"
        )

    print(
        f"[build] Bundling {len(BUNDLED_LIFESTYLE_SKILLS)} lifestyle skills: "
        f"{', '.join(BUNDLED_LIFESTYLE_SKILLS)}",
        flush=True,
    )
    return LIFESTYLE_SKILL_STAGE

# Optional integrations that reach the bundle only through lazy or
# ``try``/``except ImportError`` imports, which PyInstaller's static analysis
# cannot skip. Each one drags in several hundred megabytes of tooling the
# desktop app never calls:
#
#   scipy.stats              -> torch            (scipy/_lib/_array_api.py)
#   sentry_sdk.integrations  -> langchain_core   (sentry_sdk/integrations/langchain.py)
#   mem0.memory.main         -> langchain_core   (mem0/memory/main.py)
#   trajectory_compressor    -> transformers     (trajectory_compressor.py)
#   plugins.google_meet      -> playwright
#   plugins.platforms.google_chat -> googleapiclient
#
# All of them degrade gracefully when absent -- acp.telemetry, for instance,
# falls back to ``nullcontext()`` without opentelemetry. Excluding them is a
# packaging decision only; the desktop runtime never imports them on a code
# path it actually executes.
EXCLUDED_OPTIONAL_MODULES = (
    "torch",
    "torchvision",
    "transformers",
    "tokenizers",
    "datasets",
    "cv2",
    "onnxruntime",
    "numba",
    "llvmlite",
    "playwright",
    "googleapiclient",
    "mem0",
    "langchain",
    "langchain_core",
    "langchain_classic",
    "langchain_community",
    "langchain_huggingface",
    "langchain_openai",
    "langchain_ollama",
    "langchain_text_splitters",
    "langsmith",
    "langgraph",
    "sentry_sdk",
    "gradio",
    "sklearn",
    "scipy",
    "nltk",
    # Second wave, same mechanism -- every import below is optional in its
    # owner and unreferenced by ahub/:
    #
    #   openai._extras.pandas_proxy -> pandas -> pyarrow, matplotlib
    #   alembic.testing (a test package pulled in by --collect-all) -> psycopg2
    #   bs4.builder._lxml           -> lxml
    #   pydantic.v1.version         -> Cython
    #
    # ahub/ reaches Postgres through asyncpg, and parses HTML with
    # BeautifulSoup(..., "html.parser"), so none of these are on a live path.
    "pandas",
    "pyarrow",
    "matplotlib",
    "mpl_toolkits",
    "psycopg2",
    "lxml",
    "Cython",
    "boto3",
    "botocore",
    "numpy",
    "asyncpg",
    "redis",
    "mcp.cli",
)

PI_RUNTIME_STAGE = ROOT_DIR / ".build" / "pi-runtime"
FRONTEND_DIST_STAGE = ROOT_DIR / ".build" / "frontend-dist"
BUNDLE_MINI_PROGRAMS = os.environ.get("EDEN_BUNDLE_MINI_PROGRAMS") == "1"
BUNDLE_PI_NODE_MODULES = os.environ.get("EDEN_BUNDLE_PI_NODE_MODULES") == "1"
BUNDLE_MOMENTS_BACKGROUNDS = os.environ.get("EDEN_BUNDLE_MOMENTS_BACKGROUNDS") == "1"


def stage_frontend_dist() -> Path:
    """Copy frontend/dist while dropping heavy static backgrounds served from cloud."""
    source_root = ROOT_DIR / "ahub" / "frontend" / "dist"
    require_path(source_root / "index.html", "frontend production build")

    shutil.rmtree(FRONTEND_DIST_STAGE, ignore_errors=True)
    FRONTEND_DIST_STAGE.mkdir(parents=True, exist_ok=True)
    ignore = None if BUNDLE_MOMENTS_BACKGROUNDS else shutil.ignore_patterns("moments-backgrounds", ".DS_Store")
    shutil.copytree(source_root, FRONTEND_DIST_STAGE, dirs_exist_ok=True, ignore=ignore)

    # Never ship sentinel dev versions (e.g. 9999.99.99.9999 / 0.0.0) inside a packaged build,
    # otherwise frontend_updater will reject or wipe every future OTA bundle from the cloud.
    version_file = FRONTEND_DIST_STAGE / "version.json"
    existing_version = None
    if version_file.is_file():
        try:
            existing_version = str(json.loads(version_file.read_text(encoding="utf-8")).get("version") or "").strip()
        except Exception:
            existing_version = None
    if not existing_version or existing_version in {"9999.99.99.9999", "0.0.0", "builtin", "local-dev"}:
        now = datetime.now()
        version_tag = now.strftime("%Y.%m.%d.%H%M")
        version_payload = {
            "version": version_tag,
            "build_time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "bundle_hash": "desktop-release-build",
            "changelog": f"桌面端随包内置前端 ({version_tag})",
        }
        version_file.write_text(json.dumps(version_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return FRONTEND_DIST_STAGE


def stage_bundled_pi_runtime() -> Path:
    """Copy pi_runtime scripts (~200KB); node_modules downloads on-demand from cloud by default."""
    source_root = ROOT_DIR / "ahub" / "pi_runtime"
    require_path(source_root, "pi_runtime sources")

    shutil.rmtree(PI_RUNTIME_STAGE, ignore_errors=True)
    PI_RUNTIME_STAGE.mkdir(parents=True, exist_ok=True)

    patterns = [
        "*.map",
        "*.d.ts",
        "*.md",
        "*.markdown",
        "__tests__",
        "*.test.js",
        "*.test.d.ts",
        "*.test.ts",
        ".DS_Store",
        ".git*",
        "@mistralai",
        "@aws-sdk",
        "@opentelemetry",
        "@google",
        "@smithy",
    ]
    if not BUNDLE_PI_NODE_MODULES:
        patterns.append("node_modules")

    shutil.copytree(
        source_root,
        PI_RUNTIME_STAGE,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns(*patterns),
    )
    return PI_RUNTIME_STAGE



def require_path(path: Path, description: str) -> None:
    if not path.exists():
        raise SystemExit(f"Missing {description}: {path}")


def data_mapping(source: Path, destination: str) -> str:
    return f"{source}{DATA_SEPARATOR}{destination}"


def package_source_root(module_name: str) -> Path:
    spec = importlib.util.find_spec(module_name)
    if spec is None:
        raise SystemExit(f"Missing build dependency module: {module_name}")
    if spec.submodule_search_locations:
        package_dir = Path(next(iter(spec.submodule_search_locations))).resolve()
    elif spec.origin:
        package_dir = Path(spec.origin).resolve().parent
    else:
        raise SystemExit(f"Cannot resolve build dependency module: {module_name}")
    return package_dir.parent


def hermes_tui_dist(source_root: Path) -> Path:
    """Resolve the prebuilt Hermes TUI from either a wheel or source checkout."""
    bundled_dist = source_root / "hermes_cli" / "tui_dist"
    if (bundled_dist / "entry.js").is_file():
        return bundled_dist

    checkout_dist = source_root / "ui-tui" / "dist"
    require_path(checkout_dist / "entry.js", "prebuilt Hermes TUI entry")
    return checkout_dist


def verify_bundled_hermes(executable: Path) -> None:
    # The frozen executable boots the whole bundled import graph, so a cold
    # first launch takes ~30s. Allow enough headroom for the round trip.
    # ``acp --help`` proves the ACP subcommand is wired up; Hermes 0.13 no
    # longer accepts the ``--check`` flag this probe used to pass.
    sibling_acp = executable.parent / ("hermes-acp.exe" if sys.platform.startswith("win") else "hermes-acp")
    if sibling_acp.is_file():
        acp_check = subprocess.run(
            [str(sibling_acp), "--help"],
            text=True,
            capture_output=True,
            timeout=180,
            check=False,
        )
    else:
        acp_check = subprocess.run(
            [str(executable), "acp", "--help"],
            text=True,
            capture_output=True,
            timeout=180,
            check=False,
        )
    if acp_check.returncode != 0:
        detail = (acp_check.stderr or acp_check.stdout or "unknown ACP check failure").strip()
        raise SystemExit(f"Bundled Hermes ACP self-check failed: {detail[-2000:]}")

    version_check = subprocess.run(
        [str(executable), "--version"],
        text=True,
        capture_output=True,
        timeout=180,
        check=False,
    )
    version_output = (version_check.stdout or "") + (version_check.stderr or "")
    if version_check.returncode != 0 or "OpenAI SDK: Not installed" in version_output:
        detail = version_output.strip() or "Hermes version probe failed"
        raise SystemExit(f"Bundled Hermes dependency self-check failed: {detail[-2000:]}")


def main() -> None:
    if importlib.util.find_spec("PyInstaller") is None:
        raise SystemExit(
            "PyInstaller is required to build the desktop backend. "
            "Install ahub-desktop/requirements-build.txt in the release build environment first."
        )
    if (
        importlib.util.find_spec("hermes_cli") is None
        or importlib.util.find_spec("acp_adapter") is None
        or importlib.util.find_spec("acp") is None
    ):
        raise SystemExit(
            "Hermes with ACP support is required to build the desktop backend. "
            "Install ahub-desktop/requirements-build.txt in the release build environment first."
        )

    frontend_dist = stage_frontend_dist()
    require_path(ROOT_DIR / "packaging" / "ahub.yaml", "Ahub configuration template")
    require_path(ROOT_DIR / "alembic.ini", "Alembic configuration")
    require_path(ROOT_DIR / "ahub" / "migrations", "database migrations")
    require_path(ROOT_DIR / "ahub" / "pi_runtime", "bundled Pi runtime")
    require_path(
        ROOT_DIR / "ahub" / "agent_skills" / "eden-system" / "SKILL.md",
        "bundled agent-facing skill",
    )
    require_path(
        ROOT_DIR / "ahub" / "agent_skills" / "tree" / "SKILL.md",
        "bundled Tree skill",
    )
    require_path(
        ROOT_DIR / "ahub" / "agent_skills" / "tree" / "scripts" / "tree",
        "bundled Tree CLI script",
    )
    require_path(ROOT_DIR / "ahub" / "pi_runtime" / "pi_agent.mjs", "Pi agent runtime script")
    require_path(ROOT_DIR / "ahub" / "pi_runtime" / "pi_coding_bridge.mjs", "Pi coding bridge script")
    if BUNDLE_PI_NODE_MODULES:
        require_path(ROOT_DIR / PI_CLI_RELATIVE, "installed Pi Coding Agent runtime (run npm run prepare:pi-runtime)")
    require_path(
        ROOT_DIR / "ahub" / "deepseek_harness_payload" / "eden-channel" / "src" / "bin.ts",
        "bundled DeepSeek Harness Eden Channel plugin",
    )
    mini_programs_source = stage_bundled_mini_programs() if BUNDLE_MINI_PROGRAMS else None
    lifestyle_skills_source = stage_bundled_lifestyle_skills()
    pi_runtime_source = stage_bundled_pi_runtime()
    hermes_source_root = package_source_root("hermes_cli")
    hermes_tui_source = hermes_tui_dist(hermes_source_root)

    shutil.rmtree(OUTPUT_DIR, ignore_errors=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        # A one-file executable must unpack every bundled dependency on each
        # cold start. The backend includes optional AI libraries, so use a
        # directory runtime and let the DMG installer perform that work once.
        "--onedir",
        "--name",
        "ahub-backend",
        "--distpath",
        str(OUTPUT_DIR),
        "--workpath",
        str(BUILD_DIR),
        "--specpath",
        str(BUILD_DIR),
        "--paths",
        str(ROOT_DIR),
        # Editable Hermes development installs use a PEP 660 import hook that
        # PyInstaller cannot follow during hidden-import analysis. An explicit
        # source root works for both editable installs and regular wheels.
        "--paths",
        str(hermes_source_root),
        "--add-data",
        # Ship the curated template, not the repository's ahub.yaml: that file is
        # also a developer's live config, so bundling it handed every new install
        # one developer's personal agent roster and absolute paths.
        #
        # The template lives in packaging/ rather than at the root because
        # --add-data always treats its destination as a directory and keeps the
        # source basename; the bundle needs a file literally named ahub.yaml,
        # which desktop_backend_entry seeds the user config from.
        data_mapping(ROOT_DIR / "packaging" / "ahub.yaml", "."),
        "--add-data",
        data_mapping(ROOT_DIR / "alembic.ini", "."),
        "--add-data",
        data_mapping(ROOT_DIR / "ahub" / "migrations", "ahub/migrations"),
        "--add-data",
        data_mapping(frontend_dist, "ahub/frontend/dist"),
        "--add-data",
        data_mapping(ROOT_DIR / "ahub" / "skills", "ahub/skills"),
        # The agent-facing skill (SKILL.md + references/ + eden.py) that
        # miniprogram_api installs into the user's global skill stores on
        # startup. It is not a Python package and PyInstaller's analysis only
        # picks up .py modules, so it has to be added explicitly or a fresh
        # install gets no eden-system skill at all.
        "--add-data",
        data_mapping(ROOT_DIR / "ahub" / "agent_skills", "ahub/agent_skills"),
        "--add-data",
        data_mapping(pi_runtime_source, "ahub/pi_runtime"),
        # DeepSeek Harness's Eden Channel plugin is Eden-side and absent from the
        # public Harness repository, so the one-click installer overlays it from
        # here. It must sit beside ahub/deepseek_harness_install.py, which is how
        # the installer locates it in a frozen build.
        "--add-data",
        data_mapping(
            ROOT_DIR / "ahub" / "deepseek_harness_payload",
            "ahub/deepseek_harness_payload",
        ),
        *(
            ["--add-data", data_mapping(mini_programs_source, "builtin_mini_programs")]
            if mini_programs_source is not None
            else []
        ),
        "--add-data",
        data_mapping(lifestyle_skills_source, "builtin_lifestyle_skills"),
        # Hermes chat launches a Node-based TUI. Editable source installs keep
        # its prebuilt entry outside the Python package, so map it to the wheel
        # layout that hermes_cli.main discovers at runtime.
        "--add-data",
        data_mapping(hermes_tui_source, "hermes_cli/tui_dist"),
        "--collect-submodules",
        "ahub",
        # Alembic dynamically loads its command and DDL implementations. Its
        # package metadata and templates are also needed by the frozen CLI.
        "--collect-all",
        "alembic",
        # ACP is imported lazily so PyInstaller cannot discover its protocol
        # schema and stdio transport from static imports alone.
        "--collect-all",
        "acp",
        # Hermes is exposed by a sibling executable that shares this frozen
        # runtime. Collect its CLI, ACP adapter, dynamic agent/tool modules,
        # package data, and distribution metadata into the release.
        "--collect-all",
        "hermes_cli",
        "--collect-all",
        "acp_adapter",
        "--collect-submodules",
        "agent",
        "--collect-submodules",
        "tools",
        "--collect-submodules",
        "providers",
        "--collect-submodules",
        "gateway",
        "--collect-submodules",
        "tui_gateway",
        "--collect-submodules",
        "cron",
        "--collect-submodules",
        "plugins",
        "--hidden-import",
        "run_agent",
        "--hidden-import",
        "model_tools",
        "--hidden-import",
        "toolsets",
        "--hidden-import",
        "batch_runner",
        "--hidden-import",
        "trajectory_compressor",
        "--hidden-import",
        "toolset_distributions",
        "--hidden-import",
        "hermes_bootstrap",
        "--hidden-import",
        "hermes_constants",
        "--hidden-import",
        "hermes_state",
        "--hidden-import",
        "hermes_time",
        "--hidden-import",
        "hermes_logging",
        "--hidden-import",
        "utils",
        "--recursive-copy-metadata",
        "hermes-agent",
        # Guanlan is used by Adam for web-intelligence research.
        "--collect-all",
        "guanlan",
        # SQLAlchemy imports its async SQLite DBAPI from a dialect string at
        # runtime, so PyInstaller cannot discover it from static imports.
        "--hidden-import",
        "aiosqlite",
        # HTTPX imports SOCKS support lazily when ALL_PROXY uses socks5://.
        "--hidden-import",
        "socksio",
        # passlib resolves password handlers by name at runtime.
        "--collect-submodules",
        "passlib.handlers",
        # Lifestyle MCP servers and CLI tools execute inside the bundled Python runtime.
        # Avoid `--collect-all mcp` because `mcp.cli.cli` exits the interpreter when
        # optional `typer` (`mcp[cli]`) is absent from clean release venvs.
        "--collect-submodules",
        "mcp.client",
        "--collect-submodules",
        "mcp.server",
        "--collect-submodules",
        "mcp.shared",
        "--collect-submodules",
        "mcp.types",
        "--collect-data",
        "mcp",
        "--copy-metadata",
        "mcp",
        "--hidden-import",
        "mcp",
        "--hidden-import",
        "requests",
        "--hidden-import",
        "bs4",
    ]
    for excluded in EXCLUDED_OPTIONAL_MODULES:
        command += ["--exclude-module", excluded]
    command.append(str(ENTRYPOINT))
    build_env = os.environ.copy()
    build_env.setdefault("PYINSTALLER_CONFIG_DIR", str(BUILD_DIR / "pyinstaller-config"))
    subprocess.run(command, cwd=ROOT_DIR, env=build_env, check=True)

    runtime_dir = OUTPUT_DIR / "ahub-backend"
    # `--collect-all hermes_cli` pulls in standalone CLI installer scripts
    # (install.ps1 / install.sh) that are never invoked by the desktop runtime
    # and cause false-positive Trojan alerts in macOS/Windows AV scanners.
    hermes_scripts_dir = runtime_dir / "_internal" / "hermes_cli" / "scripts"
    if hermes_scripts_dir.exists():
        shutil.rmtree(hermes_scripts_dir)

    backend_executable = runtime_dir / BACKEND_EXECUTABLE
    hermes_executable = runtime_dir / HERMES_EXECUTABLE
    require_path(backend_executable, "packaged backend executable")
    require_path(
        runtime_dir / "_internal" / "ahub" / "pi_runtime" / "pi_agent.mjs",
        "packaged Pi agent bridge",
    )
    require_path(
        runtime_dir / "_internal" / "ahub" / "pi_runtime" / "pi_coding_bridge.mjs",
        "packaged Pi coding bridge",
    )
    if BUNDLE_PI_NODE_MODULES:
        require_path(runtime_dir / "_internal" / PI_CLI_RELATIVE, "packaged Pi Coding Agent runtime")
    require_path(
        runtime_dir
        / "_internal"
        / "ahub"
        / "deepseek_harness_payload"
        / "eden-channel"
        / "src"
        / "bin.ts",
        "packaged DeepSeek Harness Eden Channel plugin",
    )
    require_path(
        runtime_dir / "_internal" / "hermes_cli" / "tui_dist" / "entry.js",
        "packaged Hermes TUI entry",
    )
    if hermes_executable.exists() or hermes_executable.is_symlink():
        hermes_executable.unlink()
    if sys.platform.startswith("win"):
        try:
            os.link(backend_executable, hermes_executable)
        except OSError:
            shutil.copy2(backend_executable, hermes_executable)
        hermes_executable.chmod(backend_executable.stat().st_mode)
    else:
        # Lightweight shim eliminates duplicating the 45-100 MB native executable.
        hermes_executable.write_text(
            f'#!/bin/sh\nexec "$(dirname "$0")/{BACKEND_EXECUTABLE}" --as-hermes "$@"\n',
            encoding="utf-8",
        )
        hermes_executable.chmod(0o755)
    verify_bundled_hermes(hermes_executable)


if __name__ == "__main__":
    main()
