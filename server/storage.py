"""Per-user JSON chat history persistence."""
import re
import json
from pathlib import Path
from typing import Optional, List, Dict

from . import config


def _safe_name(value: str, fallback: str = "default") -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "_", Path(value).name) or fallback


class ChatStorage:
    def __init__(self):
        self.chats_dir = Path(config.CHATS_DIR)
        self.chats_dir.mkdir(parents=True, exist_ok=True)

    def _user_dir(self, username: str) -> Path:
        d = self.chats_dir / _safe_name(username, "admin")
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _chat_path(self, chat_id: str, username: str = "admin") -> Path:
        return self._user_dir(username) / f"{_safe_name(chat_id)}.json"

    def _extract_title(self, messages: List[Dict], existing_title: Optional[str] = None) -> str:
        if existing_title:
            return existing_title
        for m in messages:
            if m.get("role") == "user" and isinstance(m.get("content"), str):
                clean = " ".join(m["content"].strip().split())
                if clean:
                    return clean[:38] + ("..." if len(clean) > 38 else "")
        return "New Chat"

    def save_chat(self, chat_id: str, messages: List[Dict], username: str = "admin", title: Optional[str] = None) -> str:
        path = self._chat_path(chat_id, username)
        old = self.load_chat(chat_id, username) or {}
        final_title = self._extract_title(messages, title or old.get("title"))
        data = {
            "id": path.stem,
            "title": final_title,
            "owner": username,
            "messages": messages,
            "created_at": old.get("created_at") or (messages[0].get("created_at") if messages else None),
        }
        try:
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(path)
            return f"Chat saved: {path.stem}"
        except Exception as e:
            return f"Save error: {e}"

    def load_chat(self, chat_id: str, username: str = "admin") -> Optional[Dict]:
        path = self._chat_path(chat_id, username)
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None

    def rename_chat(self, chat_id: str, new_title: str, username: str = "admin") -> bool:
        data = self.load_chat(chat_id, username)
        if not data:
            return False
        self.save_chat(chat_id, data.get("messages", []), username=username, title=new_title.strip()[:60])
        return True

    def delete_chat(self, chat_id: str, username: str = "admin") -> bool:
        path = self._chat_path(chat_id, username)
        if not path.exists():
            return False
        try:
            path.unlink()
            return True
        except Exception:
            return False

    def list_chats(self, username: str = "admin") -> List[Dict]:
        chats = []
        for path in self._user_dir(username).glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                msgs = data.get("messages", [])
                chats.append({
                    "id": data.get("id", path.stem),
                    "title": self._extract_title(msgs, data.get("title")),
                    "created_at": data.get("created_at") or "",
                    "message_count": len(msgs),
                })
            except Exception:
                pass
        return sorted(chats, key=lambda x: x.get("created_at") or "", reverse=True)
