"""Main entry point for YAllamaUI web server."""
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT_DIR))

from server import config

if __name__ == "__main__":
    import uvicorn

    rt = config.load_runtime_config()
    host = str(rt.get("web_host") or config.DEFAULT_WEB_HOST)
    port = int(rt.get("web_port") or config.DEFAULT_WEB_PORT)
    ver = config.get_app_version()

    print(f"========================================")
    print(f" {config.APP_NAME} {ver}")
    print(f" Made by lolokeia")
    print(f"========================================")

    uvicorn.run("server.server:app", host=host, port=port)
