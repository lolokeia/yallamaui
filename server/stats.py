import sqlite3
import json
from datetime import datetime, date, timedelta
from pathlib import Path

try:
    from . import config
except ImportError:
    import config  # type: ignore

DB_PATH = Path(config.ROOT_DIR) / "stats.db"


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), timeout=10)
    conn.row_factory = sqlite3.Row  # чтобы строки возвращались как словари row["username"]
    conn.execute("PRAGMA journal_mode=WAL;")  # быстрая параллельная запись без блокировок
    return conn


def init_db() -> None:
    with _get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS usage_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                date_str TEXT NOT NULL,
                username TEXT NOT NULL,
                chat_id TEXT DEFAULT '',
                preset_name TEXT DEFAULT '',
                provider TEXT DEFAULT '',
                model_name TEXT DEFAULT '',
                input_new INTEGER DEFAULT 0,
                input_cached INTEGER DEFAULT 0,
                output_tokens INTEGER DEFAULT 0,
                total_tokens INTEGER DEFAULT 0,
                tps REAL DEFAULT 0.0,
                tools_used TEXT DEFAULT '[]'
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_usage_date_user ON usage_events(date_str, username);")


init_db()
def record_usage(
    username: str,
    chat_id: str = "",
    preset_name: str = "",
    provider: str = "",
    model_name: str = "",
    input_new: int = 0,
    input_cached: int = 0,
    output_tokens: int = 0,
    total_tokens: int = 0,
    tps: float = 0.0,
    tools_used: list[str] | None = None,
) -> None:
    now = datetime.now()
    tools_json = json.dumps(tools_used or [], ensure_ascii=False)
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT INTO usage_events (
                ts, date_str, username, chat_id, preset_name, provider, model_name,
                input_new, input_cached, output_tokens, total_tokens, tps, tools_used
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now.isoformat(timespec="seconds"),
                now.date().isoformat(),
                username,
                chat_id,
                preset_name,
                provider,
                model_name,
                int(input_new or 0),
                int(input_cached or 0),
                int(output_tokens or 0),
                int(total_tokens or 0),
                float(tps or 0.0),
                tools_json,
            ),
        )
def get_summary(days: int = 30) -> dict:
    where_clause = ""
    params: tuple = ()
    if days > 0:
        since = (date.today() - timedelta(days=days - 1)).isoformat()
        where_clause = "WHERE date_str >= ?"
        params = (since,)

    with _get_conn() as conn:
        user_rows = conn.execute(
            f"""
            SELECT
                username,
                COUNT(*) AS requests,
                COALESCE(SUM(input_new), 0) AS input_new,
                COALESCE(SUM(input_cached), 0) AS input_cached,
                COALESCE(SUM(output_tokens), 0) AS output_tokens,
                COALESCE(SUM(total_tokens), 0) AS total_tokens,
                ROUND(COALESCE(AVG(NULLIF(tps, 0)), 0), 1) AS avg_tps
            FROM usage_events
            {where_clause}
            GROUP BY username
            ORDER BY total_tokens DESC
            """,
            params,
        ).fetchall()

        model_rows = conn.execute(
            f"""
            SELECT
                COALESCE(NULLIF(model_name, ''), preset_name, 'unknown') AS model,
                provider,
                COUNT(*) AS requests,
                COALESCE(SUM(total_tokens), 0) AS total_tokens,
                ROUND(COALESCE(AVG(NULLIF(tps, 0)), 0), 1) AS avg_tps
            FROM usage_events
            {where_clause}
            GROUP BY model, provider
            ORDER BY total_tokens DESC
            """,
            params,
        ).fetchall()

    return {
        "days": days,
        "by_user": [dict(r) for r in user_rows],
        "by_model": [dict(r) for r in model_rows],
    }
