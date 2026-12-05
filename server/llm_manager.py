"""Local llama-server process lifecycle manager and telemetry reader."""
import os
import shlex
import shutil
import signal
import subprocess
import threading
import time
import urllib.request
import json
from collections import deque
from pathlib import Path
from typing import Dict, List, Optional

try:
    from . import config
except ImportError:
    import config  # type: ignore


def _find_llama_binary() -> Optional[Path]:
    is_win = os.name == "nt"
    exe_name = "llama-server.exe" if is_win else "llama-server"
    candidates = [
        config.LLAMA_DIR / exe_name,
        config.ROOT_DIR / exe_name,
        config.ROOT_DIR / "bin" / exe_name,
        config.ROOT_DIR / "llama.cpp" / exe_name,
    ]

    for p in candidates:
        if p.is_file():
            if not is_win and not os.access(p, os.X_OK):
                try:
                    p.chmod(p.stat().st_mode | 0o755)
                except OSError:
                    pass
            return p

    in_path = shutil.which(exe_name)
    return Path(in_path) if in_path else None


class LlamaProcessManager:
    def __init__(self):
        self.process: Optional[subprocess.Popen] = None
        self.logs: deque = deque(maxlen=400)
        self.current_args: Dict = {}
        self.lock = threading.Lock()
        self._last_n_ctx: int = 0

    def _get_host_port(self) -> tuple[str, int]:
        rt = config.load_runtime_config()
        host = str(rt.get("llama_host") or config.DEFAULT_LLAMA_HOST)
        port = int(rt.get("llama_port") or config.DEFAULT_LLAMA_PORT)
        return host, port

    def scan_models(self) -> List[Dict]:
        models = []
        models_path = Path(config.MODELS_DIR)
        if not models_path.exists():
            return models
        for f in models_path.rglob("*.gguf"):
            if f.is_file() and "mmproj" not in f.name.lower():
                models.append({
                    "name": f.name,
                    "rel_path": str(f.relative_to(models_path)).replace("\\", "/"),
                    "full_path": str(f.resolve()),
                    "size_gb": round(f.stat().st_size / (1024 ** 3), 2),
                })
        return sorted(models, key=lambda x: x["name"].lower())

    def _read_output(self, pipe):
        try:
            for line in iter(pipe.readline, ""):
                if line:
                    self.logs.append(line.rstrip())
        except Exception:
            pass
        finally:
            try:
                pipe.close()
            except Exception:
                pass
    def start(self, params: dict) -> dict:
        with self.lock:
            if self.is_running():
                return {"status": "error", "message": "LLM server is already running."}

            bin_path = _find_llama_binary()
            if not bin_path:
                expected = "llama-server.exe" if os.name == "nt" else "llama-server"
                return {
                    "status": "error",
                    "message": f"Binary {expected} was not found in llama/, project root, or PATH.",
                }

            model_path = str(params.get("model_path") or "").strip()
            if not model_path or not Path(model_path).is_file():
                return {"status": "error", "message": f"Model file not found: {model_path}"}

            host, port = self._get_host_port()
            ngl = int(params.get("ngl") if params.get("ngl") is not None else config.DEFAULT_NGL)
            ctx_size = int(params.get("ctx_size") or config.DEFAULT_CTX)
            threads = int(params.get("threads") or config.DEFAULT_THREADS)
            flash_attn = str(params.get("flash_attn") or config.DEFAULT_FA)
            extra_args = str(params.get("extra_args") if params.get("extra_args") is not None else config.DEFAULT_EXTRA_ARGS).strip()
            multimodal = bool(params.get("multimodal", False))
            mmproj_path = str(params.get("mmproj_path") or "").strip()

            cmd = [
                str(bin_path),
                "-m", str(Path(model_path).resolve()),
                "--host", host,
                "--port", str(port),
                "-ngl", str(ngl),
                "-c", str(ctx_size),
                "-t", str(threads),
                "-fa", flash_attn,
            ]

            if multimodal and mmproj_path:
                cmd.extend(["--mmproj", str(Path(mmproj_path).resolve())])
            if extra_args:
                cmd.extend(shlex.split(extra_args, posix=(os.name != "nt")))

            self.logs.clear()
            self.logs.append(f"$ {' '.join(cmd)}")
            self._last_n_ctx = ctx_size
            self.current_args = params

            env = os.environ.copy()
            if os.name != "nt":
                bin_dir = str(bin_path.parent.resolve())
                prev_ld = env.get("LD_LIBRARY_PATH", "")
                env["LD_LIBRARY_PATH"] = f"{bin_dir}:{prev_ld}" if prev_ld else bin_dir

            popen_kwargs = {
                "cwd": str(bin_path.parent.resolve()),
                "env": env,
                "stdout": subprocess.PIPE,
                "stderr": subprocess.STDOUT,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "bufsize": 1,
            }
            if os.name == "nt":
                popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
            else:
                popen_kwargs["start_new_session"] = True

            try:
                self.process = subprocess.Popen(cmd, **popen_kwargs)
                threading.Thread(target=self._read_output, args=(self.process.stdout,), daemon=True).start()
                return {"status": "started", "pid": self.process.pid}
            except Exception as e:
                self.process = None
                return {"status": "error", "message": str(e)}

    def stop(self) -> Dict:
        with self.lock:
            if not self.process or self.process.poll() is not None:
                self.process = None
                return {"status": "stopped"}
            pid = self.process.pid
            try:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                else:
                    os.killpg(os.getpgid(pid), signal.SIGTERM)
                    try:
                        self.process.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        os.killpg(os.getpgid(pid), signal.SIGKILL)
            except Exception:
                try:
                    self.process.kill()
                except Exception:
                    pass
            self.process = None
            self.logs.append("[YAllamaUI] LLM server stopped.")
            return {"status": "stopped"}

    def restart(self, params: Dict) -> Dict:
        self.stop()
        time.sleep(0.4)
        return self.start(params)

    def is_running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def _query_health_and_slots(self) -> tuple[str, Dict]:
        host, port = self._get_host_port()
        probe_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
        base = f"http://{probe_host}:{port}"
        usage = {
            "used_tokens": 0, "n_ctx": self._last_n_ctx, "percent": 0.0,
            "cache_tokens": 0, "decoded_tokens": 0,
            "processed_tokens": 0, "new_prompt_total": 0, "is_processing": False,
        }
        if not self.is_running():
            return "stopped", usage
        try:
            with urllib.request.urlopen(f"{base}/health", timeout=0.6) as r:
                if r.status != 200:
                    return "loading", usage
        except Exception:
            return "loading", usage

        phase = "idle"
        try:
            with urllib.request.urlopen(f"{base}/slots", timeout=0.6) as r:
                slots = json.loads(r.read().decode("utf-8"))
                if isinstance(slots, list) and slots:
                    s = slots[0]
                    n_ctx = int(s.get("n_ctx") or self._last_n_ctx or 0)
                    next_tok = (s.get("next_token") or [{}])[0] if isinstance(s.get("next_token"), list) else {}
                    n_decoded = int(next_tok.get("n_decoded") or 0)
                    n_remain = int(next_tok.get("n_remain") or 0)
                    cache_tok = int(s.get("n_past") or 0)
                    is_proc = bool(s.get("is_processing"))

                    used = cache_tok + n_decoded
                    pct = (used / n_ctx * 100.0) if n_ctx > 0 else 0.0
                    usage.update({
                        "used_tokens": used,
                        "n_ctx": n_ctx,
                        "percent": round(pct, 1),
                        "cache_tokens": cache_tok,
                        "decoded_tokens": n_decoded,
                        "is_processing": is_proc,
                    })
                    if is_proc:
                        phase = "generating" if n_decoded > 0 or n_remain > 0 else "prefill"
        except Exception:
            pass
        return phase, usage

    def status(self) -> Dict:
        running = self.is_running()
        phase, usage = self._query_health_and_slots()
        return {
            "running": running,
            "pid": self.process.pid if running else None,
            "phase": phase,
            "context_usage": usage,
            "logs": list(self.logs),
        }


llm_manager = LlamaProcessManager()
