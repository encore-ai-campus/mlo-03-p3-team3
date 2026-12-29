"""회원 표를 만든다. 씨앗이 고정이라 언제 만들어도 같다. 저장소에는 올리지 않는다.

python3 prepare.py          # 없을 때만 만든다
"""

import subprocess
import sys
from pathlib import Path

PEOPLE = 3050  # 끝 50명은 즉시 시험에만 쓴다
PERSONAS = Path(__file__).resolve().parents[1] / "personas"


def make() -> None:
    raw, people, ads = (
        PERSONAS / name for name in ("personas_data.csv", "personas_v2.csv", "ad_traits.csv")
    )
    steps = [
        (people, ["generate.py", "--n", str(PEOPLE), "--out", raw.name]),
        (people, ["build.py", raw.name, people.name, "--no-md"]),
        (ads, ["make_ad_traits.py"]),
    ]
    missing = {file for file in (people, ads) if not file.exists()}
    for file, command in steps:
        if file in missing:
            subprocess.run(
                [sys.executable, "-X", "utf8", *command],
                cwd=PERSONAS, check=True, stdout=subprocess.DEVNULL,
            )  # fmt: skip


if __name__ == "__main__":
    make()
