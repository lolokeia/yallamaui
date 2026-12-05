"""Agent execution loop with pluggable LLM providers, permission-filtered tools, and instant abort."""
import re
import time
import json
from typing import Dict, Any, Generator, Optional, List

from . import config
from . import prompts
from . import tools
from . import agent_io
from . import providers

THINK_RE = re.compile(r"<think>.*?</think>\s*", flags=re.DOTALL)


def clean_history(messages: List[Dict], keep_last_tools: int = 4) -> List[Dict]:
    tool_indices = [i for i, m in enumerate(messages) if m.get("role") == "tool"]
    keep_tool_set = set(tool_indices[-keep_last_tools:]) if keep_last_tools > 0 else set()

    cleaned: List[Dict] = []
    for i, msg in enumerate(messages):
        new_msg = dict(msg)
        for k in ("_ui_steps", "_ui_process_open", "_tps", "created_at"):
            new_msg.pop(k, None)
        role = new_msg.get("role")

        if role == "assistant":
            new_msg.pop("reasoning_content", None)
            content = new_msg.get("content")
            if isinstance(content, str):
                content = THINK_RE.sub("", content)
                if "<think>" in content:
                    content = content.split("<think>", 1)[0]
                new_msg["content"] = content.strip()
        elif role == "tool" and i not in keep_tool_set:
            content = str(new_msg.get("content", ""))
            if len(content) > 1200:
                new_msg["content"] = content[:800] + "\n... [previous tool output truncated] ..."

        cleaned.append(new_msg)
    return cleaned


def _format_tool_output(raw_result: Any) -> tuple[str, bool]:
    if isinstance(raw_result, dict):
        exit_code = raw_result.get("exit_code", 0)
        stdout = str(raw_result.get("stdout", "")).strip()
        stderr = str(raw_result.get("stderr", "")).strip()
        parts = [f"exit_code: {exit_code}"]
        if stdout:
            parts.append(f"stdout:\n{stdout}")
        if stderr:
            parts.append(f"stderr:\n{stderr}")
        return "\n".join(parts), exit_code != 0

    text = str(raw_result)
    is_error = text.startswith("Error:") or any(m in text for m in ("TimeoutError:", "SyntaxError:", "PermissionError:"))
    return text, is_error
class AgentEngine:
    def __init__(self, workspace_dir: Optional[Any] = None):
        self.workspace_dir = str(workspace_dir) if workspace_dir else None
        self.seen_calls: Dict[tuple, int] = {}
        self.consecutive_errors = 0
        self.active_conn_holder: Dict[str, Any] = {"conn": None}

    def abort_socket(self) -> None:
        conn = self.active_conn_holder.get("conn")
        if conn:
            try:
                if getattr(conn, "sock", None):
                    conn.sock.close()
                conn.close()
            except Exception:
                pass

    def run_agent(
        self,
        messages: List[Dict],
        config_data: Optional[Dict] = None,
        preset: Optional[Dict] = None,
        cancel_event: Optional[Any] = None,
        username: str = "admin",
        user_permissions: Optional[List[str]] = None,
        session_ref: Optional[Any] = None,
    ) -> Generator[Dict[str, Any], None, None]:
        ws = self.workspace_dir or str(config.get_user_workspace({"username": username}))
        agent_io.set_workspace_dir(ws)
        if session_ref is not None:
            session_ref.active_response = self

        self.seen_calls.clear()
        self.consecutive_errors = 0

        rc = config.load_runtime_config()
        max_steps = int(rc.get("max_safe_steps", 16))
        max_errors = int(rc.get("max_errors_in_row", 3))
        keep_last = int(rc.get("keep_last_tools", 4))

        params: Dict[str, Any] = {
            "provider": "llama_cpp",
            "temp": config.DEFAULT_TEMP,
            "top_p": config.DEFAULT_TOP_P,
            "top_k": config.DEFAULT_TOP_K,
            "presence_penalty": config.DEFAULT_PRESENCE_PENALTY,
            "max_tokens": config.DEFAULT_MAX_TOKENS,
            "allowed_tools": None,
            "system_prompt": "",
        }
        if preset:
            params.update({k: v for k, v in preset.items() if v is not None})
        if config_data:
            params.update({k: v for k, v in config_data.items() if v is not None})

        provider = providers.get_provider(params.get("provider"))

        # Filter tools by preset AND user permissions
        allowed_tools = params.get("allowed_tools")
        perm_set = set(user_permissions) if user_permissions is not None else None

        available_tools = []
        for name, item in tools.TOOLS_SCHEMA.items():
            if isinstance(allowed_tools, list) and name not in allowed_tools:
                continue
            req_p = item.get("permission")
            if req_p and perm_set is not None and req_p not in perm_set:
                continue
            available_tools.append((name, item))

        last_user_text = ""
        for m in reversed(messages):
            if m.get("role") == "user":
                c = m.get("content")
                if isinstance(c, str):
                    last_user_text = c
                elif isinstance(c, list):
                    last_user_text = " ".join(p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text")
                break

        custom_sp = params.get("system_prompt", "")
        if perm_set is not None and "chat.custom_prompt" not in perm_set:
            custom_sp = ""

        system_prompt = prompts.build_system_prompt(
            allowed_tools=[n for n, _ in available_tools],
            user_query=last_user_text,
            custom_prompt=custom_sp,
        )

        tools_list = [
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": item["description"],
                    "parameters": {
                        "type": "object",
                        "properties": item["parameters"],
                        "required": item.get("required", []),
                    },
                },
            }
            for name, item in available_tools
        ]

        step = 0
        last_tps = 0.0
        while step < max_steps:
            if cancel_event and cancel_event.is_set():
                return

            step += 1
            prepared_messages = [{"role": "system", "content": system_prompt}] + clean_history(messages, keep_last_tools=keep_last)

            payload: Dict[str, Any] = {
                "messages": prepared_messages,
                "temperature": float(params["temp"]),
                "top_p": float(params["top_p"]),
                "top_k": int(params["top_k"]),
                "presence_penalty": float(params["presence_penalty"]),
                "max_tokens": int(params["max_tokens"]),
                "stream": True,
            }
            if tools_list and self.consecutive_errors < max_errors:
                payload["tools"] = tools_list

            try:
                stream_gen = provider.stream_chat(
                    payload,
                    params=params,
                    cancel_event=cancel_event,
                    active_conn_holder=self.active_conn_holder,
                )
                llm_result: Dict[str, Any] = {"content": "", "reasoning": "", "tool_calls": [], "tokens_used": 0, "tps": 0.0}
                while True:
                    try:
                        event = next(stream_gen)
                        yield event
                    except StopIteration as stop:
                        if stop.value:
                            llm_result = stop.value
                        break

                if llm_result.get("tokens_used"):
                    model_id = (
                        params.get("api_model")
                        or (params.get("model_path", "").replace("\\", "/").split("/")[-1])
                        or "default"
                    )
                    step_tools = [
                        tc.get("function", {}).get("name", "")
                        for tc in (llm_result.get("tool_calls") or [])
                        if tc.get("function", {}).get("name")
                    ]
                    yield {
                        "type": "usage",
                        "tokens": llm_result["tokens_used"],
                        "prompt_tokens": llm_result.get("prompt_tokens", 0),
                        "cached_tokens": llm_result.get("cached_tokens", 0),
                        "completion_tokens": llm_result.get("completion_tokens", 0),
                        "tps": llm_result.get("tps", 0.0),
                        "provider": params.get("provider") or "llama_cpp",
                        "model_name": model_id,
                        "preset_name": params.get("name") or "",
                        "tools_used": step_tools,
                    }


                if llm_result.get("tps"):
                    last_tps = llm_result["tps"]

                full_content = llm_result["content"]
                tool_calls = llm_result["tool_calls"]

                assistant_msg: Dict[str, Any] = {
                    "role": "assistant",
                    "content": full_content if full_content else None,
                    "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "_tps": last_tps,
                }
                if tool_calls:
                    assistant_msg["tool_calls"] = tool_calls
                messages.append(assistant_msg)

                if cancel_event and cancel_event.is_set():
                    return

                if not tool_calls:
                    yield {"type": "answer", "text": full_content, "tps": last_tps}
                    return

                for idx, tc in enumerate(tool_calls):
                    if cancel_event and cancel_event.is_set():
                        return

                    tc_id = tc.get("id") or f"call_{step}_{idx}"
                    name = tc["function"]["name"]
                    raw_args = tc["function"].get("arguments") or "{}"

                    try:
                        parsed = json.loads(raw_args) if raw_args.strip() else {}
                        args = tools.normalize_tool_args(name, parsed if isinstance(parsed, dict) else {})
                    except json.JSONDecodeError as je:
                        self.consecutive_errors += 1
                        args = {"_raw": raw_args}
                        yield {"type": "tool_status", "id": tc_id, "name": name, "status": "executing", "args": args}
                        result_str = f"Error: invalid JSON arguments for {name}: {je}."
                    else:
                        yield {"type": "tool_status", "id": tc_id, "name": name, "status": "executing", "args": args}
                        sig = (name, json.dumps(args, sort_keys=True, ensure_ascii=False))
                        self.seen_calls[sig] = self.seen_calls.get(sig, 0) + 1

                        if self.seen_calls[sig] >= 3:
                            self.consecutive_errors += 1
                            result_str = f"Error: repeated call loop detected for '{name}'. Try another approach or answer the user."
                        else:
                            raw_res = tools.dispatch_tool(
                                name,
                                args,
                                sandbox_dir=ws,
                                user_permissions=user_permissions,
                            )
                            result_str, is_err = _format_tool_output(raw_res)
                            if is_err:
                                self.consecutive_errors += 1
                            else:
                                self.consecutive_errors = 0
                                if name in ("pip_install", "write", "patch", "edit_lines", "file_ops", "sh"):
                                    self.seen_calls.clear()

                    yield {"type": "tool_status", "id": tc_id, "name": name, "status": "processing", "output": result_str}
                    messages.append({"role": "tool", "tool_call_id": tc_id, "content": result_str})
                    yield {"type": "tool_status", "id": tc_id, "name": name, "status": "done", "output": result_str}

                    if self.consecutive_errors >= max_errors:
                        yield {"type": "error", "text": f"Stopped after {max_errors} consecutive tool errors."}
                        return

            except Exception as e:
                yield {"type": "error", "text": str(e)}
                return

        yield {"type": "error", "text": f"Step limit reached ({max_steps})."}
