"""System prompt builder and dynamic skill context injector."""
from datetime import datetime, timezone, timedelta
import platform
from typing import List, Optional

from . import config

LOCAL_TZ = timezone(timedelta(hours=8))


def detect_relevant_skills(user_text: str, skills_map: dict) -> List[str]:
    low = (user_text or "").lower()
    matched = []
    for name, info in skills_map.items():
        kws = info.get("keywords") or []
        if kws and any(k in low for k in kws):
            matched.append(name)
    return matched[:2]


def build_system_prompt(
    mode: str = "normal",
    custom_prompt: Optional[str] = None,
    tool_names: Optional[List[str]] = None,
    allowed_tools: Optional[List[str]] = None,
    user_query: str = "",
) -> str:
    rt = config.load_runtime_config()
    eff_tools = allowed_tools if allowed_tools is not None else tool_names
    tools_str = ", ".join(eff_tools) if eff_tools else "none"

    skills_map = config.load_all_skills()
    skills_str = "\n".join(
        f"- `{name}`: {info['description'] or 'specialized skill'}"
        for name, info in skills_map.items()
    ) or "none"

    if custom_prompt and custom_prompt.strip():
        base = custom_prompt.strip()
    elif mode == "weak":
        base = rt.get("prompt_weak", config.DEFAULT_RUNTIME_CONFIG["prompt_weak"])
    elif mode == "strong":
        base = rt.get("prompt_strong", config.DEFAULT_RUNTIME_CONFIG["prompt_strong"])
    else:
        base = rt.get("prompt_normal", config.DEFAULT_RUNTIME_CONFIG["prompt_normal"])

    now = datetime.now(LOCAL_TZ)
    replacements = {
        "[time]": now.strftime("%Y-%m-%d %H:%M:%S"),
        "[date]": now.strftime("%Y-%m-%d"),
        "[user]": "User",
        "[os]": platform.system(),
        "[python]": platform.python_version(),
        "[cwd]": "/",
        "[tools_list]": tools_str,
        "[skills_list]": skills_str,
    }
    for tag, value in replacements.items():
        base = base.replace(tag, value)

    if rt.get("auto_inject_skills_for_small", True) and mode in ("weak", "normal") and user_query:
        matched = detect_relevant_skills(user_query, skills_map)
        if matched:
            injected = "\n\n".join(f"SKILL [{m}]:\n{skills_map[m]['body']}" for m in matched)
            base += f"\n\nACTIVE CONTEXT SKILLS:\n{injected}"

    return base