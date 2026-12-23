"""행동 이벤트의 형식 파일을 만든다. 형식을 바꾸면 backend에서 다시 실행한다.

python -m app.modules.events.contracts
"""

import json
from pathlib import Path

from app.modules.events.schemas import AD_EVENTS, POST_EVENTS, contract

FOLDER = Path(__file__).resolve().parents[4] / "contracts/events"


def files() -> dict[Path, str]:
    result = {}
    for model in POST_EVENTS + AD_EVENTS:
        schema = contract(model)
        path = FOLDER / f"{schema['title'].replace(' ', '.')}.json"
        result[path] = json.dumps(schema, ensure_ascii=False, indent=2) + "\n"
    return result


if __name__ == "__main__":
    for path, text in files().items():
        path.write_text(text, encoding="utf-8", newline="\n")
        print(path.name)
