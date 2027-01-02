"""피드 밖에서 하는 일. life(사람마다 다른 하루)를 켠 회원만 한다.

검색 제안 고르기, 알림 읽고 답하기, 태그와 프로필 둘러보기, 저장한 글 다시 보기, 댓글 고치기를 화면이 부르는
순서대로 한다. 서비스에 없는 기능은 features.py가 끈다. 비율은 모두 실제 데이터가 쌓이기 전의 가정값이다.
"""

from __future__ import annotations

import random
import threading
import uuid
from datetime import UTC, date, datetime, timedelta
from urllib.parse import quote

import plan_day
import rules
import words

TYPE_MS = (180, 420)  # 한 글자를 치는 시간
PAUSE = 0.35  # 낱말 중간에 멈칫하는 비율. 0.22초 넘게 멈추면 화면이 자동완성을 부른다
PICK_WORD = 0.3  # 자동완성에 나온 말을 고르는 비율
PICK_FIX, PICK_OTHER, PICK_TAG = (
    0.6,
    0.5,
    0.3,
)  # 결과가 없을 때 맞춤법 제안, 다른 검색어, 비슷한 태그를 누르는 비율
OPEN_ALERTS = 0.8  # 새 알림이 있을 때 알림을 여는 비율
ALERTS_A_VISIT = 3  # 한 번에 열어 보는 알림
READ_ALL = 0.1
FOLLOW_BACK = 0.35
COME_BACK, COME_BACK_MIN = (
    0.25,
    (20, 90),
)  # 반응을 받은 사람이 그날 한 번 더 오는 비율과 그때까지의 시간
TREND_TAG = 0.08  # 홈에서 인기 태그나 내 관심 태그를 누르는 비율
POST_TAG = 0.04  # 연 글의 태그를 누르는 비율
AUTHOR = 0.05  # 연 글의 작성자 프로필에 가는 비율
PEOPLE_LIST = 0.2  # 프로필에서 팔로워나 팔로우 목록을 여는 비율
SAVED = 0.04  # 저장한 글을 다시 보는 비율
FIX_COMMENT, DROP_COMMENT = 0.02, 0.01  # 쓴 댓글을 고치거나 지우는 비율
WHY = 0.01  # 본 광고의 안내를 여는 비율
WRITE_BIO = 0.05  # 소개가 비어 있는 사람이 소개를 적는 비율
# 하루 두 번, 막 올라온 글 하나로 사람이 몰린다. 급상승은 5분에 10명 넘게 5초 이상 보고 직전 1시간의
# 3배가 돼야 하므로, 늘 많이 보는 추천 맨 위의 글로는 생기지 않는다.
BUZZ_HOURS, BUZZ_MINUTES = ((12, 13), (20.5, 22)), 10
BUZZ_JOIN, BUZZ_LATE = 0.6, 7  # 그때 보고 있던 사람 중 가는 비율과, 늦게 가는 사람의 시간(분)
BUZZ_OPEN = 0.5  # 그 글을 여는 비율
BUZZ_FRESH = 60  # 이보다 오래된 글(분)로는 몰리지 않는다
BUZZ_LOOK = (6, 20)  # 그 글을 보는 시간(초)


class Buzz:
    """정한 때에 막 올라온 글 하나로 이야기가 몰린다. 모든 방문이 함께 본다."""

    def __init__(self) -> None:
        self.lock, self.posts = threading.Lock(), {}

    def window(self, now: datetime, late: float = 0) -> tuple[date, int] | None:
        """지금이 몰리는 때면 그 이름. late분 뒤부터만 센다."""
        local = now.astimezone(plan_day.KST)
        minute = local.hour * 60 + local.minute + local.second / 60
        for n, (low, high) in enumerate(BUZZ_HOURS):
            begin = random.Random(f"buzz-{local.date()}-{n}").uniform(low, high) * 60
            if begin + late <= minute < begin + BUZZ_MINUTES:
                return local.date(), n
        return None

    def offer(self, now: datetime, items: list[dict]) -> None:
        """최신 탭을 받은 첫 사람의 맨 위 글이 그때의 글이 된다."""
        key = self.window(now)
        fresh = [
            item["id"] for item in items
            if now - datetime.fromisoformat(item["created_at"]) < timedelta(minutes=BUZZ_FRESH)
        ]  # fmt: skip
        if key and fresh:
            with self.lock:
                self.posts.setdefault(key, fresh[0])

    def hot(self, now: datetime, post_id: int) -> bool:
        key = self.window(now)
        return key is not None and self.posts.get(key) == post_id


BUZZ = Buzz()


class Explorer:
    """scenario.Visitor가 이어받는다."""

    picked = False  # 제안을 눌러 찾는 중이면 다시 치지 않는다

    # ---- 검색 ----

    def type_words(self, query: str) -> str:
        """검색창에 치는 동안. 멈칫할 때마다 자동완성을 받고, 마음에 들면 그것을 고른다."""
        rng = self.more
        if "autocomplete" not in self.can:
            self.wait(rng.randrange(2_000, 6_000))
            return query
        self.get("trend_tags", "/api/trends/tags")  # 검색창을 처음 열면 인기 태그를 함께 받는다
        self.wait(rng.randrange(600, 2_000))
        asked = ""
        for n in range(1, len(query) + 1):
            self.wait(rng.randrange(*TYPE_MS))
            ends = n == len(query) or query[n] == " "
            if not (ends or n > 1 and rng.random() < PAUSE):
                continue
            typed = query[:n].strip()
            self.wait(rng.randrange(220, 900))
            if typed == asked:
                continue
            asked = typed
            body = self.look_up("autocomplete", typed)
            offered = [word for word in (body or {}).get("items", []) if word != typed]
            if offered and rng.random() < PICK_WORD:
                self.wait(rng.randrange(400, 1_500))
                self.log.row("suggested.csv", self.visit["id"], "autocomplete")
                return offered[0]
        return query

    def look_up(self, name: str, phrase: str) -> dict | None:
        """검색어는 주소가 아니라 헤더로 보낸다."""
        head = {"X-Search-Prefix": quote(phrase)}
        status, body = self.client.call(name, "GET", f"/api/search/{name}", None, head)
        return body if status == 200 else None

    def suggested(self, query: str, scope: str, body: dict) -> str | None:
        """결과가 없을 때 화면이 주는 제안을 받아 하나를 고른다."""
        if "suggestions" not in self.can or query.startswith("#"):
            return None
        names = ("posts", "users", "tags") if scope == "all" else (scope,)
        counts = body.get("counts") or {}
        if any(counts.get(name) != 0 for name in names):
            return None
        rng = self.more
        fixes = (self.look_up("corrections", query) or {}).get("items", [])
        others = (self.look_up("reformulations", query) or {}).get("items", [])
        tags = (body.get("suggestions") or {}).get("tags") or []
        self.wait(rng.randrange(1_000, 4_000))
        if fixes and rng.random() < PICK_FIX:
            self.look_up("corrections", query)  # 화면은 누를 때 아직 유효한 제안인지 다시 묻는다
            self.log.row("suggested.csv", self.visit["id"], "correction")
            return fixes[0]["word"]
        if others and rng.random() < PICK_OTHER:
            self.log.row("suggested.csv", self.visit["id"], "reformulation")
            return others[0]
        if tags and rng.random() < PICK_TAG:
            self.log.row("suggested.csv", self.visit["id"], "tag")
            self.open_tag(tags[0])
        return None

    # ---- 몰림 ----

    def join_buzz(self) -> bool:
        """이야기가 도는 글을 보러 최신 탭에 다녀온다. 갔으면 True. 그때마다 한 번만 정한다."""
        now = self.clock.now()
        key = BUZZ.window(now)
        if not key or key in self.buzzed:
            return False
        mind = random.Random(f"buzz-{key}-{self.visit['account']}")
        if mind.random() >= BUZZ_JOIN:
            self.buzzed.add(key)
            return False
        if not BUZZ.window(now, mind.uniform(0, BUZZ_LATE)):
            return False
        self.buzzed.add(key)
        page = self.get("feed", "/api/feed", tab="latest")
        items = (page or {}).get("items", [])
        BUZZ.offer(self.clock.now(), items)
        place = next((n for n, i in enumerate(items) if i["id"] == BUZZ.posts.get(key)), None)
        self.log.row("buzz.csv", self.visit["id"], key[1], BUZZ.posts.get(key, ""), place)
        if place is None:
            return True
        came, self.surface = self.surface, "home_latest"
        self.feed_request, self.links = page.get("feed_request_id"), "feed_request_id" in page
        for position, post in enumerate(items[: place + 1], 1):
            if position <= place:  # 그 글까지 빨리 내린다
                ms = self.more.randrange(80, 500)
                self.exposed(post, new_id(self.more), self.surface, position, ms, "scroll")
            else:
                self.look(post, position, "navigate")
        self.surface = came
        return True

    # ---- 태그와 프로필 ----

    def open_home(self) -> None:
        """홈을 열면 옆에 인기 태그와 내 관심 태그가 함께 뜬다."""
        if "interest_tags" not in self.can:
            return
        found = [
            (self.get(name, path) or {}).get("items", [])
            for name, path in (("trend_tags", "/api/trends/tags"), ("my_tags", "/api/me/interest-tags"))
        ]  # fmt: skip
        self.home_tags = [tag["name"] for tags in found for tag in tags]

    def wander(self) -> None:
        """피드를 보다가 딴 곳에 들른다."""
        rng = self.more
        if self.home_tags and rng.random() < TREND_TAG:
            mine = [tag for tag in self.home_tags if any(tag in w or w in tag for w in self.words)]
            self.open_tag(rng.choice(mine or self.home_tags))
        if rng.random() < SAVED:
            handle = self.visit["member"]["handle"]
            self.get("profile", f"/api/users/{handle}")
            self.get("my_posts", f"/api/users/{handle}/posts")
            self.open_some("bookmarks", self.get("bookmarks", "/api/me/bookmarks"))

    def open_tag(self, name: str) -> None:
        self.open_some("tag", self.get("tag_posts", f"/api/tags/{quote(name, safe='')}/posts"))

    def open_some(self, where: str, page: dict | None) -> None:
        """글 목록을 훑고 한두 개를 연다. 여기서 연 글의 태그나 작성자로 또 옮겨 가지는 않는다."""
        rng, items = self.more, (page or {}).get("items", [])
        self.wait(rng.randrange(2_000, 9_000))
        self.log.row("wander.csv", self.visit["id"], where, len(items))
        self.away = True
        for post in rng.sample(items, min(len(items), rng.randint(1, 2))):
            self.detail(post)
            self.wait(rng.randrange(500, 2_500))
        self.away = False

    def after_detail(self, post: dict) -> None:
        rng = self.more
        if self.away:
            return
        if post.get("tags") and rng.random() < POST_TAG:
            self.open_tag(rng.choice(post["tags"]))
        elif post.get("author") and not post.get("is_mine") and rng.random() < AUTHOR:
            self.open_profile(post["author"]["handle"])

    def open_profile(self, handle: str) -> None:
        rng, path = self.more, f"/api/users/{handle}"
        who = self.get("profile", path)
        posts = self.get("my_posts", f"{path}/posts")
        if who is None:
            return
        self.wait(rng.randrange(3_000, 15_000))
        self.log.row("wander.csv", self.visit["id"], "profile", len((posts or {}).get("items", [])))
        if rng.random() < PEOPLE_LIST:
            kind = rng.choice(("followers", "following"))
            listed = (self.get(kind, f"{path}/{kind}") or {}).get("items", [])
            self.wait(rng.randrange(2_000, 8_000))
            self.log.row("wander.csv", self.visit["id"], kind, len(listed))
            other = rng.choice(listed)["handle"] if listed else None
            if other and other != self.visit["member"]["handle"]:
                handle = other
        if self.follows < rules.ASSUMED["follows_a_visit"] and rng.random() < FOLLOW_BACK / 2:
            if handle != who["handle"] or not who.get("followed_by_me"):
                self.follow_to(handle, "profile")

    def set_up_profile(self) -> None:
        """소개를 비워 둔 사람은 가끔 적는다."""
        bio = self.life.get("bio")
        if not bio or self.more.random() >= WRITE_BIO:
            return
        who = self.get("profile", f"/api/users/{self.visit['member']['handle']}")
        if who and who.get("bio") == "":
            self.wait(self.more.randrange(15_000, 60_000))
            status, _ = self.client.call("edit_profile", "PATCH", "/api/me/profile", {"bio": bio})
            if status == 200:
                self.log.row("wander.csv", self.visit["id"], "bio", 1)

    # ---- 알림 ----

    def see_alerts(self) -> None:
        """지난번에 다녀간 뒤 온 알림을 열어 읽고, 그 글에 가고, 답하고, 맞팔로우한다."""
        rng, since = self.more, datetime.fromtimestamp(self.life["since"], UTC)
        new = [item for item in self.unread() if datetime.fromisoformat(item["created_at"]) > since]
        if not new and not self.life["check"] or rng.random() >= OPEN_ALERTS:
            return
        page = self.get("alerts", "/api/me/notifications")
        handle = self.visit["member"]["handle"]
        listed = (self.get("following", f"/api/users/{handle}/following") or {}).get("items", [])
        known = {user["handle"] for user in listed}
        items = [item for item in (page or {}).get("items", []) if not item["read"]]
        self.wait(rng.randrange(2_000, 8_000))
        settled = [i["id"] for i in items if i["type"] == "follow" and actor(i) in known]
        self.mark_read(settled)
        items = [item for item in items if item["id"] not in settled]
        if items and rng.random() < READ_ALL:
            self.mark_read(None)
            return
        for item in items[:ALERTS_A_VISIT]:
            self.log.row("alerts.csv", self.visit["id"], item["type"])
            if item["type"] == "follow":
                if actor(item) and rng.random() < FOLLOW_BACK:
                    self.follow_to(actor(item), "alert")
                    self.mark_read([item["id"]])
            elif item["target_type"] == "post":
                self.mark_read([item["id"]])
                self.answer_alert(item)
            self.wait(rng.randrange(500, 3_000))
        if any(item["type"] in ("like", "comment", "reply", "mention") for item in new):
            if rng.random() < COME_BACK:
                self.visit["back"] = rng.uniform(*COME_BACK_MIN) * 60

    def unread(self) -> list[dict]:
        """메뉴의 숫자를 보고 안다. 화면이 30초마다 받는 알림에 들어 있다."""
        page = self.latest_alerts or {}
        return [item for item in page.get("items", []) if not item["read"]]

    def mark_read(self, ids: list[int] | None) -> None:
        if ids == []:
            return
        body = {"all": True} if ids is None else {"ids": ids}
        self.client.call("read_alerts", "POST", "/api/me/notifications/read", body)
        if ids is not None:  # 하나씩 읽으면 화면이 숫자를 새로 센다
            self.badges()

    def answer_alert(self, item: dict) -> None:
        """알림을 누르면 그 글이 열린다. 댓글이면 답글을 달기도 한다."""
        rng, post_id = self.more, item["target_id"]
        full = self.detail({"id": post_id, "title": "", "excerpt": ""})
        if not full or not self.social or item["type"] not in ("comment", "reply", "mention"):
            return
        if (
            self.comments >= rules.ASSUMED["comments_a_visit"]
            or rng.random() >= self.social["answer"]
        ):
            return
        page = self.get("comments", f"/api/posts/{post_id}/comments")
        theirs = [
            row for row in (page or {}).get("items", [])
            if row["status"] == "active" and not row["is_mine"] and not row["reply_count"]
            and (row.get("author") or {}).get("handle") == actor(item)
        ]  # fmt: skip
        if theirs:
            self.wait(rng.randrange(3_000, 12_000))
            self.comments += 1
            text = words.BOOK.thanks(rng, self.social["casual"], self.hour)
            self.say(
                "reply", f"/api/posts/{post_id}/comments",
                {"content": text, "reply_to_id": theirs[-1]["id"]},
            )  # fmt: skip

    # ---- 고치기와 광고 안내 ----

    def look_back(self, said: dict, text: str) -> None:
        """방금 쓴 댓글을 드물게 고치거나 지운다."""
        rng, path = self.more, f"/api/comments/{said['id']}"
        chance = rng.random()
        if chance < DROP_COMMENT:
            self.wait(rng.randrange(3_000, 20_000))
            if self.client.call("drop_comment", "DELETE", path)[0] == 204:
                self.log.row("wander.csv", self.visit["id"], "drop_comment", 1)
        elif chance < DROP_COMMENT + FIX_COMMENT:
            self.wait(rng.randrange(3_000, 20_000))
            plain = text.rstrip(".!~")
            new = rng.choice([plain + end for end in ("!", "~", " ㅎㅎ") if plain + end != text])
            if self.client.call("fix_comment", "PATCH", path, {"content": new})[0] == 200:
                self.log.row("wander.csv", self.visit["id"], "fix_comment", 1)

    def ask_why(self, token: str) -> None:
        if self.more.random() < WHY:
            self.get("ad_why", "/api/ads/why", token=token)
            self.wait(self.more.randrange(2_000, 6_000))


def new_id(rng: random.Random) -> str:
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


def actor(item: dict) -> str | None:
    return (item.get("actor") or {}).get("handle")
