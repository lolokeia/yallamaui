"""Local secret encryption, per-instance session signing, and login rate-limiting."""
import os
import json
import hmac
import time
import uuid
import base64
import hashlib
import secrets
import threading
from pathlib import Path
from typing import Optional

from . import config

SECRET_FILE = config.ROOT_DIR / ".secret_key"

try:
    from cryptography.fernet import Fernet
    _HAS_FERNET = True
except ImportError:
    Fernet = None  # type: ignore
    _HAS_FERNET = False


def _load_or_create_instance_secrets() -> tuple[str, bytes]:
    env_key = os.environ.get("YALLAMA_SECRET_KEY", "").strip()
    instance_id = ""
    raw_key: bytes = b""

    if SECRET_FILE.exists():
        try:
            data = json.loads(SECRET_FILE.read_text(encoding="utf-8"))
            instance_id = str(data.get("instance_id") or "")
            key_b64 = str(data.get("key") or "")
            if key_b64:
                raw_key = base64.urlsafe_b64decode(key_b64.encode("ascii"))
        except Exception:
            pass

    changed = False
    if not instance_id:
        instance_id = uuid.uuid4().hex
        changed = True
    if env_key:
        raw_key = hashlib.sha256(env_key.encode("utf-8")).digest()
    elif len(raw_key) != 32:
        raw_key = secrets.token_bytes(32)
        changed = True

    if changed and not env_key:
        payload = {
            "instance_id": instance_id,
            "key": base64.urlsafe_b64encode(raw_key).decode("ascii"),
        }
        tmp = SECRET_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(SECRET_FILE)
        try:
            os.chmod(SECRET_FILE, 0o600)
        except Exception:
            pass

    return instance_id, raw_key


INSTANCE_ID, _RAW_KEY = _load_or_create_instance_secrets()


def _get_fernet():
    if not _HAS_FERNET:
        return None
    return Fernet(base64.urlsafe_b64encode(_RAW_KEY))


def encrypt_secret(plain: str) -> str:
    val = (plain or "").strip()
    if not val or val.startswith(("enc:", "enc2:", "env:")):
        return val
    f = _get_fernet()
    if f is not None:
        return "enc:" + f.encrypt(val.encode("utf-8")).decode("ascii")
    nonce = secrets.token_bytes(16)
    raw = val.encode("utf-8")
    stream = hashlib.pbkdf2_hmac("sha256", _RAW_KEY, nonce, 1000, dklen=len(raw))
    xored = bytes(a ^ b for a, b in zip(raw, stream))
    return "enc2:" + base64.urlsafe_b64encode(nonce + xored).decode("ascii")


def decrypt_secret(stored: str) -> str:
    val = (stored or "").strip()
    if not val:
        return ""
    if val.startswith("env:"):
        return os.environ.get(val[4:].strip(), "")
    if val.startswith("enc:"):
        f = _get_fernet()
        if f is None:
            return ""
        try:
            return f.decrypt(val[4:].encode("ascii")).decode("utf-8")
        except Exception:
            return ""
    if val.startswith("enc2:"):
        try:
            blob = base64.urlsafe_b64decode(val[5:].encode("ascii"))
            nonce, ct = blob[:16], blob[16:]
            stream = hashlib.pbkdf2_hmac("sha256", _RAW_KEY, nonce, 1000, dklen=len(ct))
            return bytes(a ^ b for a, b in zip(ct, stream)).decode("utf-8")
        except Exception:
            return ""
    return val


def mask_secret(stored: str) -> str:
    plain = decrypt_secret(stored)
    if not plain:
        return ""
    if len(plain) <= 8:
        return "••••••••"
    return f"{plain[:4]}••••{plain[-4:]}"


def is_masked_secret(val: str) -> bool:
    return "••••" in (val or "") or set((val or "").strip()) == {"*"}


def create_signed_token(username: str) -> str:
    session_id = secrets.token_hex(16)
    payload = f"{INSTANCE_ID}.{username}.{session_id}"
    sig = hmac.new(_RAW_KEY, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_signed_token(token: Optional[str]) -> Optional[str]:
    if not token or token.count(".") != 3:
        return None
    inst_id, username, session_id, sig = token.split(".", 3)
    if not hmac.compare_digest(inst_id, INSTANCE_ID):
        return None
    payload = f"{inst_id}.{username}.{session_id}"
    expected = hmac.new(_RAW_KEY, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    return username


class LoginRateLimiter:
    def __init__(self, max_attempts: int = 5, window_sec: int = 60):
        self.max_attempts = max_attempts
        self.window_sec = window_sec
        self._attempts: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def check_allowed(self, ip: str) -> tuple[bool, int]:
        now = time.monotonic()
        with self._lock:
            hist = [t for t in self._attempts.get(ip, []) if now - t < self.window_sec]
            self._attempts[ip] = hist
            if len(hist) >= self.max_attempts:
                retry_after = max(1, int(self.window_sec - (now - hist[0])))
                return False, retry_after
            return True, 0

    def record_failure(self, ip: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._attempts.setdefault(ip, []).append(now)

    def clear(self, ip: str) -> None:
        with self._lock:
            self._attempts.pop(ip, None)


login_limiter = LoginRateLimiter()
