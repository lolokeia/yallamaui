"""GitHub Releases self-updater (preserves user data, models, presets, and secrets)."""
import io
import json
import shutil
import zipfile
import urllib.request
from pathlib import Path

from . import config

GITHUB_REPO = "lolokeia/yallamaui"
LATEST_RELEASE_API = f"https://github.com/{GITHUB_REPO}/releases/latest"

PROTECTED_TOP_LEVEL = {
    "users.json",
    "presets.json",
    "runtime_config.json",
    ".secret_key",
    "stats.db",
    "stats.db-wal",
    "stats.db-shm",
    "chats",
    "models",
    "llama",
    "agent",
    "agent_users",
    "agent_custom",
    "pip",
    "skills",
    "plugins",
    ".venv",
    "venv",
    ".git",
}


def _parse_ver(v: str) -> tuple[int, ...]:
    clean = (v or "").strip().lstrip("vV").split("-")[0]
    parts = []
    for p in clean.split("."):
        try:
            parts.append(int(p))
        except ValueError:
            parts.append(0)
    return tuple(parts)


import urllib.error


def check_for_updates() -> dict:
    current_ver = config.get_app_version()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler())
    req = urllib.request.Request(
        LATEST_RELEASE_API,
        headers={"User-Agent": "YAllamaUI-Updater", "Accept": "application/vnd.github+json"},
    )
    try:
        with opener.open(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {
                "current_version": current_ver,
                "latest_version": current_ver,
                "has_update": False,
                "release_name": "No published releases yet",
                "notes": "Repository has no published GitHub releases yet.",
                "published_at": "",
                "download_url": "",
                "html_url": f"https://github.com{GITHUB_REPO}/releases",
            }
        raise RuntimeError(f"GitHub HTTP {e.code}: {e.reason}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Network/DNS error reaching GitHub ({e.reason}). Check internet or proxy.")



def apply_update(download_url: str) -> dict:
    allowed_prefixes = (
        f"https://github.com/{GITHUB_REPO}/",
        f"https://github.com/{GITHUB_REPO}/",
        "https://github.com",
        "https://githubusercontent.com",
    )
    if not download_url or not download_url.startswith(allowed_prefixes):
        raise ValueError("Untrusted update download URL")

    req = urllib.request.Request(download_url, headers={"User-Agent": "YAllamaUI-Updater"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw_bytes = resp.read()

    updated_files = 0
    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
        names = [n for n in zf.namelist() if not n.endswith("/")]
        if not names:
            raise RuntimeError("Downloaded archive is empty")

        first_parts = {n.split("/", 1)[0] for n in names}
        strip_prefix = ""
        if len(first_parts) == 1:
            candidate = next(iter(first_parts))
            if candidate not in {"server", "web"}:
                strip_prefix = candidate + "/"

        for member in names:
            rel_str = member[len(strip_prefix):] if (strip_prefix and member.startswith(strip_prefix)) else member
            if not rel_str:
                continue
            rel_path = Path(rel_str)
            if rel_path.is_absolute() or ".." in rel_path.parts:
                continue
            if rel_path.parts[0] in PROTECTED_TOP_LEVEL:
                continue

            dest = config.ROOT_DIR / rel_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member) as src, open(dest, "wb") as dst:
                shutil.copyfileobj(src, dst)
            updated_files += 1

    return {"ok": True, "updated_files": updated_files}
