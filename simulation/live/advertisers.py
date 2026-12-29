"""가상 회사의 광고. 가입과 글쓰기는 live.py가 회원과 함께 한다(config.json의 companies).

    python3 advertisers.py ads     # 광고주 등록과 충전이 끝난 뒤. 광고를 만들어 심사에 낸다
    python3 advertisers.py images  # ad-images의 사진을 붙여 다시 심사에 낸다. 사진마다 소재 하나
    python3 advertisers.py links   # 있던 소재의 연결 주소를 LINKS로 바꿔 다시 심사에 낸다
    python3 advertisers.py check   # 계정, 잔액, 심사 상태를 본다. 바꾸는 것은 없다

뒤에 파일 이름을 붙이면(예: check advertisers.next10.json) 그 회사들만 한다. 계정이 없으면 처음에 가입한다.
광고주 등록, 충전, 심사는 관리자 화면에서 사람이 한다. 다시 실행해도 이미 한 일은 하지 않는다.
비밀번호는 가상 회원과 같은 파일에서 읽고 출력하지 않는다.
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import live

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("TMI_SIM_ROOT", HERE))  # config.json과 state가 있는 폴더
FOLDER = ROOT / "state/advertisers"
SITE = "ads.mytmi.kro.kr"
IMAGES = ROOT / "ad-images"  # <회원 아이디>_1.jpg, _2.jpg ... 한 장에 5MB까지
TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
# 광고를 누르면 여는 곳. 가상 회사라 홈페이지가 없어 소재마다 돌아가며 쓴다.
LINKS = ("https://www.google.com/", "https://www.naver.com/", "https://www.coupang.com/")
DAYS, TOTAL, DAILY = 7, 100_000, 20_000  # 광고 기간, 가상 원


def packed(file: Path) -> tuple[str, bytes]:
    """사진 한 장을 올리는 양식(multipart/form-data)으로 싼다."""
    line = f"tmi-{uuid.uuid4().hex}"
    head = (
        f'--{line}\r\nContent-Disposition: form-data; name="file"; filename="{file.name}"\r\n'
        f"Content-Type: {TYPES[file.suffix.lower()]}\r\n\r\n"
    )
    body = head.encode() + file.read_bytes() + f"\r\n--{line}--\r\n".encode()
    return f"multipart/form-data; boundary={line}", body


class Company:
    def __init__(self, row: dict, config: dict, password: str, turn: int = 0) -> None:
        self.turn = turn  # 회사마다 첫 주소를 다르게 한다
        self.row, self.path = row, FOLDER / f"{row['handle']}.json"
        self.done = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        who = {
            "email": f"{row['handle']}@sim.tmi.invalid",
            "handle": row["handle"],
            "nickname": row["name"],
        }
        members, log = live.Members(FOLDER / "members.txt"), live.Log(FOLDER)
        guard = live.Guard(config, live.Stopper(FOLDER))
        self.sns = live.Client(config, who, password, guard, log, members)
        self.ads = live.Client(config | {"name": SITE}, who, password, guard, log, members)

    def save(self, **got) -> None:
        self.done |= got
        self.path.write_text(json.dumps(self.done, ensure_ascii=False, indent=1), encoding="utf-8")

    def call(self, client: live.Client, method: str, path: str, body=None) -> dict:
        status, answer = client.call(path.rsplit("/", 1)[-1], method, path, body)
        if status not in (200, 201):
            answer = answer or {}
            detail = answer.get("message") or answer.get("code")
            raise SystemExit(f"{self.row['name']}: {method} {path} → {status} {detail}")
        return answer

    def advertise(self) -> str:
        ad = self.row["ad"]
        if "campaign" not in self.done:
            begin = datetime.now(live.plan_day.KST).replace(microsecond=0)
            body = {
                "name": ad["campaign"],
                "starts_at": begin.isoformat(),
                "ends_at": (begin + timedelta(days=DAYS)).isoformat(),
                "total_budget": TOTAL,
                "daily_budget": DAILY,
            }
            made = self.call(self.ads, "POST", "/api/advertiser/campaigns", body)
            self.save(campaign=made["campaign_id"])
        campaign = f"/api/advertiser/campaigns/{self.done['campaign']}"
        if "group" not in self.done:
            body = {"name": self.row["field"], "targeting": {"tags": ad["tags"]}}
            self.save(group=self.call(self.ads, "POST", f"{campaign}/groups", body)["group_id"])
        if "creative" not in self.done:
            self.save(creative=self.creative())
        # 심사 중에는 고칠 수 없으므로, 준비된 사진이 있으면 붙인 뒤에 낸다.
        if self.files() and not self.done.get("submitted"):
            return self.picture()
        self.submit()
        return f"캠페인 {self.done['campaign']}, 소재 {self.done['creative']}, 심사 신청함"

    def link(self, number: int) -> str:
        return LINKS[(self.turn + number) % len(LINKS)]

    def creative(self, number: int = 0, **more) -> int:
        ad = self.row["ad"]
        body = {
            "name": ad["headline"],
            "headline": ad["headline"],
            "body": ad["body"],
            "landing_url": self.link(number),
        }
        path = f"/api/advertiser/ad-groups/{self.done['group']}/creatives"
        return self.call(self.ads, "POST", path, body | more)["creative_id"]

    def submit(self) -> None:
        if not self.done.get("submitted"):
            self.call(
                self.ads, "POST", f"/api/advertiser/campaigns/{self.done['campaign']}/submit", {}
            )
            self.save(submitted=datetime.now(live.plan_day.KST).isoformat(timespec="seconds"))

    def files(self) -> list[Path]:
        found = IMAGES.glob(f"{self.row['handle']}_*")
        return sorted(f for f in found if f.suffix.lower() in TYPES)

    def picture(self) -> str:
        """첫 사진은 있던 소재에 붙이고, 나머지는 같은 문구의 소재를 새로 만들어 붙인다."""
        used = dict(self.done.get("images", {}))
        for file in self.files():
            if file.name in used:
                continue
            media = self.call(self.ads, "POST", "/api/advertiser/media", packed(file))["media_id"]
            self.save(submitted=None)
            if used:
                name = f"{self.row['ad']['headline']} {file.stem.rsplit('_', 1)[1]}"
                used[file.name] = self.creative(len(used), name=name, media_id=media)
            else:
                path = f"/api/advertiser/ad-creatives/{self.done['creative']}"
                self.call(self.ads, "PATCH", path, {"media_id": media})
                used[file.name] = self.done["creative"]
            self.save(images=used)
        if not used:
            return "사진이 없어 그대로 둠"
        self.submit()
        return f"사진 {len(used)}장, 소재 {sorted(used.values())}, 심사 신청함"

    def relink(self) -> str:
        """있던 소재의 주소를 바꾼다. 캠페인은 멈추지 않고, 바꾼 소재만 승인될 때까지 빠진다."""
        mine = sorted(self.done.get("images", {}).values()) or [self.done["creative"]]
        linked = dict(self.done.get("links", {}))
        for number, creative in enumerate(mine):
            url = self.link(number)
            if linked.get(str(creative)) == url:
                continue
            self.save(submitted=None)
            path = f"/api/advertiser/ad-creatives/{creative}"
            self.call(self.ads, "PATCH", path, {"landing_url": url})
            linked[str(creative)] = url
            self.save(links=linked)
        self.submit()
        return f"{linked}, 심사 신청함"

    def check(self) -> str:
        page = self.call(self.sns, "GET", f"/api/users/{self.row['handle']}/posts")
        said = f"글 {len(page['items'])}개"
        status, profile = self.ads.call("profile", "GET", "/api/advertiser/profile")
        if status != 200:
            return f"{said}, 광고주 등록 전({status})"
        money = self.call(self.ads, "GET", "/api/advertiser/billing/summary")
        rows = self.call(self.ads, "GET", "/api/advertiser/campaigns")["items"]
        return f"{said}, 광고주 {profile['status']}, 잔액 {money}, 캠페인 {rows}"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    FOLDER.mkdir(parents=True, exist_ok=True)
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    password = live.read_password()
    step = {
        "ads": Company.advertise,
        "images": Company.picture,
        "links": Company.relink,
        "check": Company.check,
    }[sys.argv[1]]
    file = HERE / (sys.argv[2] if len(sys.argv) > 2 else "advertisers.json")
    rows = json.loads(file.read_text(encoding="utf-8"))
    for turn, row in enumerate(rows):
        done = step(Company(row, config, password, turn))
        print(f"{row['name']} @{row['handle']}: {done}", flush=True)


if __name__ == "__main__":
    main()
