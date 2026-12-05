"""FastAPI server for YAllamaUI: RBAC permissions, multi-provider presets, background SSE streaming, and user sandboxes."""
import os
import re
import time
import json
import hmac
import atexit
import shutil
import hashlib
import secrets
import asyncio
import threading
from pathlib import Path
from datetime import datetime
from typing import Optional, Dict, Any, List
from fastapi import FastAPI, HTTPException, Request, Response, Body, UploadFile, File, Form
from fastapi.responses import StreamingResponse, FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import config
from . import tools
from . import providers
from .llm_manager import LlamaProcessManager
from .storage import ChatStorage
from .engine import AgentEngine
from . import security, updater
from . import stats


app = FastAPI(title="YAllamaUI API", version=config.get_app_version())

llm_manager = LlamaProcessManager()
chat_storage = ChatStorage()

atexit.register(llm_manager.stop)

SECRET_KEY = config.AUTH_SECRET.encode("utf-8")


def _ensure_default_admin() -> None:
    users = config.load_users()
    if not users:
        users["admin"] = {
            "username": "admin",
            "role": "admin",
            "permissions": list(config.ALL_PERMISSIONS),
            "daily_limit": 0,
            "used_today": 0,
            "workspace_mode": "shared",
            "workspace_custom": "",
            "usage_date": datetime.now().date().isoformat(),
            "password_hash": config.hash_password(config.AUTH_PASSWORD),
            "created_at": datetime.now().isoformat(),
        }
        config.save_users(users)


_ensure_default_admin()



def get_token_username(token: Optional[str]) -> Optional[str]:
    username = security.verify_signed_token(token)
    if not username:
        return None
    return username if username in config.load_users() else None

@app.middleware("http")
async def csrf_and_security_headers(request: Request, call_next):
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.url.path != "/api/login":
        if request.headers.get("X-Requested-With") != "YAllamaUI":
            return Response(content='{"detail":"Missing CSRF header"}', status_code=403, media_type="application/json")
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "SAMEORIGIN"
    return resp


def get_current_user_rec(request: Request) -> dict:
    username = get_token_username(request.cookies.get("auth_token"))
    if not username:
        raise HTTPException(status_code=401, detail="Unauthorized")
    user_rec = config.load_users().get(username)
    if not user_rec:
        raise HTTPException(status_code=401, detail="Unauthorized")
    user_rec["_resolved_permissions"] = config.resolve_user_permissions(user_rec)
    return user_rec


def require_user(request: Request) -> str:
    return get_current_user_rec(request)["username"]


def require_perm(perm: str, request: Request) -> dict:
    rec = get_current_user_rec(request)
    if perm not in rec["_resolved_permissions"]:
        raise HTTPException(status_code=403, detail=f"Permission denied: {perm}")
    return rec


WEB_DIR = Path(config.WEB_DIR)
if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")
@app.get("/files/{filepath:path}")
async def serve_file(filepath: str, request: Request):
    rec = require_perm("ws.read", request)
    ws_root = config.get_user_workspace(rec)
    clean_rel = filepath.lstrip("/\\")
    target = (ws_root / clean_rel).resolve()
    if not target.is_file():
        alt = (ws_root / "files" / clean_rel).resolve()
        if alt.is_relative_to(ws_root) and alt.is_file():
            target = alt
    if not target.is_relative_to(ws_root) or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(str(target))


@app.post("/api/login")
async def login(request: Request, response: Response, data: dict = Body(...)):
    client_ip = request.client.host if request.client else "unknown"
    allowed, retry_after = security.login_limiter.check_allowed(client_ip)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed login attempts. Try again in {retry_after}s.",
        )

    username = (data.get("username") or "").strip().lower()
    password = data.get("password") or ""
    user_rec = config.load_users().get(username)
    if not user_rec or not config.verify_password(password, user_rec.get("password_hash", "")):
        security.login_limiter.record_failure(client_ip)
        raise HTTPException(status_code=401, detail="Invalid username or password")

    security.login_limiter.clear(client_ip)
    response.set_cookie(
        "auth_token",
        security.create_signed_token(username),
        httponly=True,
        samesite="lax",
        max_age=86400 * 7,
        secure=os.getenv("HTTPS", "").lower() == "true",
    )
    return {"status": "ok", "username": username, "role": user_rec.get("role", "user")}



@app.post("/api/logout")
async def logout(response: Response):
    response.delete_cookie("auth_token")
    return {"status": "ok"}


@app.get("/api/me")
async def get_me(request: Request):
    rec = get_current_user_rec(request)
    rt = config.load_runtime_config()
    used = int(rec.get("used_today", 0))
    u_in = int(rec.get("used_in_today", 0))
    u_cache = int(rec.get("used_cache_today", 0))
    u_out = int(rec.get("used_out_today", 0))
    if (u_in + u_cache + u_out) < used:
        u_in += used - (u_in + u_cache + u_out)

    p_in = float(rt.get("compare_price_in_1m_rub", 166.09))
    p_cache = float(rt.get("compare_price_cache_1m_rub", 8.30))
    p_out = float(rt.get("compare_price_out_1m_rub", 830.43))
    cost_rub = (u_in * p_in + u_cache * p_cache + u_out * p_out) / 1_000_000.0

    return {
        "username": rec["username"],
        "role": rec.get("role", "user"),
        "permissions": rec["_resolved_permissions"],
        "app_version": config.get_app_version(),
        "daily_limit": int(rec.get("daily_limit", 0)),
        "used_today": used,
        "used_in_today": u_in,
        "used_cache_today": u_cache,
        "used_out_today": u_out,
        "compare_model_name": rt.get("compare_model_name", "GPT-6.2 Sol"),
        "compare_cost_rub": round(cost_rub, 2),
        "workspace_mode": rec.get("workspace_mode", "shared"),
    }


@app.get("/api/meta")
async def get_system_meta(request: Request):
    require_user(request)
    return {
        "app_name": config.APP_NAME,
        "app_version": config.get_app_version(),
        "providers": providers.get_providers_metadata(),
        "permissions_schema": config.PERMISSIONS_SCHEMA,
        "role_templates": config.ROLE_TEMPLATES,
        "tools": [
            {
                "name": name,
                "label_key": item["label_key"],
                "description": item["description"],
                "permission": item.get("permission"),
            }
            for name, item in tools.TOOLS_SCHEMA.items()
        ],
    }


@app.get("/api/tools/list")
async def list_available_tools(request: Request):
    require_user(request)
    return [
        {
            "name": name,
            "label_key": item["label_key"],
            "description": item["description"],
            "permission": item.get("permission"),
        }
        for name, item in tools.TOOLS_SCHEMA.items()
    ]
@app.get("/api/admin/config")
async def get_admin_config(request: Request):
    require_perm("config.manage", request)
    return {
        "schema": config.RUNTIME_CONFIG_SCHEMA,
        "values": config.get_runtime_config(),
    }


@app.post("/api/admin/config")
async def update_admin_config(request: Request, data: dict = Body(...)):
    require_perm("config.manage", request)
    saved = config.save_runtime_config(data.get("values") or data)
    return {"status": "ok", "values": saved, "app_version": config.get_app_version()}


@app.post("/api/admin/searxng/test")
async def test_searxng_connection(request: Request, data: dict = Body(default={})):
    require_perm("config.manage", request)
    rt = config.load_runtime_config()
    host = str(data.get("searxng_host") or rt.get("searxng_host") or "127.0.0.1").strip()
    port = int(data.get("searxng_port") or rt.get("searxng_port") or 8888)
    query = str(data.get("query") or "python").strip()
    t0 = time.perf_counter()
    try:
        results = await asyncio.to_thread(tools.search_searxng_raw, query, host, port, 3)
        ms = round((time.perf_counter() - t0) * 1000)
        return {"status": "ok", "count": len(results), "latency_ms": ms}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"SearXNG test failed: {e}")


@app.get("/api/admin/skills")
async def get_admin_skills(request: Request):
    require_perm("config.manage", request)
    return config.load_all_skills()


@app.post("/api/admin/skills")
async def save_admin_skill(request: Request, data: dict = Body(...)):
    require_perm("config.manage", request)
    name = re.sub(r"[^a-zA-Z0-9_-]", "_", (data.get("name") or "").strip()).strip("_")
    if not name:
        raise HTTPException(status_code=400, detail="Invalid skill name")
    skill_dir = config.SKILLS_DIR / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(str(data.get("raw") or ""), encoding="utf-8")
    return {"status": "ok", "skills": config.load_all_skills()}


@app.delete("/api/admin/skills/{skill_name}")
async def delete_admin_skill(skill_name: str, request: Request):
    require_perm("config.manage", request)
    safe = re.sub(r"[^a-zA-Z0-9_-]", "_", skill_name)
    folder = config.SKILLS_DIR / safe
    flat = config.SKILLS_DIR / f"{safe}.md"
    if folder.is_dir():
        shutil.rmtree(folder)
    if flat.is_file():
        flat.unlink()
    return {"status": "ok", "skills": config.load_all_skills()}


@app.get("/api/users")
async def list_users_api(request: Request):
    require_perm("users.manage", request)
    return [
        {
            "username": u["username"],
            "role": u.get("role", "user"),
            "permissions": config.resolve_user_permissions(u),
            "daily_limit": int(u.get("daily_limit", 0)),
            "used_today": int(u.get("used_today", 0)),
            "workspace_mode": u.get("workspace_mode", "shared"),
            "workspace_custom": u.get("workspace_custom", ""),
            "created_at": u.get("created_at", ""),
        }
        for u in config.load_users().values()
    ]


@app.post("/api/users")
async def create_or_update_user(request: Request, data: dict = Body(...)):
    require_perm("users.manage", request)
    username = (data.get("username") or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9_-]{3,24}", username):
        raise HTTPException(status_code=400, detail="Username must be 3-24 chars (a-z, 0-9, _, -)")

    role = data.get("role") if data.get("role") in config.ROLE_TEMPLATES else "user"
    if username == "admin":
        role = "admin"
        perms = list(config.ALL_PERMISSIONS)
    elif isinstance(data.get("permissions"), list):
        perms = [p for p in data["permissions"] if p in config.PERMISSIONS_SCHEMA]
    else:
        perms = list(config.ROLE_TEMPLATES.get(role, config.ROLE_TEMPLATES["user"]))

    daily_limit = max(0, int(data.get("daily_limit", 16000)))
    ws_mode = data.get("workspace_mode") if data.get("workspace_mode") in ("shared", "personal", "custom") else "shared"
    ws_custom = re.sub(r"[^a-zA-Z0-9_/-]", "", str(data.get("workspace_custom") or "")).strip("/")
    password = (data.get("password") or "").strip()

    users = config.load_users()
    if username in users:
        users[username]["role"] = role
        users[username]["permissions"] = perms
        users[username]["daily_limit"] = daily_limit
        users[username]["workspace_mode"] = ws_mode
        users[username]["workspace_custom"] = ws_custom
        if password:
            if len(password) < 4:
                raise HTTPException(status_code=400, detail="Password must be at least 4 characters")
            users[username]["password_hash"] = config.hash_password(password)
        if data.get("reset_usage"):
            users[username]["used_today"] = 0
            users[username]["used_in_today"] = 0
            users[username]["used_cache_today"] = 0
            users[username]["used_out_today"] = 0
    else:
        if len(password) < 4:
            raise HTTPException(status_code=400, detail="Password (min 4 chars) is required for a new user")
        users[username] = {
            "username": username,
            "role": role,
            "permissions": perms,
            "daily_limit": daily_limit,
            "used_today": 0,
            "workspace_mode": ws_mode,
            "workspace_custom": ws_custom,
            "usage_date": datetime.now().date().isoformat(),
            "password_hash": config.hash_password(password),
            "created_at": datetime.now().isoformat(),
        }
    config.save_users(users)
    config.get_user_workspace(users[username])
    return {"status": "ok"}


@app.delete("/api/users/{target_user}")
async def delete_user_api(target_user: str, request: Request):
    rec = require_perm("users.manage", request)
    if target_user == rec["username"] or target_user == "admin":
        raise HTTPException(status_code=400, detail="Cannot delete primary administrator")
    users = config.load_users()
    if target_user not in users:
        raise HTTPException(status_code=404, detail="User not found")
    del users[target_user]
    config.save_users(users)
    return {"status": "ok"}
class ChatRunSession:
    def __init__(self, chat_id: str, username: str, workspace_dir: Path, permissions: List[str]):
        self.chat_id = chat_id
        self.username = username
        self.workspace_dir = workspace_dir
        self.permissions = permissions
        self.events: List[Dict[str, Any]] = []
        self.done: bool = False
        self.finished_at: float = 0.0
        self.deleted: bool = False
        self.cancel_event = threading.Event()
        self.active_response: Any = None
        self.cond = threading.Condition()

    def abort(self, deleted: bool = False) -> None:
        if deleted:
            self.deleted = True
        self.cancel_event.set()
        resp = self.active_response
        if resp is not None:
            try:
                resp.abort_socket() if hasattr(resp, "abort_socket") else resp.close()
            except Exception:
                pass

    def push(self, event: Dict[str, Any]) -> None:
        with self.cond:
            self.events.append(event)
            self.cond.notify_all()

    def finish(self) -> None:
        with self.cond:
            self.done = True
            self.finished_at = time.monotonic()
            self.cond.notify_all()


_active_runs: Dict[tuple[str, str], ChatRunSession] = {}
_runs_lock = threading.Lock()


def _prune_finished_sessions(ttl_sec: float = 60.0) -> None:
    now = time.monotonic()
    with _runs_lock:
        stale = [k for k, s in _active_runs.items() if s.done and (now - s.finished_at) > ttl_sec]
        for k in stale:
            del _active_runs[k]


def _get_active_session(username: str, chat_id: str) -> Optional[ChatRunSession]:
    _prune_finished_sessions()
    with _runs_lock:
        sess = _active_runs.get((username, chat_id))
        if sess and not sess.done:
            return sess
        return None


def _attach_ui_steps_to_last_assistant(
    messages: List[Dict[str, Any]],
    ui_steps: List[Dict[str, Any]],
    tps: Optional[float] = None,
) -> None:
    for msg in reversed(messages):
        if msg.get("role") == "assistant":
            if ui_steps:
                msg["_ui_steps"] = ui_steps
                msg["_ui_process_open"] = False
            if tps is not None:
                msg["_tps"] = tps
            break


def _run_agent_background(
    session: ChatRunSession,
    messages: List[Dict[str, Any]],
    params: Optional[Dict[str, Any]],
    preset: Optional[Dict[str, Any]],
) -> None:
    engine = AgentEngine(workspace_dir=session.workspace_dir)
    ui_steps: List[Dict[str, Any]] = []
    last_tps: Optional[float] = None
    try:
        if not session.deleted:
            chat_storage.save_chat(session.chat_id, messages, username=session.username)

        for event in engine.run_agent(
            messages,
            params,
            preset,
            cancel_event=session.cancel_event,
            username=session.username,
            user_permissions=session.permissions,
            session_ref=session,
        ):
            if session.cancel_event.is_set():
                session.push({"type": "stopped"})
                break

            etype = event.get("type")
            if etype == "usage":
                config.consume_user_tokens(
                    session.username,
                    tokens=event.get("tokens", 0),
                    prompt_tokens=event.get("prompt_tokens", 0),
                    cached_tokens=event.get("cached_tokens", 0),
                    completion_tokens=event.get("completion_tokens", 0),
                )
                stats.record_usage(
                    username=session.username,
                    chat_id=session.chat_id,
                    preset_name=event.get("preset_name", ""),
                    provider=event.get("provider", ""),
                    model_name=event.get("model_name", ""),
                    input_new=event.get("prompt_tokens", 0),
                    input_cached=event.get("cached_tokens", 0),
                    output_tokens=event.get("completion_tokens", 0),
                    total_tokens=event.get("tokens", 0),
                    tps=event.get("tps", 0.0),
                    tools_used=event.get("tools_used") or [],
                )
                continue
            if etype == "thought_chunk":
                if ui_steps and ui_steps[-1].get("type") == "thought":
                    ui_steps[-1]["text"] += event.get("text", "")
                else:
                    ui_steps.append({"type": "thought", "text": event.get("text", "")})
            elif etype == "tool_writing":
                ui_steps.append({
                    "type": "tool",
                    "id": event.get("id"),
                    "name": event.get("name"),
                    "args": {},
                    "output": "",
                    "status": "writing",
                    "_open": False,
                })
            elif etype == "tool_status":
                tid = event.get("id")
                target = next((st for st in reversed(ui_steps) if st.get("type") == "tool" and st.get("id") == tid), None)
                if not target:
                    target = {
                        "type": "tool",
                        "id": tid,
                        "name": event.get("name"),
                        "args": {},
                        "output": "",
                        "status": event.get("status", "executing"),
                        "_open": False,
                    }
                    ui_steps.append(target)
                if event.get("args") is not None:
                    target["args"] = event["args"]
                if event.get("output") is not None:
                    target["output"] = event["output"]
                if event.get("status"):
                    target["status"] = event["status"]
            elif etype == "answer" and event.get("tps"):
                last_tps = event["tps"]


            session.push(event)

            if not session.deleted and (
                (etype == "tool_status" and event.get("status") == "done")
                or etype in ("answer", "error")
            ):
                _attach_ui_steps_to_last_assistant(messages, ui_steps, last_tps)
                chat_storage.save_chat(session.chat_id, messages, username=session.username)

    except Exception as e:
        if not session.cancel_event.is_set():
            session.push({"type": "error", "text": str(e)})
    finally:
        if not session.deleted:
            _attach_ui_steps_to_last_assistant(messages, ui_steps, last_tps)
            chat_storage.save_chat(session.chat_id, messages, username=session.username)
        session.finish()


@app.api_route("/api/chats", methods=["GET", "HEAD"])
async def list_chats(request: Request):
    user = require_user(request)
    chats = chat_storage.list_chats(username=user)
    for c in chats:
        c["is_generating"] = _get_active_session(user, c["id"]) is not None
    return chats


@app.get("/api/chats/{chat_id}")
async def get_chat(chat_id: str, request: Request):
    user = require_user(request)
    data = chat_storage.load_chat(chat_id, username=user)
    if not isinstance(data, dict):
        raise HTTPException(status_code=404, detail="Chat not found")
    is_gen = _get_active_session(user, chat_id) is not None
    data["is_generating"] = is_gen
    # Prevent duplicate assistant bubble on reload while stream replays from offset=0
    if is_gen and isinstance(data.get("messages"), list):
        msgs = list(data["messages"])
        while msgs and msgs[-1].get("role") in ("assistant", "tool"):
            msgs.pop()
        data["messages"] = msgs
    return data


@app.patch("/api/chats/{chat_id}")
async def rename_chat(chat_id: str, request: Request, payload: dict = Body(...)):
    user = require_user(request)
    title = (payload.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="Title is required")
    if not chat_storage.rename_chat(chat_id, title, username=user):
        raise HTTPException(status_code=404, detail="Chat not found")
    return {"status": "ok"}


@app.post("/api/chats/{chat_id}/message")
async def send_message(chat_id: str, request: Request, payload: dict = Body(...)):
    user_rec = require_perm("chat.use", request)
    user = user_rec["username"]
    perms = user_rec["_resolved_permissions"]

    limit = int(user_rec.get("daily_limit", 0))
    used = int(user_rec.get("used_today", 0))
    if limit > 0 and used >= limit:
        raise HTTPException(status_code=429, detail=f"Daily token quota exceeded ({used} / {limit}).")

    if _get_active_session(user, chat_id) is not None:
        raise HTTPException(status_code=409, detail="Generation is already in progress for this chat")

    existing = chat_storage.load_chat(chat_id, username=user)
    if not isinstance(existing, dict):
        existing = {"id": chat_id, "messages": [], "created_at": datetime.now().isoformat()}

    if isinstance(payload.get("messages"), list):
        messages = payload["messages"]
    else:
        messages = list(existing.get("messages", []))
        content = (payload.get("content") or "").strip()
        if content:
            messages.append({
                "role": "user",
                "content": content,
                "created_at": datetime.now().isoformat(),
            })

    # Strip images if user lacks chat.vision permission
    if "chat.vision" not in perms:
        for m in messages:
            if m.get("role") == "user" and isinstance(m.get("content"), list):
                m["content"] = [p for p in m["content"] if p.get("type") != "image_url"]

    preset_id = payload.get("preset_id")
    preset = config.load_presets().get(preset_id) if preset_id else None
    ws_dir = config.get_user_workspace(user_rec)

    session = ChatRunSession(chat_id=chat_id, username=user, workspace_dir=ws_dir, permissions=perms)
    with _runs_lock:
        _active_runs[(user, chat_id)] = session

    t = threading.Thread(
        target=_run_agent_background,
        args=(session, messages, payload.get("params"), preset),
        daemon=True,
    )
    t.start()
    return {"status": "started", "chat_id": chat_id}
@app.post("/api/chats/{chat_id}/stop")
async def stop_chat_generation(chat_id: str, request: Request):
    user = require_user(request)
    sess = _get_active_session(user, chat_id)
    if sess:
        sess.abort(deleted=False)
        return {"status": "stopping"}
    return {"status": "idle"}


@app.get("/api/chats/{chat_id}/stream")
async def stream_chat_events(chat_id: str, request: Request, offset: int = 0):
    user = require_user(request)
    with _runs_lock:
        session = _active_runs.get((user, chat_id))

    async def sse_generator():
        if not session:
            yield f"data: {json.dumps({'type': 'stream_end', 'offset': offset})}\n\n"
            return

        cursor = max(0, offset)
        while True:
            if await request.is_disconnected():
                break

            def _wait_for_events() -> tuple[List[Dict[str, Any]], bool]:
                with session.cond:
                    if cursor >= len(session.events) and not session.done:
                        session.cond.wait(timeout=10.0)
                    return session.events[cursor:], session.done

            batch, is_done = await asyncio.to_thread(_wait_for_events)

            if batch:
                for ev in batch:
                    payload = dict(ev)
                    payload["_offset"] = cursor
                    cursor += 1
                    yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
            else:
                yield ": ping\n\n"

            if is_done and cursor >= len(session.events):
                yield f"data: {json.dumps({'type': 'stream_end', 'offset': cursor})}\n\n"
                break

    return StreamingResponse(
        sse_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.delete("/api/chats/{chat_id}")
async def delete_chat(chat_id: str, request: Request):
    user = require_user(request)
    sess = _get_active_session(user, chat_id)
    if sess:
        sess.abort(deleted=True)
    if not chat_storage.delete_chat(chat_id, username=user):
        raise HTTPException(status_code=404, detail="Chat not found")
    return {"status": "ok"}


@app.get("/api/llm/models")
async def list_models(request: Request):
    rec = get_current_user_rec(request)
    perms = rec["_resolved_permissions"]
    if "presets.manage" not in perms and "llm.control" not in perms:
        raise HTTPException(status_code=403, detail="Permission denied")
    return llm_manager.scan_models()



@app.post("/api/providers/models")
async def list_provider_models(request: Request, body: dict = Body(default={})):
    require_perm("presets.manage", request)
    pid = body.get("provider") or "llama_cpp"
    if pid == "llama_cpp":
        return [{"id": m["full_path"], "name": f"{m['name']} ({m['size_gb']:.2f} GB)"} for m in llm_manager.scan_models()]
    prov = providers.get_provider(pid)
    try:
        return await asyncio.to_thread(prov.list_models, body)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to fetch models: {e}")

@app.get("/api/llm/status")
async def llm_status(request: Request):
    rec = get_current_user_rec(request)
    st = llm_manager.status()
    if "llm.control" not in rec["_resolved_permissions"]:
        st = {
            "running": st["running"],
            "pid": None,
            "phase": st["phase"],
            "context_usage": st["context_usage"],
            "logs": [],
        }
    return st



@app.post("/api/llm/start")
async def start_llm(request: Request, body: Optional[dict] = Body(default=None)):
    require_perm("llm.control", request)
    params = dict(body or {})
    preset_id = params.get("preset_id")
    if preset_id:
        preset = config.load_presets().get(preset_id)
        if not preset:
            raise HTTPException(status_code=404, detail="Preset not found")
        params = preset

    model_path = params.get("model_path")
    if not model_path:
        raise HTTPException(status_code=400, detail="model_path is required")

    m_path = Path(model_path).resolve()
    if not m_path.is_relative_to(config.MODELS_DIR.resolve()) or not m_path.is_file():
        raise HTTPException(status_code=400, detail="Invalid model path")

    mmproj_path = (params.get("mmproj_path") or "").strip()
    if params.get("multimodal") and mmproj_path:
        mm_p = Path(mmproj_path)
        if not mm_p.is_absolute():
            mm_p = (config.MODELS_DIR / mmproj_path).resolve()
        else:
            mm_p = mm_p.resolve()
        if not mm_p.is_relative_to(config.MODELS_DIR.resolve()) or not mm_p.is_file():
            raise HTTPException(status_code=400, detail="Invalid mmproj path")
        mmproj_path = str(mm_p)

    params["model_path"] = str(m_path)
    params["mmproj_path"] = mmproj_path
    return llm_manager.start(params)


@app.post("/api/llm/stop")
async def stop_llm(request: Request):
    require_perm("llm.control", request)
    llm_manager.stop()
    return {"status": "stopped"}


@app.post("/api/llm/restart")
async def restart_llm(request: Request, body: Optional[dict] = Body(default=None)):
    require_perm("llm.control", request)
    await stop_llm(request)
    return await start_llm(request, body)


@app.get("/api/presets")
async def list_presets(request: Request):
    rec = get_current_user_rec(request)
    can_manage = "presets.manage" in rec["_resolved_permissions"]
    out = []
    for p in config.load_presets().values():
        if can_manage:
            item = dict(p)
            if item.get("api_key"):
                item["api_key"] = security.mask_secret(item["api_key"])
            out.append(item)
        else:
            out.append({
                "id": p.get("id"),
                "name": p.get("name"),
                "provider": p.get("provider", "llama_cpp"),
                "multimodal": bool(p.get("multimodal")),
                "allowed_tools": p.get("allowed_tools"),
            })
    return out


@app.post("/api/presets")
async def save_preset(request: Request, preset: dict = Body(...)):
    require_perm("presets.manage", request)
    presets = config.load_presets()
    preset_id = preset.get("id") or f"preset_{int(time.time() * 1000)}"
    preset["id"] = preset_id
    old_preset = presets.get(preset_id) or {}
    raw_key = str(preset.get("api_key") or "").strip()
    if security.is_masked_secret(raw_key):
        preset["api_key"] = old_preset.get("api_key", "")
    elif raw_key:
        preset["api_key"] = security.encrypt_secret(raw_key)
    else:
        preset["api_key"] = ""
    presets[preset_id] = preset
    config.save_presets(presets)
    safe_copy = dict(preset)
    if safe_copy.get("api_key"):
        safe_copy["api_key"] = security.mask_secret(safe_copy["api_key"])
    return {"status": "ok", "preset": safe_copy}



@app.delete("/api/presets/{preset_id}")
async def delete_preset(preset_id: str, request: Request):
    require_perm("presets.manage", request)
    presets = config.load_presets()
    if preset_id not in presets:
        raise HTTPException(status_code=404, detail="Preset not found")
    del presets[preset_id]
    config.save_presets(presets)
    return {"status": "ok"}


def _safe_ws_target(rel_path: str, ws_root: Path) -> Path:
    clean = str(rel_path or "").strip().lstrip("/\\")
    target = (ws_root / clean).resolve()
    if target != ws_root and not target.is_relative_to(ws_root):
        raise HTTPException(status_code=400, detail="Invalid path")
    return target


@app.get("/api/workspace/list")
async def ws_list(request: Request, path: str = ""):
    rec = require_perm("ws.read", request)
    ws_root = config.get_user_workspace(rec)
    target = _safe_ws_target(path, ws_root)
    if not target.exists() or not target.is_dir():
        raise HTTPException(status_code=404, detail="Directory not found")
    items = []
    for entry in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        if entry.name in (".agent_deps", ".pip_cache"):
            continue
        rel = "/" + entry.relative_to(ws_root).as_posix()
        items.append({
            "name": entry.name,
            "path": rel,
            "is_dir": entry.is_dir(),
            "size": entry.stat().st_size if entry.is_file() else 0,
        })
    cur = "/" + target.relative_to(ws_root).as_posix() if target != ws_root else "/"
    return {"path": cur, "items": items}


@app.get("/api/workspace/read")
async def ws_read(request: Request, path: str):
    rec = require_perm("ws.read", request)
    ws_root = config.get_user_workspace(rec)
    target = _safe_ws_target(path, ws_root)
    if not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return {"path": path, "content": target.read_text(encoding="utf-8", errors="replace")}


@app.post("/api/workspace/write")
async def ws_write(request: Request, data: dict = Body(...)):
    rec = require_perm("ws.write", request)
    ws_root = config.get_user_workspace(rec)
    target = _safe_ws_target(data.get("path", ""), ws_root)
    if target == ws_root:
        raise HTTPException(status_code=400, detail="Cannot overwrite root")
    if data.get("is_dir"):
        target.mkdir(parents=True, exist_ok=True)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(data.get("content", ""), encoding="utf-8")
    return {"status": "ok"}


@app.post("/api/workspace/upload")
async def ws_upload(
    request: Request,
    path: str = Form("/"),
    files: List[UploadFile] = File(...),
):
    rec = require_perm("ws.write", request)
    ws_root = config.get_user_workspace(rec)
    target_dir = _safe_ws_target(path, ws_root)
    target_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    for f in files:
        safe_name = Path(f.filename or "file.bin").name
        if not safe_name or safe_name in (".", ".."):
            continue
        dest = (target_dir / safe_name).resolve()
        if not dest.is_relative_to(ws_root):
            continue
        content = await f.read()
        dest.write_bytes(content)
        saved.append(safe_name)
    return {"status": "ok", "uploaded": saved}


@app.delete("/api/workspace/delete")
async def ws_delete(request: Request, path: str):
    rec = require_perm("ws.write", request)
    ws_root = config.get_user_workspace(rec)
    target = _safe_ws_target(path, ws_root)
    if target == ws_root or not target.exists():
        raise HTTPException(status_code=400, detail="Cannot delete this path")
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    return {"status": "ok"}


@app.get("/api/workspace/raw")
async def ws_raw(request: Request, path: str, download: bool = False):
    rec = require_perm("ws.read", request)
    ws_root = config.get_user_workspace(rec)
    target = _safe_ws_target(path, ws_root)
    if not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    if download:
        return FileResponse(str(target), filename=target.name)
    return FileResponse(str(target))


@app.get("/api/langs")
async def list_languages():
    lang_dir = WEB_DIR / "lang"
    if not lang_dir.is_dir():
        return [{"code": "en", "name": "English"}]
    langs = []
    for f in sorted(lang_dir.glob("*.json")):
        code = f.stem
        label = code.upper()
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("_lang_name"):
                label = str(data["_lang_name"])
        except Exception:
            pass
        langs.append({"code": code, "name": label})
    return langs or [{"code": "en", "name": "English"}]


@app.get("/api/system/updates/check")
async def check_system_updates(request: Request):
    require_perm("config.manage", request)
    try:
        return await asyncio.to_thread(updater.check_for_updates)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Update check failed: {e}")


@app.post("/api/system/updates/apply")
async def apply_system_update(request: Request, data: dict = Body(...)):
    require_perm("config.manage", request)
    url = str(data.get("download_url") or "").strip()
    try:
        res = await asyncio.to_thread(updater.apply_update, url)
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Update failed: {e}")

@app.get("/api/admin/stats")
async def get_admin_stats(request: Request, days: int = 30):
    require_perm("config.manage", request)
    safe_days = max(0, min(3650, int(days)))
    return await asyncio.to_thread(stats.get_summary, safe_days)


@app.get("/login")
async def login_page(request: Request):
    if get_token_username(request.cookies.get("auth_token")):
        return RedirectResponse("/")
    return FileResponse(WEB_DIR / "login.html")

@app.get("/")
async def index_page(request: Request):
    if get_token_username(request.cookies.get("auth_token")):
        return FileResponse(WEB_DIR / "index.html")
    return RedirectResponse("/login")