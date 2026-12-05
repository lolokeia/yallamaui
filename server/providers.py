"""Pluggable LLM provider registry (llama.cpp, Ollama, OpenAI-compatible APIs)."""
import re
import ssl
import time
import json
import urllib.parse
import urllib.request
import http.client
from typing import Dict, Any, Generator, Optional, List, Type
from .security import decrypt_secret
from . import config

THINK_RE = re.compile(r"<think>.*?</think>\s*", flags=re.DOTALL)


def _open_http_conn(base_url: str, timeout: int = 600) -> tuple[http.client.HTTPConnection, str]:
    parsed = urllib.parse.urlparse(base_url.rstrip("/"))
    scheme = (parsed.scheme or "http").lower()
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if scheme == "https" else 80)
    prefix = parsed.path.rstrip("/")
    if scheme == "https":
        ctx = ssl.create_default_context()
        return http.client.HTTPSConnection(host, port, timeout=timeout, context=ctx), prefix
    return http.client.HTTPConnection(host, port, timeout=timeout), prefix


class BaseLLMProvider:
    provider_id: str = "base"
    label_key: str = "provider-base"
    is_local_managed: bool = False
    fields_schema: List[Dict[str, Any]] = []

    def resolve_endpoint(self, params: Dict[str, Any]) -> tuple[str, str, Optional[str]]:
        raise NotImplementedError

    def list_models(self, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        return []

    def stream_chat(
        self,
        payload: Dict[str, Any],
        params: Dict[str, Any],
        cancel_event: Optional[Any] = None,
        active_conn_holder: Optional[Dict[str, Any]] = None,
    ) -> Generator[Dict[str, Any], None, Dict[str, Any]]:
        base_url, api_key, model_id = self.resolve_endpoint(params)
        req_payload = dict(payload)
        if model_id:
            req_payload["model"] = model_id
        req_payload["stream_options"] = {"include_usage": True}

        body = json.dumps(req_payload, ensure_ascii=False).encode("utf-8")
        conn, prefix = _open_http_conn(base_url, timeout=600)
        if active_conn_holder is not None:
            active_conn_holder["conn"] = conn

        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        prompt_tokens = 0
        cache_tokens = 0
        completion_tokens = 0
        full_content = ""
        full_reasoning = ""
        in_think_tag = False
        tool_calls_map: Dict[int, Dict[str, Any]] = {}
        gen_start_time: Optional[float] = None
        chunk_count = 0

        try:
            if cancel_event and cancel_event.is_set():
                return {"content": "", "reasoning": "", "tool_calls": [], "tokens_used": 0, "tps": 0.0}

            conn.request("POST", f"{prefix}/v1/chat/completions", body=body, headers=headers)
            resp = conn.getresponse()
            if resp.status >= 400:
                err_body = resp.read().decode("utf-8", errors="replace")
                raise RuntimeError(f"HTTP {resp.status}: {err_body[:500]}")

            while True:
                if cancel_event and cancel_event.is_set():
                    break
                raw_line = resp.readline()
                if not raw_line:
                    break

                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line or not line.startswith("data: "):
                    continue
                data_str = line[6:]
                if data_str == "[DONE]":
                    break

                try:
                    chunk = json.loads(data_str)
                except json.JSONDecodeError:
                    continue

                if isinstance(chunk.get("usage"), dict):
                    u = chunk["usage"]
                    prompt_tokens = int(u.get("prompt_tokens") or 0)
                    completion_tokens = int(u.get("completion_tokens") or 0)
                    details = u.get("prompt_tokens_details") or {}
                    if isinstance(details, dict) and details.get("cached_tokens"):
                        cache_tokens = int(details["cached_tokens"])
                if isinstance(chunk.get("timings"), dict):
                    cache_tokens = int(chunk["timings"].get("cache_n") or cache_tokens)

                choices = chunk.get("choices")
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}

                if (delta.get("content") or delta.get("reasoning_content") or delta.get("reasoning") or delta.get("tool_calls")) and gen_start_time is None:
                    gen_start_time = time.perf_counter()

                r_piece = delta.get("reasoning_content") or delta.get("reasoning")
                if r_piece:
                    chunk_count += 1
                    full_reasoning += r_piece
                    yield {"type": "thought_chunk", "text": r_piece}

                c_piece = delta.get("content")
                if c_piece:
                    chunk_count += 1
                    full_content += c_piece
                    if "<think>" in c_piece:
                        in_think_tag = True
                    if in_think_tag:
                        clean_piece = c_piece.replace("<think>", "").replace("</think>", "")
                        if clean_piece:
                            yield {"type": "thought_chunk", "text": clean_piece}
                        if "</think>" in c_piece:
                            in_think_tag = False
                    else:
                        yield {"type": "answer_chunk", "text": c_piece}

                tc_deltas = delta.get("tool_calls")
                if tc_deltas:
                    chunk_count += 1
                    for tc in tc_deltas:
                        idx = tc.get("index", 0)
                        is_new = idx not in tool_calls_map
                        if is_new:
                            tool_calls_map[idx] = {
                                "id": tc.get("id") or f"call_{idx}",
                                "type": "function",
                                "function": {"name": "", "arguments": ""},
                            }
                        if tc.get("id"):
                            tool_calls_map[idx]["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            tool_calls_map[idx]["function"]["name"] += fn["name"]
                            if is_new:
                                yield {
                                    "type": "tool_writing",
                                    "id": tool_calls_map[idx]["id"],
                                    "name": tool_calls_map[idx]["function"]["name"],
                                }
                        if fn.get("arguments"):
                            tool_calls_map[idx]["function"]["arguments"] += fn["arguments"]
                            yield {
                                "type": "tool_arg_chunk",
                                "id": tool_calls_map[idx]["id"],
                                "args_partial": tool_calls_map[idx]["function"]["arguments"],
                            }

        except Exception as e:
            if not (cancel_event and cancel_event.is_set()):
                raise RuntimeError(f"LLM stream error ({self.provider_id}): {e}")
        finally:
            if active_conn_holder is not None:
                active_conn_holder["conn"] = None
            try:
                conn.close()
            except Exception:
                pass

        elapsed = max(0.05, time.perf_counter() - gen_start_time) if gen_start_time else 0.05
        toks = completion_tokens if completion_tokens > 0 else chunk_count
        tps = round(toks / elapsed, 1) if toks > 0 else 0.0

        clean_final = THINK_RE.sub("", full_content).strip()
        if "<think>" in clean_final:
            clean_final = clean_final.split("<think>", 1)[0].strip()

        ordered_tool_calls = [tool_calls_map[i] for i in sorted(tool_calls_map.keys())]
        new_in = max(0, prompt_tokens - cache_tokens)
        return {
            "content": clean_final,
            "reasoning": full_reasoning,
            "tool_calls": ordered_tool_calls,
            "prompt_tokens": new_in,
            "cached_tokens": cache_tokens,
            "completion_tokens": completion_tokens,
            "tokens_used": (prompt_tokens + completion_tokens) or max(1, (len(full_content) + len(full_reasoning)) // 3),
            "tps": tps,
        }
PROVIDERS_REGISTRY: Dict[str, Type[BaseLLMProvider]] = {}


def register_provider(cls: Type[BaseLLMProvider]) -> Type[BaseLLMProvider]:
    PROVIDERS_REGISTRY[cls.provider_id] = cls
    return cls


@register_provider
class LlamaCppProvider(BaseLLMProvider):
    provider_id = "llama_cpp"
    label_key = "provider-llama-cpp"
    is_local_managed = True
    fields_schema = []

    def resolve_endpoint(self, params: Dict[str, Any]) -> tuple[str, str, Optional[str]]:
        rt = config.load_runtime_config()
        host = str(rt.get("llama_host") or config.DEFAULT_LLAMA_HOST)
        if host in ("0.0.0.0", "::"):
            host = "127.0.0.1"
        port = int(rt.get("llama_port") or config.DEFAULT_LLAMA_PORT)
        return f"http://{host}:{port}", "", None


@register_provider
class OllamaProvider(BaseLLMProvider):
    provider_id = "ollama"
    label_key = "provider-ollama"
    is_local_managed = False
    fields_schema = [
        {"key": "api_base_url", "label_key": "prov-base-url", "type": "string", "default": "http://127.0.0.1:11434"},
        {"key": "api_model", "label_key": "prov-model-id", "type": "model_select", "default": ""},
    ]

    def resolve_endpoint(self, params: Dict[str, Any]) -> tuple[str, str, Optional[str]]:
        base = str(params.get("api_base_url") or "http://127.0.0.1:11434").strip().rstrip("/")
        model = str(params.get("api_model") or "").strip()
        if not model:
            raise ValueError("Ollama model name is not specified in preset.")
        return base, "", model

    def list_models(self, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        base = str(params.get("api_base_url") or "http://127.0.0.1:11434").strip().rstrip("/")
        req = urllib.request.Request(f"{base}/api/tags", headers={"User-Agent": "YAllamaUI"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        out = []
        for m in data.get("models", []):
            name = m.get("name") or m.get("model")
            if name:
                size_gb = round(float(m.get("size", 0)) / (1024 ** 3), 2)
                out.append({"id": name, "name": f"{name} ({size_gb} GB)" if size_gb else name})
        return out
@register_provider
class OpenAICompatProvider(BaseLLMProvider):
    provider_id = "openai_compat"
    label_key = "provider-openai-compat"
    is_local_managed = False
    fields_schema = [
        {"key": "api_base_url", "label_key": "prov-base-url", "type": "string", "default": "https://openai.com"},
        {"key": "api_key", "label_key": "prov-api-key", "type": "password", "default": ""},
        {"key": "api_model", "label_key": "prov-model-id", "type": "model_select", "default": ""},
    ]

    def resolve_endpoint(self, params: Dict[str, Any]) -> tuple[str, str, Optional[str]]:
        base = str(params.get("api_base_url") or "https://openai.com").strip().rstrip("/")
        if base.endswith("/v1"):
            base = base[:-3]
        key = decrypt_secret(str(params.get("api_key") or ""))
        model = str(params.get("api_model") or "").strip()
        if not model:
            raise ValueError("Model ID is required for OpenAI-compatible provider.")
        return base, key, model

    def list_models(self, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        base = str(params.get("api_base_url") or "https://openai.com").strip().rstrip("/")
        if base.endswith("/v1"):
            base = base[:-3]
        key = decrypt_secret(str(params.get("api_key") or ""))
        headers = {"User-Agent": "YAllamaUI"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        req = urllib.request.Request(f"{base}/v1/models", headers=headers)
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        out = []
        for m in data.get("data", []):
            mid = m.get("id")
            if mid:
                out.append({"id": mid, "name": mid})
        return sorted(out, key=lambda x: x["id"].lower())


def get_provider(provider_id: Optional[str]) -> BaseLLMProvider:
    pid = (provider_id or "llama_cpp").strip()
    cls = PROVIDERS_REGISTRY.get(pid, LlamaCppProvider)
    return cls()


def get_providers_metadata() -> List[Dict[str, Any]]:
    return [
        {
            "id": cls.provider_id,
            "label_key": cls.label_key,
            "is_local_managed": cls.is_local_managed,
            "fields": cls.fields_schema,
        }
        for cls in PROVIDERS_REGISTRY.values()
    ]
