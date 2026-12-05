"""Thread-safe virtual filesystem I/O inside user sandbox root /."""
import csv
import json
import os
import re
import shutil
from contextvars import ContextVar
from typing import Optional

try:
    from . import config
except ImportError:
    import config  # type: ignore

_MAX_FILE_BYTES = 20 * 1024 * 1024
_CURRENT_SANDBOX: ContextVar[Optional[str]] = ContextVar("current_sandbox", default=None)


def set_workspace_dir(path) -> None:
    _CURRENT_SANDBOX.set(str(path) if path else None)


def _base_dir(sandbox_dir: Optional[str] = None) -> str:
    d = sandbox_dir or _CURRENT_SANDBOX.get() or os.environ.get("AGENT_SANDBOX_DIR") or str(config.WORKSPACE_DIR)
    real = os.path.realpath(d)
    os.makedirs(real, exist_ok=True)
    return real


def _vpath(real_path: str, sandbox_dir: Optional[str] = None) -> str:
    base = _base_dir(sandbox_dir)
    rel = os.path.relpath(real_path, base)
    return "/" if rel == "." else "/" + rel.replace("\\", "/")


def _resolve_safe(rel_path: str, sandbox_dir: Optional[str] = None) -> str:
    base = _base_dir(sandbox_dir)
    if not rel_path or rel_path in ("/", "."):
        return base
    clean = str(rel_path).replace("\\", "/").lstrip("/")
    if not clean or re.match(r"^[A-Za-z]:", clean):
        raise PermissionError(f"Invalid path: {rel_path}")
    full_path = os.path.realpath(os.path.join(base, clean))
    if not (full_path == base or full_path.startswith(base + os.sep)):
        raise PermissionError(f"Access outside sandbox / is denied: {rel_path}")
    return full_path


def make_dir(path: str, sandbox_dir: Optional[str] = None) -> str:
    target = _resolve_safe(path, sandbox_dir)
    os.makedirs(target, exist_ok=True)
    return f"Directory created: {_vpath(target, sandbox_dir)}"


def remove_dir(path: str, recursive: bool = False, sandbox_dir: Optional[str] = None) -> str:
    base = _base_dir(sandbox_dir)
    target = _resolve_safe(path, sandbox_dir)
    if target == base:
        raise PermissionError("Cannot remove root directory /.")
    if recursive:
        shutil.rmtree(target)
    else:
        os.rmdir(target)
    return f"Directory removed: {_vpath(target, sandbox_dir)}"


def move_path(src: str, dst: str, sandbox_dir: Optional[str] = None) -> str:
    base = _base_dir(sandbox_dir)
    s = _resolve_safe(src, sandbox_dir)
    d = _resolve_safe(dst, sandbox_dir)
    if s == base:
        raise PermissionError("Cannot move root directory /.")
    os.makedirs(os.path.dirname(d) or base, exist_ok=True)
    shutil.move(s, d)
    return f"Moved: {_vpath(s, sandbox_dir)} -> {_vpath(d, sandbox_dir)}"
def copy_path(src: str, dst: str, sandbox_dir: Optional[str] = None) -> str:
    base = _base_dir(sandbox_dir)
    s = _resolve_safe(src, sandbox_dir)
    d = _resolve_safe(dst, sandbox_dir)
    os.makedirs(os.path.dirname(d) or base, exist_ok=True)
    if os.path.isdir(s):
        shutil.copytree(s, d, dirs_exist_ok=True)
    else:
        shutil.copy2(s, d)
    return f"Copied: {_vpath(s, sandbox_dir)} -> {_vpath(d, sandbox_dir)}"


def delete_file(path: str, sandbox_dir: Optional[str] = None) -> str:
    base = _base_dir(sandbox_dir)
    target = _resolve_safe(path, sandbox_dir)
    if target == base:
        raise PermissionError("Cannot delete root directory /.")
    os.remove(target)
    return f"File deleted: {_vpath(target, sandbox_dir)}"


def exists(path: str, sandbox_dir: Optional[str] = None) -> bool:
    return os.path.exists(_resolve_safe(path, sandbox_dir))


def file_size(path: str, sandbox_dir: Optional[str] = None) -> int:
    return os.path.getsize(_resolve_safe(path, sandbox_dir))


def list_files(subdir: str = "/", sandbox_dir: Optional[str] = None) -> list[str]:
    target = _resolve_safe(subdir, sandbox_dir)
    return sorted(os.listdir(target))


def find_files(pattern: str = "*", subdir: str = "/", sandbox_dir: Optional[str] = None) -> list[str]:
    root = _resolve_safe(subdir, sandbox_dir)
    matches = []
    regex = re.compile(re.escape(pattern).replace(r"\*", ".*"))
    for dirpath, _, filenames in os.walk(root):
        for fn in filenames:
            if regex.fullmatch(fn):
                matches.append(_vpath(os.path.join(dirpath, fn), sandbox_dir))
    return sorted(matches)


def write_text(path: str, content: str, encoding: str = "utf-8", sandbox_dir: Optional[str] = None) -> str:
    base = _base_dir(sandbox_dir)
    data = content.encode(encoding)
    if len(data) > _MAX_FILE_BYTES:
        raise ValueError("File size limit exceeded (20 MB).")
    target = _resolve_safe(path, sandbox_dir)
    os.makedirs(os.path.dirname(target) or base, exist_ok=True)
    with open(target, "wb") as f:
        f.write(data)
    return f"Saved to {_vpath(target, sandbox_dir)} ({len(data)} bytes)"


def append_text(path: str, content: str, encoding: str = "utf-8", sandbox_dir: Optional[str] = None) -> str:
    base = _base_dir(sandbox_dir)
    target = _resolve_safe(path, sandbox_dir)
    os.makedirs(os.path.dirname(target) or base, exist_ok=True)
    with open(target, "a", encoding=encoding) as f:
        f.write(content)
    return f"Appended to {_vpath(target, sandbox_dir)}"


def read_text(path: str, encoding: str = "utf-8", sandbox_dir: Optional[str] = None) -> str:
    target = _resolve_safe(path, sandbox_dir)
    if os.path.getsize(target) > _MAX_FILE_BYTES:
        raise ValueError("File too large to read (> 20 MB).")
    with open(target, "r", encoding=encoding, errors="replace") as f:
        return f.read()


def replace_in_file(path: str, old: str, new: str, count: int = -1, sandbox_dir: Optional[str] = None) -> str:
    text = read_text(path, sandbox_dir=sandbox_dir)
    if old not in text:
        raise ValueError(f"Snippet not found in {path}")
    updated = text.replace(old, new) if count < 0 else text.replace(old, new, count)
    write_text(path, updated, sandbox_dir=sandbox_dir)
    return f"Updated {_vpath(_resolve_safe(path, sandbox_dir), sandbox_dir)}"


def write_bytes(path: str, data: bytes, sandbox_dir: Optional[str] = None) -> str:
    base = _base_dir(sandbox_dir)
    if len(data) > _MAX_FILE_BYTES:
        raise ValueError("File size limit exceeded (20 MB).")
    target = _resolve_safe(path, sandbox_dir)
    os.makedirs(os.path.dirname(target) or base, exist_ok=True)
    with open(target, "wb") as f:
        f.write(data)
    return f"Saved to {_vpath(target, sandbox_dir)} ({len(data)} bytes)"


def read_bytes(path: str, sandbox_dir: Optional[str] = None) -> bytes:
    target = _resolve_safe(path, sandbox_dir)
    if os.path.getsize(target) > _MAX_FILE_BYTES:
        raise ValueError("File too large to read (> 20 MB).")
    with open(target, "rb") as f:
        return f.read()


def write_json(path: str, obj, sandbox_dir: Optional[str] = None) -> str:
    return write_text(path, json.dumps(obj, ensure_ascii=False, indent=2), sandbox_dir=sandbox_dir)


def read_json(path: str, sandbox_dir: Optional[str] = None):
    return json.loads(read_text(path, sandbox_dir=sandbox_dir))


def write_csv(path: str, rows: list[list], header: list[str] | None = None, sandbox_dir: Optional[str] = None) -> str:
    base = _base_dir(sandbox_dir)
    target = _resolve_safe(path, sandbox_dir)
    os.makedirs(os.path.dirname(target) or base, exist_ok=True)
    with open(target, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        if header:
            writer.writerow(header)
        writer.writerows(rows)
    return f"CSV saved to {_vpath(target, sandbox_dir)}"
