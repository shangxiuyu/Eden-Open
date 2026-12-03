"""Backend for the AHub "Excalidraw 白板" mini-program.

Multiple independent named boards (elements + appState each). Storage is
two-tier so editing one board never touches another's data:
  - data/index.json          lightweight metadata for ALL boards (id, title,
                              elementCount, timestamps, on-disk filename) --
                              loaded once at startup, kept in memory, used to
                              answer list_boards without touching any board's
                              content.
  - data/boards/<slug>-<id>.json   one board's full content (elements +
                              appState), read lazily on first access and
                              cached; only this one file is rewritten when
                              that board changes.

The filename embeds a human-readable slug of the board's title (e.g.
"架构图A-1133ed4444.json") purely so `data/boards/` is browsable at a glance;
`board_id` -- the opaque id used in every API call, URL, and by the AI -- is
never derived from it and never changes, so this is a pure storage-layer
convenience, invisible to callers.

AI agents drive a board via apiActions (list/create/get/set/add/clear/
delete); the open front-end polls GET /api/scene?board_id=<id> for whichever
board it currently has selected and applies any version newer than the one it
last saw or pushed itself, so both the AI and the human can draw on that
board without stepping on each other's cursor/selection state.

Dependency-free (stdlib only), mirrors neon-music's style. Listens on $PORT
(injected by AHub's MiniProgramRuntime); reached from the front-end via the
reverse proxy at /mp-api/<app_id>/* and (for AI) via apiActions.
"""
import base64
import json
import os
import re
import hmac
import shutil
import threading
import time
import uuid
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

_APP_DIR = os.path.dirname(os.path.abspath(__file__))
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)
try:
    from exporter import export_board_to_svg_file
    from icons import get_icon_svg, list_icons
    from illustrations import get_illustration_svg, list_illustrations
    from layout import auto_layout_elements, compile_diagram, lint_scene_layout
except ImportError:
    from mini_programs.excalidraw.exporter import export_board_to_svg_file
    from mini_programs.excalidraw.icons import get_icon_svg, list_icons
    from mini_programs.excalidraw.illustrations import get_illustration_svg, list_illustrations
    from mini_programs.excalidraw.layout import auto_layout_elements, compile_diagram, lint_scene_layout

_APP_DIR = os.path.dirname(os.path.abspath(__file__))
_DEFAULT_DATA_DIR = os.path.join(_APP_DIR, "data")
# AHub injects a stable per-app data root for managed instances. Keeping
# persistence outside the deployable app directory prevents a source checkout,
# a copied desktop app, and a stale manually-started process from sharing an
# ambiguous relative data path.
DATA_DIR = os.path.abspath(os.environ.get("AHUB_MP_DATA_DIR") or _DEFAULT_DATA_DIR)
LEGACY_DATA_DIR = os.path.abspath(
    os.environ.get("AHUB_MP_LEGACY_DATA_DIR") or _DEFAULT_DATA_DIR
)
INDEX_PATH = os.path.join(DATA_DIR, "index.json")
UI_STATE_PATH = os.path.join(DATA_DIR, "ui_state.json")
BOARDS_DIR = os.path.join(DATA_DIR, "boards")
EXPORTS_DIR = os.path.join(DATA_DIR, "exports")
WIDGETS_DIR = os.path.join(DATA_DIR, "widgets")
LEGACY_BOARDS_PATH = os.path.join(DATA_DIR, "boards.json")  # pre-refactor single-file format
RUNTIME_TOKEN = os.environ.get("AHUB_MP_RUNTIME_TOKEN", "")

_LOCK = threading.Lock()

# appState keys we trust the AI / front-end to set. Everything else (zoom,
# scroll, selection...) is front-end-local and never persisted, so one client's
# viewport never gets forced onto another.
_ALLOWED_APP_STATE_KEYS = {"viewBackgroundColor", "gridSize", "gridModeEnabled"}

DEFAULT_TITLE = "未命名画布"

_SLUG_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
_SLUG_SPACES = re.compile(r'\s+')


def _slugify(title: str) -> str:
    """Human-readable filename fragment from a board title. Keeps Chinese/
    alphanumeric characters (modern filesystems handle UTF-8 filenames fine);
    only strips characters that are actually unsafe in a filename. Falls back
    to "board" if the title is empty or reduces to nothing usable (e.g. an
    all-emoji title)."""
    s = _SLUG_UNSAFE.sub('', title or '')
    s = _SLUG_SPACES.sub('-', s).strip('-.')
    return s[:24] or 'board'


def _board_filename(board_id: str, title: str) -> str:
    return f"{_slugify(title)}-{board_id}.json"


def _board_path(board_id: str) -> str:
    """Resolve a board's on-disk path via its index entry's recorded
    filename; falls back to the bare "<id>.json" scheme for any entry that
    predates this feature (so old boards keep working without a forced
    rename)."""
    entry = _INDEX.get(board_id)
    fname = entry.get("file") if entry else None
    return os.path.join(BOARDS_DIR, fname or f"{board_id}.json")


def _atomic_write(path: str, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)


def _empty_board(board_id: str, title: str) -> dict:
    now = int(time.time() * 1000)
    return {
        "id": board_id,  # stored in the content itself -- see _load_index()
        "version": 0,
        "elements": [],
        "files": {},
        "appState": {"viewBackgroundColor": "#ffffff", "gridSize": 20, "gridModeEnabled": True},
        "title": title or DEFAULT_TITLE,
        "createdAt": now,
        "updatedAt": now,
    }


def _index_entry(board: dict, filename: str) -> dict:
    return {
        "title": board.get("title") or DEFAULT_TITLE,
        "elementCount": len(board.get("elements") or []),
        "createdAt": board.get("createdAt", 0),
        "updatedAt": board.get("updatedAt", 0),
        "file": filename,
    }


def _has_persisted_data(data_dir: str) -> bool:
    boards_dir = os.path.join(data_dir, "boards")
    if os.path.exists(os.path.join(data_dir, "index.json")):
        return True
    if os.path.exists(os.path.join(data_dir, "boards.json")):
        return True
    return os.path.isdir(boards_dir) and any(
        name.endswith(".json") for name in os.listdir(boards_dir)
    )


def _migrate_managed_data_if_needed():
    """Move an existing in-app store into AHub's runtime-owned store once.

    Desktop builds before the managed data root stored boards next to the
    deployable app files. The new target wins whenever it already has state;
    that makes migration idempotent and prevents an old checkout from
    overwriting newer runtime data on a later restart.
    """
    if DATA_DIR == LEGACY_DATA_DIR or _has_persisted_data(DATA_DIR):
        return
    if not _has_persisted_data(LEGACY_DATA_DIR):
        return
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        shutil.copytree(LEGACY_DATA_DIR, DATA_DIR, dirs_exist_ok=True)
    except Exception:
        # The application remains usable with a new empty store if a legacy
        # directory is unreadable; never fail backend startup over a migration.
        pass


def _migrate_legacy_if_needed():
    """One-time upgrade from the original single-file-for-all-boards format.
    Runs before the index exists yet, so it writes board files directly under
    the bare "<id>.json" name (the rename-to-a-readable-name pass right below
    picks these up on the same startup) rather than depending on _INDEX."""
    if not os.path.exists(LEGACY_BOARDS_PATH):
        return
    try:
        with open(LEGACY_BOARDS_PATH, "r", encoding="utf-8") as f:
            legacy = json.load(f)
    except Exception:
        legacy = None
    if isinstance(legacy, dict):
        os.makedirs(BOARDS_DIR, exist_ok=True)
        for bid, board in legacy.items():
            if not isinstance(board, dict):
                continue
            dest = os.path.join(BOARDS_DIR, f"{bid}.json")
            if not os.path.exists(dest):
                _atomic_write(dest, board)
    # Keep a backup instead of deleting, in case migration needs re-checking.
    try:
        os.replace(LEGACY_BOARDS_PATH, LEGACY_BOARDS_PATH + ".migrated")
    except Exception:
        pass


def _load_index() -> dict:
    _migrate_managed_data_if_needed()
    _migrate_legacy_if_needed()
    if os.path.exists(INDEX_PATH):
        try:
            with open(INDEX_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            index = data if isinstance(data, dict) else {}
        except Exception:
            index = {}
    else:
        index = {}

    # Rebuild/backfill from whatever board files exist on disk: covers a
    # missing index.json entirely (e.g. right after the legacy migration
    # above) AND self-heals older per-board files that predate readable
    # filenames (renames them to "<slug>-<id>.json" and records that in the
    # index) -- so every board ends up with a browsable filename without a
    # forced one-time migration step.
    #
    # The true id MUST come from the board's own content ("id" field, written
    # by _empty_board/create_board), never guessed from the filename. Filename
    # stems are no longer reliable once a board has been through the readable-
    # rename below: re-running this on an already-renamed file like
    # "未命名画布-1133ed4444.json" would otherwise take the *whole slugified
    # stem* as "the id" and rename it again with another prefix stacked on
    # top -- silently forking off a phantom duplicate board under a corrupted
    # id (this happened in practice; see git history). Only a legacy file
    # with no stored id AND a stem that looks like a real generated id (plain
    # lowercase hex, no slug prefix) is trusted as a bare "<id>.json" file;
    # anything else is left alone rather than guessed at.
    _BARE_ID_RE = re.compile(r'^[0-9a-f]{6,16}$')
    if os.path.isdir(BOARDS_DIR):
        known_files = {e.get("file") for e in index.values() if e.get("file")}
        for fname in os.listdir(BOARDS_DIR):
            if not fname.endswith(".json") or fname in known_files:
                continue
            try:
                with open(os.path.join(BOARDS_DIR, fname), "r", encoding="utf-8") as f:
                    board = json.load(f)
            except Exception:
                continue
            bid = board.get("id")
            if not bid:
                stem = fname[:-5]
                if not _BARE_ID_RE.match(stem):
                    continue  # can't safely determine the id; leave this file alone
                bid = stem
                board["id"] = bid  # backfill so future loads don't need this fallback
            if bid in index:
                continue
            new_fname = _board_filename(bid, board.get("title", ""))
            if new_fname != fname:
                try:
                    os.replace(os.path.join(BOARDS_DIR, fname), os.path.join(BOARDS_DIR, new_fname))
                except OSError:
                    new_fname = fname  # rename failed; keep serving the old name
            else:
                _atomic_write(os.path.join(BOARDS_DIR, fname), board)  # persist backfilled id
            index[bid] = _index_entry(board, new_fname)
    return index


def _save_index():
    os.makedirs(DATA_DIR, exist_ok=True)
    _atomic_write(INDEX_PATH, _INDEX)


def _load_ui_state() -> dict:
    if not os.path.exists(UI_STATE_PATH):
        return {}
    try:
        with open(UI_STATE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_ui_state():
    os.makedirs(DATA_DIR, exist_ok=True)
    _atomic_write(UI_STATE_PATH, _UI_STATE)


_INDEX = _load_index()   # id -> lightweight metadata, all boards, always in memory
_CACHE = {}               # id -> full board dict, lazily populated per access
_UI_STATE = _load_ui_state()
_save_index()             # persist any renames/backfill _load_index() just did


def _load_board(board_id: str) -> dict:
    """Full content for one board, from cache or disk. Raises KeyError if the
    board doesn't exist in the index (the source of truth for "which boards
    exist" -- a board file without an index entry is treated as absent)."""
    if board_id not in _INDEX:
        raise KeyError(board_id)
    if board_id in _CACHE:
        return _CACHE[board_id]
    try:
        with open(_board_path(board_id), "r", encoding="utf-8") as f:
            board = json.load(f)
    except Exception:
        board = _empty_board(board_id, _INDEX[board_id].get("title"))
    if isinstance(board, dict) and isinstance(board.get("elements"), list):
        board["elements"] = _normalize_bound_elements(board["elements"])
    _CACHE[board_id] = board
    return board


def _save_board(board_id: str, board: dict):
    """Persist one board's content file and refresh just its index entry --
    every other board's file and index entry is untouched. A board keeps its
    filename for life once created (there's no rename action, so the title
    that produced the slug never changes); only a brand-new board computes
    one fresh."""
    os.makedirs(BOARDS_DIR, exist_ok=True)
    existing = _INDEX.get(board_id)
    fname = existing.get("file") if existing else None
    if not fname:
        fname = _board_filename(board_id, board.get("title", ""))
    _CACHE[board_id] = board
    _atomic_write(os.path.join(BOARDS_DIR, fname), board)
    _INDEX[board_id] = _index_entry(board, fname)
    _save_index()


def _clean_app_state(app_state) -> dict:
    if not isinstance(app_state, dict):
        return {}
    return {k: v for k, v in app_state.items() if k in _ALLOWED_APP_STATE_KEYS}


def _normalize_bound_elements(elements: list) -> list:
    """Ensure bidirectional binding between container shapes and bound text.

    Excalidraw's SVG exporter renders text as long as `containerId` is set,
    but the Excalidraw front-end requires the container's `boundElements` list
    to also reference the text element; otherwise bound text is silently hidden.
    """
    if not isinstance(elements, list) or not elements:
        return elements

    normalized = list(elements)
    by_id = {}
    for idx, el in enumerate(normalized):
        if isinstance(el, dict) and el.get("id") and not el.get("isDeleted"):
            by_id[el["id"]] = idx

    for el in normalized:
        if not isinstance(el, dict) or el.get("isDeleted"):
            continue
        eid = el.get("id")
        cid = el.get("containerId")
        if not eid or not cid or cid not in by_id:
            continue
        c_idx = by_id[cid]
        container = normalized[c_idx]
        existing = container.get("boundElements")
        bound_list = list(existing) if isinstance(existing, list) else []
        if any(isinstance(b, dict) and b.get("id") == eid for b in bound_list):
            continue
        bound_type = el.get("type") or "text"
        bound_list.append({"id": eid, "type": bound_type})
        updated_container = dict(container)
        updated_container["boundElements"] = bound_list
        normalized[c_idx] = updated_container

    return normalized


def _normalize_svg_images(elements: list, files: dict = None) -> tuple[list, dict]:
    """Convert inline `svg`, built-in `icon`, or `illustration` shorthand on image
    elements into standard Excalidraw `files` entries (`data:image/svg+xml;base64,...`)."""
    merged_files = dict(files) if isinstance(files, dict) else {}
    if not isinstance(elements, list):
        return elements, merged_files

    out = []
    now = int(time.time() * 1000)
    for el in elements:
        if not isinstance(el, dict):
            out.append(el)
            continue
        svg_markup = el.get("svg")
        icon_name = el.get("icon")
        illus_name = el.get("illustration")
        if (el.get("type") == "image" or svg_markup or icon_name or illus_name) and (
            svg_markup or icon_name or illus_name
        ):
            if isinstance(svg_markup, str) and svg_markup.strip():
                raw_svg = svg_markup
            elif illus_name:
                raw_svg = get_illustration_svg(illus_name)
            else:
                raw_svg = get_icon_svg(icon_name)
            clean_el = {k: v for k, v in el.items() if k not in ("svg", "icon", "illustration")}
            clean_el["type"] = "image"
            if raw_svg:
                file_id = clean_el.get("fileId") or f"svg_{uuid.uuid4().hex[:10]}"
                b64 = base64.b64encode(raw_svg.encode("utf-8")).decode("ascii")
                merged_files[file_id] = {
                    "id": file_id,
                    "mimeType": "image/svg+xml",
                    "dataURL": f"data:image/svg+xml;base64,{b64}",
                    "created": now,
                }
                clean_el["fileId"] = file_id
                clean_el.setdefault("status", "saved")
                clean_el.setdefault("scale", [1, 1])
                clean_el.setdefault("width", 180 if illus_name else 56)
                clean_el.setdefault("height", 110 if illus_name else 56)
                clean_el.setdefault("strokeColor", "transparent")
                clean_el.setdefault("backgroundColor", "transparent")
            out.append(clean_el)
        else:
            out.append(el)
    return out, merged_files


def _normalize_embeddable_widgets(elements: list) -> list:
    """Persist inline `html` on embeddable elements to WIDGETS_DIR and set `link`."""
    if not isinstance(elements, list):
        return elements
    out = []
    for el in elements:
        if not isinstance(el, dict):
            out.append(el)
            continue
        html_markup = el.get("html")
        if html_markup and isinstance(html_markup, str):
            os.makedirs(WIDGETS_DIR, exist_ok=True)
            wid = el.get("widgetId") or el.get("id") or f"w_{uuid.uuid4().hex[:10]}"
            wid = re.sub(r'[^a-zA-Z0-9_\-]', '_', str(wid))
            fpath = os.path.join(WIDGETS_DIR, f"{wid}.html")
            tmp = fpath + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(html_markup)
            os.replace(tmp, fpath)
            clean_el = {k: v for k, v in el.items() if k not in ("html", "widgetId")}
            clean_el["type"] = clean_el.get("type") or "embeddable"
            if clean_el["type"] not in ("embeddable", "iframe"):
                clean_el["type"] = "embeddable"
            clean_el["link"] = f"/mp-api/excalidraw/api/widget/{wid}"
            clean_el.setdefault("width", 380)
            clean_el.setdefault("height", 260)
            clean_el.setdefault("strokeColor", "#dee2e6")
            clean_el.setdefault("backgroundColor", "#ffffff")
            clean_el.setdefault("roughness", 0)
            out.append(clean_el)
        else:
            out.append(el)
    return out


def _prepare_elements(elements: list, files: dict = None, existing_files: dict = None, auto_layout: bool = True) -> tuple[list, dict]:
    merged_files = dict(existing_files) if isinstance(existing_files, dict) else {}
    if isinstance(files, dict):
        merged_files.update(files)
    els = _normalize_embeddable_widgets(elements)
    els, merged_files = _normalize_svg_images(els, merged_files)
    els = _normalize_bound_elements(els)
    if auto_layout:
        els = auto_layout_elements(els)
    return els, merged_files


def _most_recent_board_id():
    if not _INDEX:
        return None
    return max(_INDEX.items(), key=lambda kv: kv[1].get("updatedAt", 0))[0]


def _most_recent_non_empty_board_id():
    non_empty = [
        (bid, meta)
        for bid, meta in _INDEX.items()
        if int(meta.get("elementCount") or 0) > 0
    ]
    if not non_empty:
        return None
    return max(non_empty, key=lambda kv: kv[1].get("updatedAt", 0))[0]


def _resolve_board_id(board_id, create_if_missing: bool = True) -> str:
    """Map a possibly-absent board_id to a real one. Missing -> most recently
    updated board (or a freshly created one if none exist yet), so an agent
    that forgets to pass board_id still does something sensible instead of
    hard-failing. An explicit but UNKNOWN id is a hard error, not a fallback:
    silently spawning a fresh board under whatever arbitrary string gets
    passed (e.g. an id typo, or a caller that reused a board's *title* by
    mistake, thinking it was the id) previously created confusing phantom
    boards with no way to tell they weren't intentional -- see server.py's
    module docstring history. Callers must catch KeyError and surface it."""
    if board_id:
        if board_id in _INDEX:
            return board_id
        raise KeyError(board_id)
    if create_if_missing:
        existing = _most_recent_board_id()
        if existing:
            return existing
        new_id = uuid.uuid4().hex[:10]
        _save_board(new_id, _empty_board(new_id, DEFAULT_TITLE))
        return new_id
    raise KeyError(board_id)


def _resolve_frontend_board_id(board_id) -> str:
    """Default board selection for the human UI.

    API actions intentionally keep _resolve_board_id()'s historical "most
    recently updated" fallback. The iframe, however, needs a steadier default:
    reopening the app should return to the board the user last selected, and a
    freshly-created empty board should not hide existing non-empty diagrams.
    """
    if board_id:
        return _resolve_board_id(board_id)
    active = _UI_STATE.get("activeBoardId")
    if active in _INDEX:
        return active
    non_empty = _most_recent_non_empty_board_id()
    if non_empty:
        return non_empty
    return _resolve_board_id(None)


def list_boards() -> list:
    with _LOCK:
        items = [dict(meta, id=bid) for bid, meta in _INDEX.items()]
        items.sort(key=lambda x: x["updatedAt"], reverse=True)
        return items


def _set_active_board_locked(board_id: str) -> None:
    _UI_STATE["activeBoardId"] = board_id
    _UI_STATE["updatedAt"] = int(time.time() * 1000)
    _save_ui_state()


def create_board(title: str = "", activate: bool = True) -> dict:
    with _LOCK:
        new_id = uuid.uuid4().hex[:10]
        board = _empty_board(new_id, title)
        _save_board(new_id, board)
        if activate:
            _set_active_board_locked(new_id)
        return {
            "id": new_id,
            "title": board["title"],
            "activeBoardId": _UI_STATE.get("activeBoardId"),
        }


def create_scene(title: str, elements=None, app_state=None, activate: bool = True, files=None, diagram=None, auto_layout: bool = True) -> dict:
    """Atomically create, populate, and expose a fresh board to the user."""
    if diagram is not None:
        elements = compile_diagram(diagram)
    elif elements is None:
        elements = []
    if not isinstance(elements, list):
        raise ValueError("elements 必须是数组")
    with _LOCK:
        new_id = uuid.uuid4().hex[:10]
        board = _empty_board(new_id, title)
        prepared_els, merged_files = _prepare_elements(elements, files=files, auto_layout=auto_layout)
        board["elements"] = prepared_els
        board["files"] = merged_files
        board["appState"].update(_clean_app_state(app_state))
        board["version"] = 1
        board["updatedAt"] = int(time.time() * 1000)
        _save_board(new_id, board)
        if activate:
            _set_active_board_locked(new_id)
        result = dict(board)
        result["id"] = new_id
        result["activeBoardId"] = _UI_STATE.get("activeBoardId")
        result["layoutReport"] = lint_scene_layout(prepared_els)
        return result


def set_active_board(board_id: str) -> dict:
    with _LOCK:
        bid = _resolve_board_id(board_id, create_if_missing=False)
        _set_active_board_locked(bid)
        return {"activeBoardId": bid}


def delete_board(board_id: str) -> bool:
    with _LOCK:
        if board_id not in _INDEX:
            return False
        # Must resolve the real (slug-prefixed) file path BEFORE removing the
        # index entry: _board_path() looks up the filename via _INDEX, so
        # deleting the entry first makes it fall back to the wrong bare
        # "<id>.json" path, silently failing to remove the actual file (a
        # disk leak -- caught by this fix's own regression test).
        path = _board_path(board_id)
        del _INDEX[board_id]
        if _UI_STATE.get("activeBoardId") == board_id:
            _UI_STATE.pop("activeBoardId", None)
            _UI_STATE["updatedAt"] = int(time.time() * 1000)
            _save_ui_state()
        _save_index()
        _CACHE.pop(board_id, None)
        try:
            os.remove(path)
        except OSError:
            pass
        return True


def get_scene(board_id: str = None, prefer_active: bool = False) -> dict:
    with _LOCK:
        bid = _resolve_frontend_board_id(board_id) if prefer_active else _resolve_board_id(board_id)
        board = dict(_load_board(bid))
        board["id"] = bid
        return board


def set_scene(board_id: str, elements=None, app_state=None, allow_empty: bool = False, files=None, diagram=None, auto_layout: bool = True) -> dict:
    if diagram is not None:
        elements = compile_diagram(diagram)
    elif elements is None:
        elements = []
    if not isinstance(elements, list):
        raise ValueError("elements 必须是数组")
    with _LOCK:
        bid = _resolve_board_id(board_id)
        board = dict(_load_board(bid))
        if not elements and board.get("elements") and not allow_empty:
            raise ValueError("拒绝用空 elements 覆盖非空画布；如需清空请调用 clear_scene")
        merged_state = dict(board.get("appState") or {})
        merged_state.update(_clean_app_state(app_state))
        prepared_els, merged_files = _prepare_elements(
            elements,
            files=files,
            existing_files=board.get("files"),
            auto_layout=auto_layout,
        )
        board["elements"] = prepared_els
        board["files"] = merged_files
        board["appState"] = merged_state
        board["version"] = int(board.get("version", 0)) + 1
        board["updatedAt"] = int(time.time() * 1000)
        _save_board(bid, board)
        result = dict(board)
        result["id"] = bid
        result["layoutReport"] = lint_scene_layout(prepared_els)
        return result


def add_elements(board_id: str, new_elements, files=None, auto_layout: bool = True) -> dict:
    if not isinstance(new_elements, list):
        raise ValueError("elements 必须是数组")
    with _LOCK:
        bid = _resolve_board_id(board_id)
        board = dict(_load_board(bid))
        by_id = {el.get("id"): i for i, el in enumerate(board["elements"]) if isinstance(el, dict) and el.get("id")}
        elements = list(board["elements"])
        for el in new_elements:
            if not isinstance(el, dict):
                continue
            eid = el.get("id")
            if eid and eid in by_id:
                elements[by_id[eid]] = el
            else:
                elements.append(el)
        prepared_els, merged_files = _prepare_elements(
            elements,
            files=files,
            existing_files=board.get("files"),
            auto_layout=auto_layout,
        )
        board["elements"] = prepared_els
        board["files"] = merged_files
        board["version"] = int(board.get("version", 0)) + 1
        board["updatedAt"] = int(time.time() * 1000)
        _save_board(bid, board)
        result = dict(board)
        result["id"] = bid
        result["layoutReport"] = lint_scene_layout(prepared_els)
        return result


def clear_scene(board_id: str) -> dict:
    with _LOCK:
        bid = _resolve_board_id(board_id)
        board = dict(_load_board(bid))
        board["elements"] = []
        board["files"] = {}
        board["version"] = int(board.get("version", 0)) + 1
        board["updatedAt"] = int(time.time() * 1000)
        _save_board(bid, board)
        result = dict(board)
        result["id"] = bid
        result["layoutReport"] = lint_scene_layout([])
        return result


def export_image(board_id: str = None, element_ids: list = None, format: str = "svg", theme: str = "light") -> dict:
    with _LOCK:
        bid = _resolve_board_id(board_id)
        board = dict(_load_board(bid))
        os.makedirs(EXPORTS_DIR, exist_ok=True)
        file_path, fname, w, h = export_board_to_svg_file(board, EXPORTS_DIR, element_ids=element_ids, theme=theme)
        url = f"/mp-api/excalidraw/api/export/{fname}"
        return {
            "board_id": bid,
            "title": board.get("title", DEFAULT_TITLE),
            "filename": fname,
            "file_path": file_path,
            "url": url,
            "direct_url": f"/api/export/{fname}",
            "width": w,
            "height": h,
            "format": "svg",
            "markdown": f"![{board.get('title', 'Excalidraw 画布')}]({url})",
        }


class Handler(BaseHTTPRequestHandler):
    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0) or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw or b"{}")
        except Exception:
            return {}

    def _authorized(self) -> bool:
        # Only the AHub process that owns this runtime knows the per-launch
        # token. This rejects accidental direct calls to a stale manually
        # started backend, which otherwise looks healthy but writes elsewhere.
        supplied = self.headers.get("X-AHub-MiniProgram-Token", "")
        return bool(RUNTIME_TOKEN) and hmac.compare_digest(supplied, RUNTIME_TOKEN)

    def _require_authorized_runtime(self) -> bool:
        if self._authorized():
            return True
        detail = (
            "Excalidraw must be reached through AHub's managed runtime proxy."
            if not RUNTIME_TOKEN
            else "Unknown or stale AHub mini-program runtime instance."
        )
        self._json(403, {"error": detail})
        return False

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,DELETE,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        path, qs = u.path, parse_qs(u.query)
        if path == "/health":
            return self._json(200, {"ok": True})
        if path.startswith("/api/export/"):
            fname = path[len("/api/export/"):]
            if not re.match(r'^[a-zA-Z0-9_\-\.]+$', fname):
                return self._json(400, {"error": "invalid filename"})
            fpath = os.path.join(EXPORTS_DIR, fname)
            if not os.path.exists(fpath):
                return self._json(404, {"error": "file not found"})
            with open(fpath, "rb") as f:
                data = f.read()
            self.send_response(200)
            content_type = "image/svg+xml" if fname.endswith(".svg") else "image/png"
            self.send_header("Content-Type", content_type)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if path.startswith("/api/widget/"):
            wid = path[len("/api/widget/"):]
            if wid.endswith(".html"):
                wid = wid[:-5]
            if not re.match(r'^[a-zA-Z0-9_\-]+$', wid):
                return self._json(400, {"error": "invalid widget id"})
            fpath = os.path.join(WIDGETS_DIR, f"{wid}.html")
            if not os.path.exists(fpath):
                return self._json(404, {"error": "widget not found"})
            with open(fpath, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if path.startswith("/api/") and not self._require_authorized_runtime():
            return
        if path == "/api/boards":
            return self._json(200, {"boards": list_boards()})
        if path == "/api/icons":
            return self._json(200, {"icons": list_icons()})
        if path == "/api/scene":
            board_id = (qs.get("board_id", [""])[0] or "").strip() or None
            prefer_active = (qs.get("prefer", [""])[0] or "").strip() == "active"
            try:
                return self._json(200, get_scene(board_id, prefer_active=prefer_active))
            except KeyError:
                return self._json(404, {"error": f"画布 '{board_id}' 不存在（可能已被删除，或 board_id 有误）。"})
        self._json(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        if path.startswith("/api/") and not self._require_authorized_runtime():
            return
        if path == "/api/boards":
            body = self._body()
            return self._json(
                200,
                create_board(body.get("title", ""), activate=body.get("activate") is not False),
            )
        if path == "/api/boards/scene":
            body = self._body()
            try:
                return self._json(200, create_scene(
                    body.get("title", ""),
                    body.get("elements"),
                    body.get("appState"),
                    activate=body.get("activate") is not False,
                    files=body.get("files"),
                    diagram=body.get("diagram"),
                    auto_layout=body.get("auto_layout", True),
                ))
            except ValueError as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/boards/delete":
            body = self._body()
            board_id = (body.get("board_id") or "").strip()
            if not board_id:
                return self._json(400, {"error": "缺少 board_id"})
            ok = delete_board(board_id)
            return self._json(200 if ok else 404, {"deleted": ok})
        if path == "/api/boards/active":
            body = self._body()
            board_id = (body.get("board_id") or "").strip()
            if not board_id:
                return self._json(400, {"error": "缺少 board_id"})
            try:
                return self._json(200, set_active_board(board_id))
            except KeyError:
                return self._json(404, {"error": f"画布 '{board_id}' 不存在（可能已被删除，或 board_id 有误）。"})
        if path == "/api/scene":
            body = self._body()
            board_id = body.get("board_id")
            allow_empty = bool(body.get("allow_empty") or body.get("allowEmpty"))
            try:
                return self._json(200, set_scene(
                    board_id,
                    body.get("elements"),
                    body.get("appState"),
                    allow_empty,
                    files=body.get("files"),
                    diagram=body.get("diagram"),
                    auto_layout=body.get("auto_layout", True),
                ))
            except KeyError:
                return self._json(404, {"error": f"画布 '{board_id}' 不存在（可能已被删除，或 board_id 有误）。"})
            except ValueError as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/scene/elements":
            body = self._body()
            board_id = body.get("board_id")
            try:
                return self._json(200, add_elements(
                    board_id,
                    body.get("elements", []),
                    files=body.get("files"),
                    auto_layout=body.get("auto_layout", True),
                ))
            except KeyError:
                return self._json(404, {"error": f"画布 '{board_id}' 不存在（可能已被删除，或 board_id 有误）。"})
            except ValueError as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/scene/clear":
            body = self._body()
            board_id = body.get("board_id")
            try:
                return self._json(200, clear_scene(board_id))
            except KeyError:
                return self._json(404, {"error": f"画布 '{board_id}' 不存在（可能已被删除，或 board_id 有误）。"})
        if path == "/api/export":
            body = self._body()
            board_id = (body.get("board_id") or "").strip() or None
            element_ids = body.get("element_ids")
            format_ = body.get("format", "svg")
            theme = body.get("theme", "light")
            try:
                return self._json(200, export_image(board_id=board_id, element_ids=element_ids, format=format_, theme=theme))
            except KeyError:
                return self._json(404, {"error": f"画布 '{board_id}' 不存在（可能已被删除，或 board_id 有误）。"})
            except Exception as e:
                return self._json(500, {"error": str(e)})
        self._json(404, {"error": "not found"})

    def log_message(self, *args):  # keep AHub logs quiet
        pass


if __name__ == "__main__":
    os.makedirs(BOARDS_DIR, exist_ok=True)
    port = int(os.environ.get("PORT", "8767"))
    print(f"[excalidraw] listening on 127.0.0.1:{port} (index={INDEX_PATH}, boards={BOARDS_DIR})", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
