import json
import random
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict

DATA_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "messages.json"


@lru_cache
def load_messages() -> Dict[str, Any]:
    with open(DATA_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def get_initial_interrogation_message() -> str:
    msgs = load_messages()["interrogation"]["initial"]
    return random.choice(msgs)


def get_interrogation_status_text(
    detail_choice: str, name: str, selected_time: str = "20:00"
) -> str:
    templates = load_messages()["interrogation"]["status_templates"]
    template = templates.get(detail_choice, templates["ghosted"])
    return template.format(name=name, time=selected_time or "20:00")


def get_retry_message(retry_count: int) -> str:
    retries = load_messages()["interrogation"]["retry"]
    return retries.get(str(retry_count), retries["3"])


def get_event_message(key: str, **kwargs: Any) -> str:
    template = load_messages()["events"][key]
    return template.format(**kwargs)
