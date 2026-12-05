"""Project configuration: versioning, paths, RBAC permissions, dynamic runtime config, users and skills."""
import os
import re
import json
import hashlib
import secrets
from datetime import date
from pathlib import Path

APP_NAME = "YAllamaUI"
APP_VERSION = "v1.0.0"

ROOT_DIR = Path(__file__).resolve().parent.parent
SERVER_DIR = ROOT_DIR / "server"
WEB_DIR = ROOT_DIR / "web"
CHATS_DIR = ROOT_DIR / "chats"
LLAMA_DIR = ROOT_DIR / "llama"
MODELS_DIR = ROOT_DIR / "models"
WORKSPACE_DIR = ROOT_DIR / "agent"
USERS_WS_DIR = ROOT_DIR / "agent_users"
CUSTOM_WS_DIR = ROOT_DIR / "agent_custom"
PIP_DIR = ROOT_DIR / "pip"
DEPS_DIR = PIP_DIR / "packages"
PIP_CACHE_DIR = PIP_DIR / "cache"
PRESETS_FILE = ROOT_DIR / "presets.json"
USERS_FILE = ROOT_DIR / "users.json"
RUNTIME_CONFIG_FILE = ROOT_DIR / "runtime_config.json"
SKILLS_DIR = ROOT_DIR / "skills"

for _d in (CHATS_DIR, WORKSPACE_DIR, USERS_WS_DIR, CUSTOM_WS_DIR, MODELS_DIR, DEPS_DIR, PIP_CACHE_DIR, PIP_DIR, SKILLS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

for _f in (PRESETS_FILE, USERS_FILE):
    if not _f.exists():
        _f.write_text("{}", encoding="utf-8")

# Default network & LLM fallbacks
DEFAULT_WEB_HOST = "0.0.0.0"
DEFAULT_WEB_PORT = 8000
DEFAULT_LLAMA_HOST = "127.0.0.1"
DEFAULT_LLAMA_PORT = 8080
DEFAULT_NGL = 99
DEFAULT_CTX = 16384
DEFAULT_FA = "off"
DEFAULT_THREADS = 99
DEFAULT_EXTRA_ARGS = "--jinja"

# Sampling defaults
DEFAULT_TEMP = 0.6
DEFAULT_TOP_P = 0.95
DEFAULT_TOP_K = 20
DEFAULT_PRESENCE_PENALTY = 0.1
DEFAULT_MAX_TOKENS = 16384

# Auth defaults
AUTH_PASSWORD = os.getenv("AGENT_PASSWORD", "admin")
AUTH_SECRET = os.getenv("AGENT_SECRET", "yallamaui_local_secret_change_me")

# === Granular Permissions Schema (Single Source of Truth) ===
PERMISSIONS_SCHEMA = {
    "chat.use": {"category": "chat", "label_key": "perm-chat-use"},
    "chat.select_preset": {"category": "chat", "label_key": "perm-chat-select-preset"},
    "chat.custom_prompt": {"category": "chat", "label_key": "perm-chat-custom-prompt"},
    "chat.vision": {"category": "chat", "label_key": "perm-chat-vision"},
    "tools.code_exec": {"category": "tools", "label_key": "perm-tools-code-exec"},
    "tools.web": {"category": "tools", "label_key": "perm-tools-web"},
    "tools.pip": {"category": "tools", "label_key": "perm-tools-pip"},
    "ws.read": {"category": "workspace", "label_key": "perm-ws-read"},
    "ws.write": {"category": "workspace", "label_key": "perm-ws-write"},
    "llm.control": {"category": "admin", "label_key": "perm-llm-control"},
    "presets.manage": {"category": "admin", "label_key": "perm-presets-manage"},
    "users.manage": {"category": "admin", "label_key": "perm-users-manage"},
    "config.manage": {"category": "admin", "label_key": "perm-config-manage"},
}

ALL_PERMISSIONS = list(PERMISSIONS_SCHEMA.keys())

ROLE_TEMPLATES = {
    "admin": ALL_PERMISSIONS,
    "moderator": [
        "chat.use", "chat.select_preset", "chat.custom_prompt", "chat.vision",
        "tools.code_exec", "tools.web", "tools.pip",
        "ws.read", "ws.write", "presets.manage",
    ],
    "user": [
        "chat.use", "chat.select_preset", "chat.vision",
        "tools.code_exec", "tools.web",
        "ws.read", "ws.write",
    ],
    "restricted": [
        "chat.use", "chat.select_preset", "ws.read",
    ],
}


def resolve_user_permissions(user_rec: dict) -> list[str]:
    if user_rec.get("username") == "admin":
        return list(ALL_PERMISSIONS)
    if isinstance(user_rec.get("permissions"), list):
        return [p for p in user_rec["permissions"] if p in PERMISSIONS_SCHEMA]
    role = user_rec.get("role", "user")
    return list(ROLE_TEMPLATES.get(role, ROLE_TEMPLATES["user"]))
DEFAULT_RUNTIME_CONFIG = {
    "app_version": APP_VERSION,
    "web_host": DEFAULT_WEB_HOST,
    "web_port": DEFAULT_WEB_PORT,
    "llama_host": DEFAULT_LLAMA_HOST,
    "llama_port": DEFAULT_LLAMA_PORT,
    "searxng_enabled": True,
    "searxng_host": "127.0.0.1",
    "searxng_port": 8888,
    "searxng_fallback_ddg": True,
    "searxng_max_results": 5,
    "forbidden_modules": [
        "os", "sys", "subprocess", "pathlib", "threading",
        "urllib", "shutil", "socket", "ctypes", "importlib", "inspect"
    ],
    "forbidden_calls": ["eval", "exec", "compile", "__import__", "getattr", "setattr", "delattr", "vars", "dir", "type"],
    "max_safe_steps": 16,
    "max_errors_in_row": 3,
    "max_tool_output": 16000,
    "tool_timeout": 60,
    "keep_last_tools": 4,
    "auto_inject_skills_for_small": True,
    "prompt_weak": (
        "Environment: sandbox | Python [python] | Root: [cwd] | Time: [time]\n"
        "Tools: [tools_list].\n"
        "Skills: [skills_list].\n\n"
        "RULES:\n"
        "1. Use ONLY provided tools with exact parameter names. If a tool fails 2 times in a row, STOP and report the error.\n"
        "2. In `py`, `os`/`sys`/`subprocess` are forbidden; `open()` and `agent_io` work inside `/`.\n"
        "3. Reply directly in chat. Use `write` ONLY when asked to save a file or before `py(file=...)`.\n"
        "4. NEVER finish your turn with an empty reply after </think>.\n"
    ),
    "prompt_normal": (
        "Environment: virtual sandbox | Python [python] | Root: [cwd] | Time: [time]\n"
        "Tools: [tools_list].\n"
        "Skills (call `use_skill(name)` when a task matches): [skills_list].\n\n"
        "CORE RULES:\n"
        "1. STOP-RULE: If any tool fails 2 times in a row, STOP immediately and explain the error.\n"
        "2. SANDBOX: `os`, `sys`, `subprocess` are blocked in `py`. Standard `open('/file')` and `agent_io` work inside `/`.\n"
        "3. CHAT FIRST: Always output explanations and code directly in chat. Use `write` ONLY when explicitly asked to save a file or before running `py(file=...)`.\n"
        "4. NEVER end your turn empty after </think> or a tool call — always provide a clear final response.\n"
    ),
    "prompt_strong": (
        "Environment: isolated sandbox | Python [python] | Root: [cwd] | Time: [time]\n"
        "Tools: [tools_list].\n"
        "Skills (call `use_skill(name)` when needed): [skills_list].\n\n"
        "GUIDELINES:\n"
        "- Call `use_skill(name)` before specialized tasks (charts, documents, research, coding, data, shell).\n"
        "- Output answers and code directly in chat unless explicitly asked to save a file.\n"
        "- If a tool errors twice consecutively, halt and report diagnostics.\n"
        "- `os`, `sys`, `subprocess` are restricted in `py`; use `open()` or `agent_io`.\n"
        "- Always provide a clear final response outside </think>.\n"
    ),
    "compare_model_name": "GPT-6.2 Sol",
    "compare_price_in_1m_rub": 166.09,
    "compare_price_cache_1m_rub": 8.30,
    "compare_price_out_1m_rub": 830.43,
}

RUNTIME_CONFIG_META = {
    "app_version": {"section": "general", "label_key": "cfg-app-version", "desc_key": "cfg-app-version-desc", "type": "text"},
    "web_host": {"section": "network", "label_key": "cfg-web-host", "desc_key": "cfg-web-host-desc", "type": "text"},
    "web_port": {"section": "network", "label_key": "cfg-web-port", "desc_key": "cfg-web-port-desc", "type": "int", "min": 1, "max": 65535},
    "llama_host": {"section": "network", "label_key": "cfg-llama-host", "desc_key": "cfg-llama-host-desc", "type": "text"},
    "llama_port": {"section": "network", "label_key": "cfg-llama-port", "desc_key": "cfg-llama-port-desc", "type": "int", "min": 1, "max": 65535},
    "searxng_enabled": {"section": "searxng", "label_key": "cfg-searxng-enabled", "desc_key": "cfg-searxng-enabled-desc", "type": "bool"},
    "searxng_host": {"section": "searxng", "label_key": "cfg-searxng-host", "desc_key": "cfg-searxng-host-desc", "type": "text"},
    "searxng_port": {"section": "searxng", "label_key": "cfg-searxng-port", "desc_key": "cfg-searxng-port-desc", "type": "int", "min": 1, "max": 65535},
    "searxng_fallback_ddg": {"section": "searxng", "label_key": "cfg-searxng-ddg", "desc_key": "cfg-searxng-ddg-desc", "type": "bool"},
    "searxng_max_results": {"section": "searxng", "label_key": "cfg-searxng-max", "desc_key": "cfg-searxng-max-desc", "type": "int", "min": 1, "max": 20},
    "forbidden_modules": {"section": "sandbox", "label_key": "cfg-forbidden-mods", "desc_key": "cfg-forbidden-mods-desc", "type": "list"},
    "forbidden_calls": {"section": "sandbox", "label_key": "cfg-forbidden-calls", "desc_key": "cfg-forbidden-calls-desc", "type": "list"},
    "max_safe_steps": {"section": "agent", "label_key": "cfg-max-steps", "desc_key": "cfg-max-steps-desc", "type": "int", "min": 1, "max": 100},
    "max_errors_in_row": {"section": "agent", "label_key": "cfg-max-errors", "desc_key": "cfg-max-errors-desc", "type": "int", "min": 1, "max": 20},
    "max_tool_output": {"section": "agent", "label_key": "cfg-max-output", "desc_key": "cfg-max-output-desc", "type": "int", "min": 500, "max": 200000},
    "tool_timeout": {"section": "agent", "label_key": "cfg-tool-timeout", "desc_key": "cfg-tool-timeout-desc", "type": "int", "min": 5, "max": 600},
    "keep_last_tools": {"section": "agent", "label_key": "cfg-keep-tools", "desc_key": "cfg-keep-tools-desc", "type": "int", "min": 0, "max": 50},
    "auto_inject_skills_for_small": {"section": "agent", "label_key": "cfg-auto-skills", "desc_key": "cfg-auto-skills-desc", "type": "bool"},
    "prompt_weak": {"section": "prompts", "label_key": "cfg-prompt-weak", "desc_key": "cfg-prompt-weak-desc", "type": "textarea"},
    "prompt_normal": {"section": "prompts", "label_key": "cfg-prompt-normal", "desc_key": "cfg-prompt-normal-desc", "type": "textarea"},
    "prompt_strong": {"section": "prompts", "label_key": "cfg-prompt-strong", "desc_key": "cfg-prompt-strong-desc", "type": "textarea"},
    "compare_model_name": {"section": "billing", "label_key": "cfg-cmp-model", "desc_key": "cfg-cmp-model-desc", "type": "text"},
    "compare_price_in_1m_rub": {"section": "billing", "label_key": "cfg-cmp-in", "desc_key": "cfg-cmp-in-desc", "type": "float"},
    "compare_price_cache_1m_rub": {"section": "billing", "label_key": "cfg-cmp-cache", "desc_key": "cfg-cmp-cache-desc", "type": "float"},
    "compare_price_out_1m_rub": {"section": "billing", "label_key": "cfg-cmp-out", "desc_key": "cfg-cmp-out-desc", "type": "float"},
}
def load_runtime_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_RUNTIME_CONFIG))
    if RUNTIME_CONFIG_FILE.exists():
        try:
            saved = json.loads(RUNTIME_CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                for k, v in saved.items():
                    if k in cfg:
                        cfg[k] = v
        except Exception:
            pass
    return cfg


def get_app_version() -> str:
    ver = str(load_runtime_config().get("app_version") or APP_VERSION).strip()
    return ver if ver.startswith("v") else f"v{ver}"


def save_runtime_config(new_cfg: dict) -> dict:
    cur = load_runtime_config()
    for k, meta in RUNTIME_CONFIG_META.items():
        if k not in new_cfg:
            continue
        val = new_cfg[k]
        t = meta["type"]
        if t == "list" and isinstance(val, list):
            cur[k] = [str(x).strip() for x in val if str(x).strip()]
        elif t == "int":
            lo = int(meta.get("min", 0))
            hi = int(meta.get("max", 10_000_000))
            cur[k] = max(lo, min(hi, int(val)))
        elif t == "bool":
            cur[k] = bool(val)
        elif t in ("text", "textarea"):
            cur[k] = str(val)
        elif t == "float":
            cur[k] = max(0.0, float(val))

    tmp = RUNTIME_CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(RUNTIME_CONFIG_FILE)
    return cur


def load_presets() -> dict:
    try:
        return json.loads(PRESETS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_presets(presets: dict) -> None:
    tmp = PRESETS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(presets, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(PRESETS_FILE)


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"{salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    if "$" not in stored_hash:
        return False
    salt, _ = stored_hash.split("$", 1)
    return secrets.compare_digest(hash_password(password, salt), stored_hash)


def get_user_workspace(user_rec: dict) -> Path:
    """Single canonical resolver for user sandbox directory."""
    mode = user_rec.get("workspace_mode", "shared")
    username = re.sub(r"[^a-zA-Z0-9_-]", "_", user_rec.get("username", "user")) or "user"
    if mode in ("personal", "isolated"):
        ws = (USERS_WS_DIR / username).resolve()
    elif mode == "custom" and user_rec.get("workspace_custom"):
        clean = str(user_rec["workspace_custom"]).strip().lstrip("/\\")
        ws = (CUSTOM_WS_DIR / clean).resolve()
        if not ws.is_relative_to(CUSTOM_WS_DIR.resolve()):
            ws = WORKSPACE_DIR.resolve()
    else:
        ws = WORKSPACE_DIR.resolve()
    ws.mkdir(parents=True, exist_ok=True)
    return ws


def load_users() -> dict:
    try:
        users = json.loads(USERS_FILE.read_text(encoding="utf-8"))
        today = date.today().isoformat()
        changed = False
        for u in users.values():
            if u.get("usage_date") != today:
                u["usage_date"] = today
                u["used_today"] = 0
                u["used_in_today"] = 0
                u["used_cache_today"] = 0
                u["used_out_today"] = 0
                changed = True
        if changed:
            save_users(users)
        return users
    except Exception:
        return {}


def save_users(users: dict) -> None:
    tmp = USERS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(users, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(USERS_FILE)


def consume_user_tokens(
    username: str,
    tokens: int = 0,
    prompt_tokens: int = 0,
    cached_tokens: int = 0,
    completion_tokens: int = 0,
) -> dict:
    users = load_users()
    u = users.get(username)
    if not u:
        return {}
    u["used_today"] = int(u.get("used_today", 0)) + max(0, int(tokens))
    u["used_in_today"] = int(u.get("used_in_today", 0)) + max(0, int(prompt_tokens))
    u["used_cache_today"] = int(u.get("used_cache_today", 0)) + max(0, int(cached_tokens))
    u["used_out_today"] = int(u.get("used_out_today", 0)) + max(0, int(completion_tokens))
    save_users(users)
    return u


DEFAULT_SKILL_FILES = {
    "coding": (
        "---\nname: coding\ndescription: Writing, debugging and patching Python code and scripts.\n"
        "keywords: script, code, parser, fix, bug, refactor, algorithm, program, game\n---\n\n"
        "1. If the user only asks to show or explain code, output it directly in chat.\n"
        "2. To execute a script >15 lines, save via `write(path='/script.py', ...)` and run `py(file='/script.py')`.\n"
        "3. Edit existing files with `read` (check line numbers) -> `edit_lines` or `patch`.\n"
        "4. On `ModuleNotFoundError`, call `pip_install(package=...)` and re-run.\n"
    ),
    "charts": (
        "---\nname: charts\ndescription: Building plots and charts in Python (matplotlib).\n"
        "keywords: plot, chart, graph, matplotlib, visualize, histogram\n---\n\n"
        "1. Build plots ONLY via `py(code=...)` or `py(file=...)`.\n"
        "2. Save matplotlib figures strictly to root: `plt.savefig('/plot.png', bbox_inches='tight')`.\n"
        "3. Embed image in final answer using prefix `/files/`: `![Chart](/files/plot.png)`.\n"
    ),
    "documents": (
        "---\nname: documents\ndescription: Reading and creating PDF, Word (docx), Excel (xlsx), PPTX, SQLite and ZIP.\n"
        "keywords: pdf, word, docx, excel, xlsx, presentation, pptx, archive, zip, sqlite, database\n---\n\n"
        "1. Never use `read` on binary files. Process them ONLY via `py`.\n"
        "2. Libraries: Excel -> `openpyxl`; Word -> `python-docx`; PDF read -> `pypdf`; PDF write -> `fpdf2`; PPTX -> `python-pptx`; DB -> `sqlite3`; ZIP -> `zipfile`.\n"
        "3. Save output files in `/` (e.g. `/report.xlsx`) and provide `[Download](/files/report.xlsx)`.\n"
    ),
    "research": (
        "---\nname: research\ndescription: Searching fresh facts, documentation and web pages.\n"
        "keywords: search, google, internet, docs, documentation, news, weather, github, pypi\n---\n\n"
        "1. Search via `web_search` (2-4 concise keywords). Check snippets first.\n"
        "2. Call `fetch_url` on top 1-2 URLs ONLY if snippets lack exact details.\n"
    ),
    "data": (
        "---\nname: data\ndescription: Analyzing CSV/JSON datasets and statistics in Python.\n"
        "keywords: csv, json, dataset, analytics, statistics, pandas, report\n---\n\n"
        "1. Inspect structure first using `read(path, 1, 30)` or `sh('head -n 20 /file.csv')`.\n"
        "2. Process data via `py` (`csv`, `json`, or `pandas`).\n"
    ),
    "shell": (
        "---\nname: shell\ndescription: Finding files, filtering text and managing directories inside /.\n"
        "keywords: find file, list files, folder, directory, grep, size\n---\n\n"
        "1. Prefer `tree` and `file_ops` for file management, or `sh` for Unix text pipelines (`grep`, `sort`, `uniq`, `wc`, `sed`).\n"
        "2. Never run `python` or `bash` inside `sh` — use `py`.\n"
    ),
}


def ensure_default_skills() -> None:
    if any(SKILLS_DIR.glob("*/SKILL.md")) or any(SKILLS_DIR.glob("*.md")):
        return
    for name, content in DEFAULT_SKILL_FILES.items():
        d = SKILLS_DIR / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(content, encoding="utf-8")


def _parse_skill_file(md_file: Path, default_name: str) -> dict:
    raw = md_file.read_text(encoding="utf-8", errors="replace").strip()
    meta = {"name": default_name, "description": "", "keywords": []}
    body = raw
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) == 3:
            header, body = parts[1], parts[2].strip()
            for line in header.splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    k, v = k.strip().lower(), v.strip()
                    if k == "keywords":
                        meta["keywords"] = [w.strip().lower() for w in v.split(",") if w.strip()]
                    elif k in ("name", "description"):
                        meta[k] = v
    return {
        "name": meta["name"],
        "description": meta["description"],
        "keywords": meta["keywords"],
        "body": body,
        "raw": raw,
        "path": str(md_file.relative_to(ROOT_DIR).as_posix()),
    }


def load_all_skills() -> dict[str, dict]:
    ensure_default_skills()
    result: dict[str, dict] = {}
    for md_file in sorted(SKILLS_DIR.glob("*.md")):
        item = _parse_skill_file(md_file, md_file.stem)
        result[item["name"]] = item
    for md_file in sorted(SKILLS_DIR.glob("*/SKILL.md")):
        item = _parse_skill_file(md_file, md_file.parent.name)
        result[item["name"]] = item
    return result


RUNTIME_CONFIG_SCHEMA = RUNTIME_CONFIG_META
get_runtime_config = load_runtime_config
