"""Built-in Unix pipeline interpreter inside virtual sandbox root /."""
import re
import shlex
from pathlib import Path
from typing import Dict, Any, List, Callable, Optional

from . import agent_io


def _parse_sed_expr(expr: str) -> tuple[str, str, str]:
    if len(expr) < 4 or expr[0] != "s":
        raise ValueError(f"sed: invalid expression '{expr}'")
    delim = expr[1]
    parts: List[str] = []
    buf: List[str] = []
    i = 2
    while i < len(expr):
        ch = expr[i]
        if ch == "\\" and i + 1 < len(expr) and expr[i + 1] == delim:
            buf.append(delim)
            i += 2
            continue
        if ch == delim:
            parts.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    parts.append("".join(buf))
    if len(parts) < 2:
        raise ValueError(f"sed: incomplete expression '{expr}'")
    flags = parts[2] if len(parts) > 2 else ""
    return parts[0], parts[1], flags


class MiniShell:
    def __init__(
        self,
        to_vpath: Callable[[str], str],
        sanitize: Callable[[str], str],
        sandbox_dir: Optional[str] = None,
    ):
        self.stdin_data: str = ""
        self._to_vpath = to_vpath
        self._sanitize = sanitize
        self._sb = sandbox_dir

    def _read_ws(self, path: str) -> str:
        vp = self._to_vpath(path)
        if not agent_io.exists(vp, self._sb) or Path(agent_io._resolve_safe(vp, self._sb)).is_dir():
            raise FileNotFoundError(f"File not found: {vp}")
        return agent_io.read_text(vp, sandbox_dir=self._sb)

    def _split_chain(self, cmd: str) -> List[tuple[str, str]]:
        parts: List[tuple[str, str]] = []
        buf, quote, op = [], None, "START"
        i = 0
        while i < len(cmd):
            ch = cmd[i]
            if ch in ('"', "'") and (i == 0 or cmd[i - 1] != "\\"):
                quote = None if quote == ch else (ch if quote is None else quote)
                buf.append(ch)
            elif quote is None and cmd[i:i + 2] in ("&&", "||"):
                parts.append((op, "".join(buf).strip()))
                op = cmd[i:i + 2]
                buf = []
                i += 1
            elif quote is None and ch == ";":
                parts.append((op, "".join(buf).strip()))
                buf, op = [], ";"
            else:
                buf.append(ch)
            i += 1
        if buf:
            parts.append((op, "".join(buf).strip()))
        return parts

    def _split_pipes(self, segment: str) -> List[str]:
        pipes, buf, quote = [], [], None
        for i, ch in enumerate(segment):
            if ch in ('"', "'") and (i == 0 or segment[i - 1] != "\\"):
                quote = None if quote == ch else (ch if quote is None else quote)
                buf.append(ch)
            elif quote is None and ch == "|":
                pipes.append("".join(buf).strip())
                buf = []
            else:
                buf.append(ch)
        if buf:
            pipes.append("".join(buf).strip())
        return pipes

    def run(self, cmd: str, timeout: int = 30) -> Dict[str, Any]:
        if not cmd or not cmd.strip():
            return {"exit_code": 1, "stdout": "", "stderr": "Empty command."}
        last_res = {"exit_code": 0, "stdout": "", "stderr": ""}
        for op, segment in self._split_chain(cmd):
            if not segment:
                continue
            if op == "&&" and last_res["exit_code"] != 0:
                continue
            if op == "||" and last_res["exit_code"] == 0:
                continue
            last_res = self._run_pipeline(segment, timeout)
        return last_res

    def _run_pipeline(self, segment: str, timeout: int) -> Dict[str, Any]:
        self.stdin_data = ""
        res = {"exit_code": 0, "stdout": "", "stderr": ""}
        for stage in self._split_pipes(segment):
            res = self._run_stage(stage, timeout)
            if res["exit_code"] != 0:
                return res
            self.stdin_data = res["stdout"]
        return res
    def _run_stage(self, stage: str, timeout: int) -> Dict[str, Any]:
        if "<<" in stage:
            return {
                "exit_code": 1,
                "stdout": "",
                "stderr": "heredoc (<<) is not supported in sh. Use write(path, content) instead.",
            }
        stage = re.sub(r"\s*2>(?:/dev/null|&1)\s*", " ", stage).strip()
        try:
            tokens = shlex.split(stage)
        except ValueError as e:
            return {"exit_code": 1, "stdout": "", "stderr": f"Quote error: {e}"}
        if not tokens:
            return {"exit_code": 0, "stdout": "", "stderr": ""}

        redir_mode, redir_file = None, None
        clean_tokens: List[str] = []
        i = 0
        while i < len(tokens):
            if tokens[i] in (">", ">>") and i + 1 < len(tokens):
                redir_mode = "append" if tokens[i] == ">>" else "overwrite"
                redir_file = tokens[i + 1]
                i += 2
            else:
                clean_tokens.append(tokens[i])
                i += 1

        cmd, args = clean_tokens[0].lower(), clean_tokens[1:]
        try:
            out = self._dispatch_cmd(cmd, args)
            if redir_file:
                vp = self._to_vpath(redir_file)
                payload = out + ("\n" if out and not out.endswith("\n") else "")
                if redir_mode == "append" and agent_io.exists(vp, self._sb):
                    agent_io.append_text(vp, payload, sandbox_dir=self._sb)
                else:
                    agent_io.write_text(vp, payload, sandbox_dir=self._sb)
                return {"exit_code": 0, "stdout": "", "stderr": ""}
            return {"exit_code": 0, "stdout": self._sanitize(out), "stderr": ""}
        except Exception as e:
            return {"exit_code": 1, "stdout": "", "stderr": self._sanitize(str(e))}

    def _dispatch_cmd(self, cmd: str, args: List[str]) -> str:
        if cmd in ("python", "python3", "py", "bash", "sh"):
            raise ValueError(f"'{cmd}' is not available in sh. Use the py(code=...) or py(file=...) tool.")

        if cmd == "pwd":
            return "/"

        if cmd == "echo":
            decode_esc = "-e" in args
            parts = [a for a in args if a not in ("-e", "-n")]
            text = " ".join(parts)
            return text.encode("utf-8").decode("unicode_escape") if decode_esc else text

        if cmd == "touch":
            paths = [a for a in args if not a.startswith("-")]
            if not paths:
                raise ValueError("touch: missing file operand")
            for p in paths:
                vp = self._to_vpath(p)
                if not agent_io.exists(vp, self._sb):
                    agent_io.write_text(vp, "", sandbox_dir=self._sb)
            return f"Created: {', '.join(self._to_vpath(p) for p in paths)}"

        if cmd == "mkdir":
            paths = [a for a in args if not a.startswith("-")]
            if not paths:
                raise ValueError("mkdir: missing operand")
            for p in paths:
                vp = self._to_vpath(p)
                if vp == "/":
                    raise ValueError("mkdir: cannot recreate root /")
                agent_io.make_dir(vp, sandbox_dir=self._sb)
            return f"Created: {', '.join(self._to_vpath(p) for p in paths)}"

        if cmd == "rm":
            flags = [a for a in args if a.startswith("-")]
            paths = [a for a in args if not a.startswith("-")]
            if not paths:
                raise ValueError("rm: missing operand")
            rec = any("r" in f.lower() for f in flags)
            for p in paths:
                vp = self._to_vpath(p)
                if vp == "/":
                    raise ValueError("rm: removing root / is forbidden")
                real_p = Path(agent_io._resolve_safe(vp, self._sb))
                if not real_p.exists():
                    raise FileNotFoundError(f"rm: not found: {vp}")
                if real_p.is_dir():
                    if not rec:
                        raise IsADirectoryError(f"rm: '{vp}' is a directory (use rm -r)")
                    agent_io.remove_dir(vp, recursive=True, sandbox_dir=self._sb)
                else:
                    agent_io.delete_file(vp, sandbox_dir=self._sb)
            return f"Removed: {', '.join(self._to_vpath(p) for p in paths)}"

        if cmd in ("cp", "mv"):
            paths = [a for a in args if not a.startswith("-")]
            if len(paths) != 2:
                raise ValueError(f"{cmd}: requires <source> <destination>")
            fn = agent_io.copy_path if cmd == "cp" else agent_io.move_path
            return fn(self._to_vpath(paths[0]), self._to_vpath(paths[1]), sandbox_dir=self._sb)

        if cmd == "ls":
            return "\n".join(agent_io.list_files(self._to_vpath(args[0] if args else "/"), sandbox_dir=self._sb))

        if cmd == "find":
            sub = self._to_vpath(args[0] if args and not args[0].startswith("-") else "/")
            pat = args[args.index("-name") + 1] if "-name" in args and args.index("-name") + 1 < len(args) else "*"
            return "\n".join(agent_io.find_files(pattern=pat, subdir=sub, sandbox_dir=self._sb))

        if cmd == "cat":
            return self.stdin_data if not args else "\n".join(self._read_ws(p) for p in args)

        if cmd in ("head", "tail"):
            n, path, idx = 10, None, 0
            while idx < len(args):
                if args[idx] == "-n" and idx + 1 < len(args):
                    n, idx = int(args[idx + 1]), idx + 2
                else:
                    path, idx = args[idx], idx + 1
            lines = (self._read_ws(path) if path else self.stdin_data).splitlines()
            return "\n".join(lines[:n] if cmd == "head" else (lines[-n:] if n > 0 else []))

        if cmd == "grep":
            flags = [a for a in args if a.startswith("-")]
            rest = [a for a in args if not a.startswith("-")]
            if not rest:
                raise ValueError("grep: missing pattern")
            pat, path = rest[0], (rest[1] if len(rest) > 1 else None)
            rx = re.IGNORECASE if any("i" in f for f in flags) else 0
            inv, num = any("v" in f for f in flags), any("n" in f for f in flags)
            lines = (self._read_ws(path) if path else self.stdin_data).splitlines()
            res = []
            for ln, line in enumerate(lines, 1):
                m = bool(re.search(pat, line, rx))
                if (not m if inv else m):
                    res.append(f"{ln}:{line}" if num else line)
            return "\n".join(res)

        if cmd == "wc":
            flag = next((a for a in args if a.startswith("-")), "-l")
            path = next((a for a in args if not a.startswith("-")), None)
            text = self._read_ws(path) if path else self.stdin_data
            return str(len(text.split()) if "w" in flag else (len(text) if "c" in flag else len(text.splitlines())))

        if cmd == "sort":
            path = next((a for a in args if not a.startswith("-")), None)
            lines = sorted((self._read_ws(path) if path else self.stdin_data).splitlines(), reverse="-r" in args)
            return "\n".join(list(dict.fromkeys(lines)) if "-u" in args else lines)

        if cmd == "uniq":
            lines = (self._read_ws(args[0]) if args else self.stdin_data).splitlines()
            return "\n".join(list(dict.fromkeys(lines)))

        if cmd == "sed":
            expr = next((a for a in args if a.startswith("s") and len(a) >= 4), "")
            pat, repl, flags = _parse_sed_expr(expr)
            rx = re.IGNORECASE if "i" in flags else 0
            cnt = 0 if "g" in flags else 1
            return "\n".join(re.sub(pat, repl, l, count=cnt, flags=rx) for l in self.stdin_data.splitlines())

        raise ValueError(f"Unknown command in sh: {cmd}")
