import json
from collections.abc import Mapping


def render_json(data: Mapping[str, object]) -> str:
    return json.dumps(data, indent=2, ensure_ascii=True) + "\n"
