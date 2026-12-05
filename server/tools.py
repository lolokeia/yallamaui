"""Agent tools registry with granular permission mapping, smart path hints, and hardened Python sandbox."""
import re
import ast
import sys
import json
import difflib
import subprocess
from pathlib import Path
from typing import Dict, Any, Optional, List, Callable

from . import config
from . import agent_io
from .mini_shell import MiniShell

TOOLS_SCHEMA: Dict[str, Dict[str, Any]] = {}
_TOOL_HANDLERS: Dict[str, Callable[..., Any]] = {}

_BINARY_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico",
    ".mp4", ".webm", ".mov", ".mkv", ".avi", ".mp3", ".wav", ".ogg",
    ".pdf", ".docx", ".xlsx", ".pptx", ".zip", ".tar", ".gz", ".7z", ".rar",
    ".exe", ".bin", ".gguf", ".pt", ".onnx", ".db", ".sqlite",
}


def register_tool(
    name: str,
    label_key: str,
    description: str,
    parameters: Dict[str, Any],
    required: Optional[List[str]] = None,
    permission: Optional[str] = None,
):
    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        TOOLS_SCHEMA[name] = {
            "label_key": label_key,
            "description": description,
            "required": required or [],
            "parameters": parameters,
            "permission": permission,
        }
        _TOOL_HANDLERS[name] = fn
        return fn
    return decorator


def _sanitize_paths(text: str, sandbox_dir: Optional[str] = None) -> str:
    if not text:
        return text
    bases = [
        str(config.WORKSPACE_DIR.resolve()),
        str(config.USERS_WS_DIR.resolve()),
        str(config.CUSTOM_WS_DIR.resolve()),
        str(config.ROOT_DIR.resolve()),
    ]
    if sandbox_dir:
        bases.insert(0, str(Path(sandbox_dir).resolve()))
    for b in bases:
        for variant in (b, b.replace("\\", "/")):
            text = text.replace(variant + "\\", "/").replace(variant + "/", "/").replace(variant, "/")
    return text


def _to_vpath(rel_path: str, sandbox_dir: Optional[str] = None) -> str:
    real_target = Path(agent_io._resolve_safe(rel_path, sandbox_dir))
    return agent_io._vpath(str(real_target), sandbox_dir)
def _snapshot_files(sandbox_dir: Optional[str] = None) -> Dict[str, float]:
    base = Path(agent_io._base_dir(sandbox_dir))
    snap: Dict[str, float] = {}
    for p in base.rglob("*"):
        if p.is_file():
            try:
                vp = agent_io._vpath(str(p), sandbox_dir)
                snap[vp] = p.stat().st_mtime
            except OSError:
                pass
    return snap


def _check_ast_safety(code: str, forbidden_mods: set, forbidden_calls: set) -> Optional[str]:
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return f"SyntaxError: {e}"
    blocked_attrs = {
        "__subclasses__", "__bases__", "__base__", "__mro__",
        "__globals__", "__builtins__", "__code__", "__class__", "__dict__",
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mod = alias.name.split(".")[0]
                if mod in forbidden_mods:
                    return f"Import '{alias.name}' is forbidden in sandbox. Use open() or agent_io."
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.module.split(".")[0] in forbidden_mods:
                return f"Import from '{node.module}' is forbidden in sandbox."
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in forbidden_calls:
                return f"Call '{node.func.id}()' is forbidden in sandbox."
        elif isinstance(node, ast.Attribute):
            if node.attr in blocked_attrs:
                return f"Access to attribute '{node.attr}' is forbidden in sandbox."
    return None

def _fix_surrogates(text: str) -> str:
    if not text:
        return text
    try:
        return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    except Exception:
        return text.encode("utf-8", "replace").decode("utf-8")


def _run_python_subprocess(
    code: str,
    argv: List[str],
    stdin_text: str = "",
    timeout: int = 60,
    sandbox_dir: Optional[str] = None,
) -> tuple[int, str, str]:
    code = _fix_surrogates(code)
    stdin_text = _fix_surrogates(stdin_text)

    rt = config.load_runtime_config()
    forbidden_mods = set(rt.get("forbidden_modules", []))
    forbidden_calls = set(rt.get("forbidden_calls", []))

    err_msg = _check_ast_safety(code, forbidden_mods, forbidden_calls)
    if err_msg:
        return 1, "", err_msg

    ws_path = str(Path(sandbox_dir).resolve()) if sandbox_dir else str(config.WORKSPACE_DIR.resolve())
    mpl_dir = config.PIP_CACHE_DIR / "mpl_config"
    mpl_dir.mkdir(parents=True, exist_ok=True)

    runner = (
        "import sys, site, json, re, math, csv, io, datetime, builtins\n"
        "from os.path import abspath as os_path_abspath\n"
        "if hasattr(sys.stdout, 'reconfigure'): sys.stdout.reconfigure(encoding='utf-8', errors='replace')\n"
        "if hasattr(sys.stderr, 'reconfigure'): sys.stderr.reconfigure(encoding='utf-8', errors='replace')\n"
        f"site.addsitedir({json.dumps(str(config.DEPS_DIR))})\n"
        f"sys.path.insert(0, {json.dumps(str(config.SERVER_DIR))})\n"
        "import agent_io\n"
        f"agent_io.set_workspace_dir({json.dumps(ws_path)})\n"
        f"ARGV = {json.dumps(argv)}\n"
        f"stdin = _ = {json.dumps(stdin_text)}\n"
        f"code = {json.dumps(code)}\n"
        f"forbidden_mods = {json.dumps(list(forbidden_mods))}\n"
        f"forbidden_calls = {json.dumps(list(forbidden_calls))}\n"
        f"deps_dir = {json.dumps(str(config.DEPS_DIR.resolve()))}\n"
        f"mpl_dir = {json.dumps(str(mpl_dir.resolve()))}\n"
        "sys_prefix = os_path_abspath(sys.base_prefix)\n"
        "orig_import = builtins.__import__\n"
        "orig_open = builtins.open\n"
        "def safe_import(name, globals=None, locals=None, fromlist=(), level=0):\n"
        "    if level > 0 or name.split('.')[0] in forbidden_mods:\n"
        "        raise ImportError(f\"Import '{name}' is forbidden in sandbox.\")\n"
        "    return orig_import(name, globals, locals, fromlist, level)\n"
        "def sandbox_open(file, mode='r', *args, **kwargs):\n"
        "    if isinstance(file, str):\n"
        "        real_f = os_path_abspath(file)\n"
        "        is_read_only = ('w' not in mode and 'a' not in mode and 'x' not in mode and '+' not in mode)\n"
        "        if is_read_only and (real_f.startswith(deps_dir) or real_f.startswith(mpl_dir) or real_f.startswith(sys_prefix)):\n"
        "            return orig_open(real_f, mode, *args, **kwargs)\n"
        "        file = agent_io._resolve_safe(file)\n"
        "    return orig_open(file, mode, *args, **kwargs)\n"
        "builtins.open = sandbox_open\n"
        "safe_b = {k: getattr(builtins, k) for k in dir(builtins) if not k.startswith('_') and k not in forbidden_calls}\n"
        "safe_b['__import__'] = safe_import\n"
        "safe_b['__build_class__'] = builtins.__build_class__\n"
        "safe_b['__name__'] = '__main__'\n"
        "env = {'__builtins__': safe_b, 'agent_io': agent_io, 'json': json, 're': re, 'math': math, 'csv': csv, 'io': io, 'datetime': datetime, 'ARGV': ARGV, 'stdin': stdin, '_': _}\n"
        "exec(compile(code, '<agent_script>', 'exec'), env, env)\n"
    )

    env_vars = {
        "AGENT_SANDBOX_DIR": ws_path,
        "PYTHONIOENCODING": "utf-8",
        "MPLCONFIGDIR": str(mpl_dir),
    }

    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-c", runner],
            cwd=ws_path,
            env=env_vars,
            input=stdin_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return proc.returncode, _sanitize_paths(proc.stdout, ws_path), _sanitize_paths(proc.stderr, ws_path)
    except subprocess.TimeoutExpired:
        return 1, "", f"TimeoutError: execution exceeded {timeout}s limit."
    except Exception as e:
        return 1, "", _sanitize_paths(str(e), ws_path)
@register_tool(
    name="tree",
    label_key="tool-tree",
    description="List directory tree inside sandbox / with file sizes.",
    permission="ws.read",
    parameters={
        "path": {"type": "string", "description": "Directory path inside /, default '/'"},
        "depth": {"type": "integer", "description": "Max recursion depth, default 2"},
    },
)
def tree(path: str = "/", depth: int = 2, sandbox_dir: Optional[str] = None) -> str:
    root = Path(agent_io._resolve_safe(path or "/", sandbox_dir))
    if not root.exists():
        return f"Error: directory not found: {path}"
    if root.is_file():
        return f"Error: '{path}' is a file, not a directory. Use read(path='{path}')."
    max_d = max(1, min(5, int(depth or 2)))
    lines: List[str] = [f"Tree {agent_io._vpath(str(root), sandbox_dir)}:"]

    def _walk(cur: Path, level: int, prefix: str) -> None:
        if level > max_d:
            return
        entries = sorted(cur.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        for idx, entry in enumerate(entries):
            is_last = idx == len(entries) - 1
            branch = "└── " if is_last else "├── "
            if entry.is_dir():
                lines.append(f"{prefix}{branch}{entry.name}/")
                _walk(entry, level + 1, prefix + ("    " if is_last else "│   "))
            else:
                sz = entry.stat().st_size
                lines.append(f"{prefix}{branch}{entry.name} ({sz} B)")

    _walk(root, 1, "")
    return "\n".join(lines) if len(lines) > 1 else f"Directory {agent_io._vpath(str(root), sandbox_dir)} is empty."


@register_tool(
    name="read",
    label_key="tool-read",
    description="Read text file with 1-based line numbers.",
    required=["path"],
    permission="ws.read",
    parameters={
        "path": {"type": "string", "description": "File path inside /, e.g. /script.py"},
        "start_line": {"type": "integer", "description": "1-based start line"},
        "end_line": {"type": "integer", "description": "1-based end line"},
    },
)
def read(path: str, start_line: int = 1, end_line: Optional[int] = None, sandbox_dir: Optional[str] = None) -> str:
    max_out = int(config.load_runtime_config().get("max_tool_output", 16000))
    vp = _to_vpath(path, sandbox_dir)
    if not agent_io.exists(vp, sandbox_dir):
        return f"Error: file not found: {vp}"
    ext = Path(vp).suffix.lower()
    if ext in _BINARY_EXTS:
        sz = agent_io.file_size(vp, sandbox_dir)
        return f"Error: '{vp}' is a binary file ({ext}, {sz} bytes). Do not use `read`; inspect it via `py` with an appropriate library."
    lines = agent_io.read_text(vp, sandbox_dir=sandbox_dir).splitlines()
    s = max(1, int(start_line or 1))
    e = len(lines) if end_line is None else min(int(end_line), len(lines))
    numbered = [f"{idx}\t{lines[idx - 1]}" for idx in range(s, e + 1)]
    body = "\n".join(numbered)[:max_out]
    return f"File: {vp} (lines {s}..{e} of {len(lines)})\n{body}"


@register_tool(
    name="write",
    label_key="tool-write",
    description="Create, overwrite, or append text to a file inside /.",
    required=["path", "content"],
    permission="ws.write",
    parameters={
        "path": {"type": "string", "description": "Target file path inside /"},
        "content": {"type": "string", "description": "Text content to write"},
        "mode": {"type": "string", "enum": ["overwrite", "append"], "description": "Write mode"},
    },
)
def write(path: str, content: str, mode: str = "overwrite", sandbox_dir: Optional[str] = None) -> str:
    vp = _to_vpath(path, sandbox_dir)
    if mode == "append" and agent_io.exists(vp, sandbox_dir):
        return agent_io.append_text(vp, content, sandbox_dir=sandbox_dir)
    return agent_io.write_text(vp, content, sandbox_dir=sandbox_dir)
@register_tool(
    name="edit_lines",
    label_key="tool-edit-lines",
    description="Replace lines [start_line..end_line] (1-based inclusive) in a text file with new_content.",
    required=["path", "start_line", "end_line", "new_content"],
    permission="ws.write",
    parameters={
        "path": {"type": "string", "description": "Target file path inside /"},
        "start_line": {"type": "integer", "description": "1-based start line to replace"},
        "end_line": {"type": "integer", "description": "1-based end line to replace"},
        "new_content": {"type": "string", "description": "Replacement text block"},
    },
)
def edit_lines(path: str, start_line: int, end_line: int, new_content: str, sandbox_dir: Optional[str] = None) -> str:
    vp = _to_vpath(path, sandbox_dir)
    if not agent_io.exists(vp, sandbox_dir):
        return f"Error: file not found: {vp}"
    lines = agent_io.read_text(vp, sandbox_dir=sandbox_dir).splitlines()
    s = int(start_line)
    e = int(end_line)
    if s < 1 or e < s or e > len(lines):
        return f"Error: invalid line range {s}..{e} for file with {len(lines)} lines."
    replacement = new_content.splitlines()
    updated = lines[:s - 1] + replacement + lines[e:]
    agent_io.write_text(vp, "\n".join(updated) + ("\n" if updated else ""), sandbox_dir=sandbox_dir)
    return f"Updated {vp}: replaced lines {s}..{e} (now {len(updated)} lines total)."


@register_tool(
    name="patch",
    label_key="tool-patch",
    description="Replace an exact unique substring inside a file.",
    required=["path", "search", "replace"],
    permission="ws.write",
    parameters={
        "path": {"type": "string", "description": "Target file path inside /"},
        "search": {"type": "string", "description": "Exact existing snippet"},
        "replace": {"type": "string", "description": "Replacement snippet"},
    },
)
def patch(path: str, search: str, replace: str, sandbox_dir: Optional[str] = None) -> str:
    vp = _to_vpath(path, sandbox_dir)
    if not agent_io.exists(vp, sandbox_dir):
        return f"Error: file not found: {vp}"
    content = agent_io.read_text(vp, sandbox_dir=sandbox_dir)
    count = content.count(search)
    if count == 0:
        lines = content.splitlines()
        first_search = (search.splitlines() or [""])[0].strip()
        closest = difflib.get_close_matches(first_search, lines, n=2, cutoff=0.45)
        hint = f" Closest lines: {closest}" if closest else ""
        preview = "\n".join(f"{i+1}\t{l}" for i, l in enumerate(lines[:30]))
        return f"Error: snippet not found in {vp}.{hint}\nFile head:\n{preview}"
    if count > 1:
        return f"Error: snippet matched {count} times in {vp}. Include surrounding lines for uniqueness."
    return agent_io.replace_in_file(vp, search, replace, count=1, sandbox_dir=sandbox_dir)


@register_tool(
    name="file_ops",
    label_key="tool-file-ops",
    description="Manage files and directories inside / (action: mkdir, move, copy, delete).",
    required=["action", "src"],
    permission="ws.write",
    parameters={
        "action": {"type": "string", "enum": ["mkdir", "move", "copy", "delete"], "description": "Operation type"},
        "src": {"type": "string", "description": "Source path inside /"},
        "dst": {"type": "string", "description": "Destination path for move/copy"},
    },
)
def file_ops(action: str, src: str, dst: Optional[str] = None, sandbox_dir: Optional[str] = None) -> str:
    act = (action or "").strip().lower()
    if act == "mkdir":
        return agent_io.make_dir(src, sandbox_dir=sandbox_dir)
    if act == "move":
        if not dst:
            return "Error: 'dst' is required for move."
        return agent_io.move_path(src, dst, sandbox_dir=sandbox_dir)
    if act == "copy":
        if not dst:
            return "Error: 'dst' is required for copy."
        return agent_io.copy_path(src, dst, sandbox_dir=sandbox_dir)
    if act == "delete":
        vp = _to_vpath(src, sandbox_dir)
        real_p = Path(agent_io._resolve_safe(vp, sandbox_dir))
        if not real_p.exists():
            return f"Error: path not found: {vp}"
        if real_p.is_dir():
            return agent_io.remove_dir(vp, recursive=True, sandbox_dir=sandbox_dir)
        return agent_io.delete_file(vp, sandbox_dir=sandbox_dir)
    return f"Error: unknown action '{action}'. Use mkdir, move, copy, or delete."
@register_tool(
    name="sh",
    label_key="tool-sh",
    description="Run Unix-like text/file pipeline inside / (grep, head, tail, wc, sort, uniq, sed, cat, ls, find).",
    required=["cmd"],
    permission="tools.code_exec",
    parameters={
        "cmd": {"type": "string", "description": "Shell command or pipeline"},
        "timeout": {"type": "integer", "description": "Timeout in seconds"},
    },
)
def sh(cmd: str, timeout: Optional[int] = None, sandbox_dir: Optional[str] = None) -> Dict[str, Any]:
    rt = config.load_runtime_config()
    t_out = int(timeout or rt.get("tool_timeout", 60))
    max_out = int(rt.get("max_tool_output", 16000))
    shell = MiniShell(lambda p: _to_vpath(p, sandbox_dir), lambda s: _sanitize_paths(s, sandbox_dir), sandbox_dir)
    res = shell.run(cmd, timeout=t_out)
    for k in ("stdout", "stderr"):
        if len(res[k]) > max_out:
            res[k] = res[k][:max_out] + "\n... [truncated]"
    return res


@register_tool(
    name="py",
    label_key="tool-py",
    description="Execute Python code inline or run a .py file inside sandbox /.",
    permission="tools.code_exec",
    parameters={
        "code": {"type": "string", "description": "Python source code to execute"},
        "file": {"type": "string", "description": "Path to .py file inside /, e.g. /script.py"},
        "args": {"type": "array", "items": {"type": "string"}, "description": "CLI arguments passed as ARGV"},
    },
)
def py(
    code: Optional[str] = None,
    file: Optional[str] = None,
    args: Optional[List[str]] = None,
    sandbox_dir: Optional[str] = None,
) -> Dict[str, Any]:
    rt = config.load_runtime_config()
    t_out = int(rt.get("tool_timeout", 60))
    max_out = int(rt.get("max_tool_output", 16000))
    vp = "<inline>"
    if file:
        vp = _to_vpath(file, sandbox_dir)
        if not vp.endswith(".py"):
            return {"exit_code": 1, "stdout": "", "stderr": "File must have .py extension."}
        if not agent_io.exists(vp, sandbox_dir):
            return {"exit_code": 1, "stdout": "", "stderr": f"File not found: {vp}"}
        code = agent_io.read_text(vp, sandbox_dir=sandbox_dir)
    if not code:
        return {"exit_code": 1, "stdout": "", "stderr": "Provide either 'code' or 'file'."}

    before = _snapshot_files(sandbox_dir)
    argv = [vp] + [str(a) for a in (args or [])]
    exit_code, out, err = _run_python_subprocess(code, argv, timeout=t_out, sandbox_dir=sandbox_dir)
    after = _snapshot_files(sandbox_dir)

    changed = sorted(k for k, mtime in after.items() if k not in before or before[k] != mtime)
    if changed:
        note = f"\n[Sandbox files created/updated: {', '.join(changed)}]"
        out = (out.rstrip() + note).strip()

    return {"exit_code": exit_code, "stdout": out[:max_out], "stderr": err[:max_out]}


def search_searxng_raw(query: str, host: str, port: int, max_results: int = 5) -> List[Dict[str, str]]:
    import urllib.request, urllib.parse
    base = host.strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        base = f"http://{base}:{port}"
    url = f"{base}/search?q={urllib.parse.quote(query)}&format=json"
    req = urllib.request.Request(url, headers={"User-Agent": "YAllamaUI/2.0"})
    with urllib.request.urlopen(req, timeout=6) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    results = data.get("results", [])[:max_results]
    return [
        {
            "title": str(r.get("title") or ""),
            "url": str(r.get("url") or ""),
            "content": str(r.get("content") or "")[:450],
        }
        for r in results
    ]
@register_tool(
    name="web_search",
    label_key="tool-web-search",
    description="Search the web using 2-4 concise keywords.",
    required=["query"],
    permission="tools.web",
    parameters={"query": {"type": "string", "description": "Search query"}},
)
def web_search(query: str) -> str:
    rt = config.load_runtime_config()
    clean_q = query.replace("-", " ").strip()
    max_res = int(rt.get("searxng_max_results", 5))
    errors = []

    if rt.get("searxng_enabled", True):
        try:
            host = str(rt.get("searxng_host") or "127.0.0.1")
            port = int(rt.get("searxng_port") or 8888)
            results = search_searxng_raw(clean_q, host, port, max_results=max_res)
            if results:
                return "\n\n".join(
                    f"{i}. {r['title']}\n   URL: {r['url']}\n   {r['content']}"
                    for i, r in enumerate(results, 1)
                )
            errors.append("SearXNG: 0 results")
        except Exception as e:
            errors.append(f"SearXNG unavailable ({e})")

    if rt.get("searxng_fallback_ddg", True):
        if str(config.DEPS_DIR) not in sys.path:
            sys.path.insert(0, str(config.DEPS_DIR))
        for mod_name in ("ddgs", "duckduckgo_search"):
            try:
                mod = __import__(mod_name)
                results = list(mod.DDGS().text(clean_q, max_results=max_res))
                if results:
                    return "\n\n".join(
                        f"{i}. {r.get('title', '')}\n   URL: {r.get('href', '')}\n   {(r.get('body') or '')[:450]}"
                        for i, r in enumerate(results, 1)
                    )
                errors.append(f"{mod_name}: 0 results")
            except Exception as e:
                errors.append(f"{mod_name}: {e}")

    return f"No search results found. Details: {'; '.join(errors) or 'search providers disabled'}"


@register_tool(
    name="fetch_url",
    label_key="tool-fetch-url",
    description="Download and extract clean text from a URL.",
    required=["url"],
    permission="tools.web",
    parameters={"url": {"type": "string", "description": "Full HTTP/HTTPS URL"}},
)
def fetch_url(url: str) -> str:
    import urllib.request, html
    max_out = min(6000, int(config.load_runtime_config().get("max_tool_output", 16000)))
    if "github.com" in url and "/blob/" in url:
        url = url.replace("https://github.com", "https://githubusercontent.com").replace("/blob/", "/")

    if str(config.DEPS_DIR) not in sys.path:
        sys.path.insert(0, str(config.DEPS_DIR))

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})

        import urllib.request, urllib.parse, html, socket, ipaddress
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return "Error: only http/https URLs are allowed."
        host_low = parsed.hostname.lower()
        if host_low in ("localhost", "localhost.localdomain"):
            return "Error: access to local/private network addresses is forbidden."
        try:
            for info in socket.getaddrinfo(host_low, None):
                ip = ipaddress.ip_address(info[4][0])
                if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                    return "Error: access to local/private network addresses is forbidden."
        except Exception:
            return "Error: could not resolve hostname."

        with urllib.request.urlopen(req, timeout=15) as resp:
            charset = resp.headers.get_content_charset() or "utf-8"
            raw_html = resp.read().decode(charset, errors="replace")

        try:
            import trafilatura
            extracted = trafilatura.extract(raw_html, include_tables=True, include_links=False, no_fallback=False)
            if extracted and len(extracted.strip()) > 120:
                return extracted.strip()[:max_out]
        except ImportError:
            pass

        cleaned = re.sub(
            r"<(script|style|noscript|nav|footer|header|aside|form|svg|iframe).*?>.*?</\1>",
            " ",
            raw_html,
            flags=re.S | re.I,
        )
        text = html.unescape(re.sub(r"<[^>]+>", " ", cleaned))
        lines = [re.sub(r"[ \t]+", " ", l).strip() for l in text.splitlines()]
        useful = [l for l in lines if len(l) >= 4 and (any(c.isdigit() for c in l) or len(l.split()) >= 3)]
        return "\n".join(list(dict.fromkeys(useful)))[:max_out]
    except Exception as e:
        return f"Error fetching URL: {e}"


@register_tool(
    name="pip_install",
    label_key="tool-pip",
    description="Install a Python package into sandbox dependencies.",
    required=["package"],
    permission="tools.pip",
    parameters={"package": {"type": "string", "description": "PyPI package name"}},
)
def pip_install(package: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.\-\[\]=<>,]+", package):
        return "Error: invalid package name."
    try:
        proc = subprocess.run(
            [
                sys.executable, "-m", "pip", "install", "--quiet",
                "--cache-dir", str(config.PIP_CACHE_DIR),
                "--target", str(config.DEPS_DIR),
                package,
            ],
            capture_output=True, text=True, timeout=180,
        )
        if proc.returncode == 0:
            return f"Installed: {package}"
        return _sanitize_paths(f"Install error: {proc.stderr[-1000:]}")
    except Exception as e:
        return _sanitize_paths(f"Pip error: {e}")


@register_tool(
    name="use_skill",
    label_key="tool-skill",
    description="Load specialized instructions for a task domain before executing it.",
    required=["name"],
    permission=None,
    parameters={"name": {"type": "string", "description": "Skill name"}},
)
def use_skill(name: str) -> str:
    skills_map = config.load_all_skills()
    key = (name or "").strip()
    if key in skills_map:
        return f"SKILL [{key}]:\n{skills_map[key]['body']}"
    return f"Error: skill '{key}' not found. Available: {', '.join(skills_map.keys())}"


def normalize_tool_args(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(args, dict):
        return {}
    if name == "sh" and "cmd" not in args:
        args["cmd"] = args.pop("command", args.pop("script", ""))
    elif name == "py" and "code" not in args and "file" not in args:
        args["code"] = args.pop("script", args.pop("python", ""))
    elif name in ("read", "write", "patch", "edit_lines") and "path" not in args:
        args["path"] = args.pop("file", args.pop("file_path", args.pop("filename", "")))
    elif name == "web_search" and "query" not in args:
        args["query"] = args.pop("q", args.pop("search", ""))
    elif name == "use_skill" and "name" not in args:
        args["name"] = args.pop("skill", args.pop("skill_name", ""))
    return args


def dispatch_tool(
    name: str,
    args: Dict[str, Any],
    sandbox_dir: Optional[str] = None,
    user_permissions: Optional[List[str]] = None,
) -> Any:
    schema = TOOLS_SCHEMA.get(name)
    handler = _TOOL_HANDLERS.get(name)
    if not schema or not handler:
        return f"Error: unknown tool '{name}'."

    req_perm = schema.get("permission")
    if req_perm and user_permissions is not None and req_perm not in user_permissions:
        return f"Error: permission '{req_perm}' is denied for your account."

    clean_args = normalize_tool_args(name, dict(args))
    allowed_params = set(schema["parameters"].keys())
    filtered = {k: v for k, v in clean_args.items() if k in allowed_params}

    try:
        if "sandbox_dir" in handler.__code__.co_varnames:
            return handler(**filtered, sandbox_dir=sandbox_dir)
        return handler(**filtered)
    except Exception as e:
        return _sanitize_paths(f"Error executing {name}: {e}", sandbox_dir)
