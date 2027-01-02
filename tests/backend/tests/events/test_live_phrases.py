"""가상 사용자가 쓰는 문장 파일을 고르고 검사하는 부분. 네트워크를 쓰지 않는다."""

import json
import random
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

LIVE = Path(__file__).resolve().parents[4] / "simulation/live"
sys.path.insert(0, str(LIVE))
import prepare  # noqa: E402

prepare.make()  # 회원 표는 저장소에 없다
import check_phrases  # noqa: E402
import live  # noqa: E402
import words  # noqa: E402

TOPICS = ["점심 메뉴", "출근길"]


def write(folder: Path, change=None) -> Path:
    rng = random.Random(3)
    say = lambda end: "".join(rng.choice("가나다라마바사아자차카타파하") for _ in range(18)) + end  # noqa: E731
    out = {"posts": [], "comments": [], "replies": [], "chats": []}
    for casual in (True, False):
        end = "했어" if casual else "했어요"
        for topic in TOPICS:
            for _ in range(3):
                out["posts"].append(
                    {
                        "topic": topic,
                        "casual": casual,
                        "title": say(""),
                        "content": say(end),
                        "tags": ["점심"],
                    }
                )
                out["comments"].append(
                    {"kind": "comment", "topic": topic, "casual": casual, "content": say(end)}
                )
        out["comments"] += [
            {"kind": "comment", "topic": None, "casual": casual, "content": say(end)}
            for _ in range(4)
        ]
        for kind in ("reply", "thanks"):
            out["replies"] += [
                {"kind": kind, "topic": None, "casual": casual, "content": say(end)}
                for _ in range(4)
            ]
        for people in (2, 3, 5):
            lines = [{"who": n % people, "text": say(end)} for n in range(10)]
            out["chats"].append(
                {"people": people, "casual": casual, "topic": TOPICS[0], "lines": lines}
            )
    if change:
        change(out)
    folder.mkdir(exist_ok=True)
    for name, items in out.items():
        text = "".join(
            json.dumps({"id": f"{name}-{n}"} | i, ensure_ascii=False) + "\n"
            for n, i in enumerate(items)
        )
        (folder / f"{name}.jsonl").write_text(text, encoding="utf-8")
    return folder


def checked(folder: Path, *more: str) -> tuple[int, str]:
    done = subprocess.run(
        [
            *(sys.executable, "-X", "utf8", str(LIVE / "check_phrases.py")),
            *(str(folder), "--topics", "2", *more),
        ],
        capture_output=True, encoding="utf-8",
    )  # fmt: skip
    return done.returncode, done.stdout + done.stderr


def test_good_files_pass(tmp_path):
    code, text = checked(write(tmp_path / "p"))
    assert code == 0 and "문제 없음" in text, text


@pytest.mark.parametrize(
    ("what", "change"),
    [
        ("링크", lambda o: o["posts"][0].update(content="여기 봐 https://a.example 좋아")),
        ("핸들", lambda o: o["comments"][0].update(content="@someone 이거 봤어")),
        ("글이 너무 김", lambda o: o["posts"][0].update(content="가" * 2001)),
        ("태그 형식", lambda o: o["posts"][0].update(tags=["점심 메뉴"])),
        ("모르는 소재", lambda o: o["posts"][0].update(topic="없는 소재")),
        ("같은 글", lambda o: o["replies"][1].update(content=o["replies"][0]["content"])),
        ("people과 who", lambda o: o["chats"][0].update(people=4)),
        ("빠진 필드", lambda o: o["posts"][0].pop("title")),
        ("반말인데 존댓말", lambda o: [i.update(casual=True) for i in o["comments"]]),
        ("소재나 말투가 빠짐", lambda o: o.update(posts=[p for p in o["posts"] if p["casual"]])),
        ("계절이 다름", lambda o: o["posts"][0].update(content="오늘 너무 덥다 냉면 먹자")),
        ("요일·날짜", lambda o: o["chats"][0]["lines"][0].update(text="월요일이라 그런가")),
        ("외국어 조각", lambda o: o["posts"][0].update(tags=["퇴근deseo"])),
        (
            "사진을 보는 듯한",
            lambda o: o["comments"][0].update(content="와 정말 멋지게 잘 찍으셨네요"),
        ),
        ("다른 문자", lambda o: o["chats"][0]["lines"][0].update(text="今日は 뭐 해")),
        ("다른 문자", lambda o: o["chats"][0]["lines"][0].update(text="하나라도 사 올 chứ")),
        ("화자 번호", lambda o: o["chats"][0]["lines"][0].update(text="0번님은 보고 계세요")),
        ("깨진 끝", lambda o: o["chats"][0]["lines"][0].update(text="그건 좀 무섭네/")),
        ("물음표가 잘못", lambda o: o["comments"][0].update(content="잘 봤어. 고마워?")),
        ("없는 사진을 본", lambda o: o["chats"][0]["lines"][0].update(text="사진 속 색이 곱네")),
    ],
)
def test_each_problem_is_found(tmp_path, what, change):
    code, text = checked(write(tmp_path / "p", change))
    assert code == 1 and what in text, text


def test_clean_copy_leaves_out_only_the_bad_ones(tmp_path):
    def change(out):
        out["comments"][0]["content"] = "잘 봤어. 고마워?"

    folder, clean = write(tmp_path / "p", change), tmp_path / "clean"
    code, text = checked(folder, "--clean", str(clean))
    lines = lambda f: (f / "comments.jsonl").read_text("utf-8").splitlines()  # noqa: E731
    assert code == 1 and lines(clean) == lines(folder)[1:], text
    assert checked(clean)[0] == 0


def test_least_used_first_and_remembered(tmp_path):
    folder, used, rng = write(tmp_path / "p"), tmp_path / "used.txt", random.Random(1)
    book = words.Book(folder, used)
    first = [book.post(rng, "출근길", True, [])["content"] for _ in range(2)]
    again = words.Book(folder, used)  # 다시 켜도 안 쓴 것부터 고른다
    third = again.post(rng, "출근길", True, [])["content"]
    assert len({*first, third}) == 3
    assert Counter(again.count.values()) == {1: 3}


def test_comment_fits_the_topic_and_tone(tmp_path):
    folder, rng = write(tmp_path / "p"), random.Random(1)
    book = words.Book(folder)
    items = [json.loads(x) for x in (folder / "comments.jsonl").read_text("utf-8").splitlines()]
    known = {i["content"]: (i["topic"], i["casual"]) for i in items}
    mine = book.post(rng, "점심 메뉴", False, [])["content"]
    said = lambda *args: known[book.comment(rng, *args).rstrip(".!~")]  # noqa: E731
    assert said(False, mine) == ("점심 메뉴", False)
    assert said(True, "실제 회원의 글") == (None, True)


def test_comment_follows_what_the_post_is_about(tmp_path):
    folder = write(tmp_path / "p")
    themes = {
        "운동": {"words": ["운동"], "casual": ["무릎 조심해"], "polite": ["무릎 조심하세요"]},
        "힘듦": {"words": ["지쳤"], "casual": ["좀 쉬어"], "polite": ["좀 쉬세요"]},
    }
    (folder / "themes.json").write_text(json.dumps(themes), encoding="utf-8")
    book, rng = words.Book(folder), random.Random(1)
    assert book.comment(rng, False, "아침 운동 시작").startswith("무릎 조심하세요")
    assert book.comment(rng, True, "운동하고 지쳤다").startswith("좀 쉬어")
    # 글에 맞는 말도 닳으면 그만 쓴다
    said = [book.comment(rng, False, "아침 운동 시작") for _ in range(40)]
    assert sum(text.startswith("무릎") for text in said) < 20


def test_ending_varies_but_the_words_stay():
    rng = random.Random(1)
    ends = {words.vary(rng, "저도 그래요.") for _ in range(40)}
    assert ends == {"저도 그래요", "저도 그래요.", "저도 그래요!", "저도 그래요~"}
    assert words.vary(rng, "언제부터예요?") == "언제부터예요?"
    assert {words.vary(rng, "웃겨 ㅋㅋㅋㅋ") for _ in range(40)} == {
        "웃겨 ㅋㅋ",
        "웃겨 ㅋㅋㅋ",
        "웃겨 ㅎㅎ",
    }


def test_ready_themes_are_clean():
    themes = json.loads((LIVE / "phrases/themes.json").read_text("utf-8"))
    for name, theme in themes.items():
        assert len(theme["casual"]) == len(set(theme["casual"])) >= 8, name
        for text in theme["casual"] + theme["polite"]:
            assert not [why for why, bad in check_phrases.BAD.items() if bad.search(text)], text
            assert not check_phrases.SEEN.search(text), text
        assert all(check_phrases.POLITE_END.search(text) for text in theme["polite"]), name


def test_without_files_the_old_sentences_are_used():
    book, rng = words.Book(None), random.Random(1)
    assert book.comment(rng, True, "글") in words.COMMENTS and book.chat(rng, 5) is None
    assert book.post(rng, "라떼", True, ["커피"])["tags"] == ["커피"]


def test_chat_fits_the_room(tmp_path):
    book, rng = words.Book(write(tmp_path / "p")), random.Random(1)
    assert {book.chat(rng, 2)["people"] for _ in range(6)} == {2}
    assert {book.chat(rng, 4)["people"] for _ in range(6)} == {3}
    assert {book.chat(rng, 20)["people"] for _ in range(30)} == {3, 5}


@pytest.mark.parametrize(
    ("text", "yes", "no"),
    [
        ("점심 뭐 먹지", 12, 20), ("출근길 지하철", 8, 15), ("퇴근길 노을 예쁘다", 18, 9),
        ("새벽 감성", 2, 12), ("그냥 심심하다", 3, None), ("어제 저녁에 먹은 국밥", 10, None),
        ("내일 아침 일찍 나가야지", 22, None), ("매일 아침에 커피", 21, None),
    ],
)  # fmt: skip
def test_time_words(text, yes, no):
    fits = words.hours_of(text)
    assert yes in fits and (no is None or no not in fits)


def test_posts_fit_the_hour(tmp_path):
    def change(out):
        for n, item in enumerate(p for p in out["posts"] if p["topic"] == "출근길"):
            item["content"] = f"출근길에 본 것 {n}"

    book, rng = words.Book(write(tmp_path / "p", change)), random.Random(1)
    assert book.post(rng, "출근길", True, [], 8)["content"].startswith("출근길에")
    assert book.post(rng, "출근길", True, [], 20) is None  # 대신 쓸 소재도 없으면 쓰지 않는다
    book.pools["post", "주말 계획", True] = [
        {"id": "x", "title": "산책", "content": "주말에 걷기", "tags": [], "hours": set(range(24))}
    ]
    assert book.post(rng, "출근길", True, [], 20)["content"] == "주말에 걷기"


def test_one_fitting_post_is_not_repeated(tmp_path):
    """퇴근 소재에 아침에 맞는 글이 하나뿐이어도 그 글만 되풀이하지 않는다."""

    def change(out):
        mine = [p for p in out["posts"] if p["topic"] == "출근길" and p["casual"]]
        for n, item in enumerate(mine):
            item["title"], item["content"] = "하루", f"퇴근하고 쉬는 중 {n}"
        mine[0]["content"] = "출근하자마자 배고프다"

    book, rng = words.Book(write(tmp_path / "p", change)), random.Random(1)
    pool = book.pools["post", "출근길", True]
    for item in pool:
        item["hours"] = {8} if "출근하자" in item["content"] else {19}
    book.pools["post", "주말 계획", True] = [
        {"id": f"x{n}", "title": "산책", "content": f"걷기 {n}", "tags": [], "hours": {8}}
        for n in range(3)
    ]
    said = [book.post(rng, "출근길", True, [], 8)["content"] for _ in range(4)]
    assert said[0] == "출근하자마자 배고프다" and len(set(said)) == 4
    assert book.post(rng, "출근길", True, [], 8)  # 모두 한 번씩 쓴 뒤에도 고른다


def test_old_posts_still_get_comments():
    rules = live.sys.modules["rules"]
    assert max(rules.freshness(300), rules.ASSUMED["old_post"]) == rules.ASSUMED["old_post"] > 0.1


def test_no_model_notes_in_the_shipped_files():
    """이야기에 딸린 댓글과 톡방까지, 화면에 나갈 말에 모델의 혼잣말이나 빈 자리가 없다."""

    def said(value):
        if isinstance(value, str):
            yield value
        for child in value if isinstance(value, list) else []:
            yield from said(child)

    odd, seen = [], 0
    for name in ("stories", "rooms"):
        for line in (live.PHRASES / f"{name}.jsonl").read_text("utf-8").splitlines():
            row = json.loads(line)
            talks = [i["text"] for talk in row.get("talks", []) for i in talk["lines"]]
            comments = [*said(list(row.get("comments", {}).values()))]
            texts = [*talks, *comments, row["title"], row.get("content", row["title"])]
            seen += len(texts)
            odd += [
                t
                for t in texts
                if re.search(
                    r"_|polite|casual|폴라이트|폴리트|폴이트|\d{5}|[가-힣]{15}|\b00 ?님|[{}<>]", t
                )
            ]
            odd += [t for t in comments if not re.search("[가-힣ㄱ-ㅎㅏ-ㅣ]", t)]
    assert seen and not odd, odd[:5]
