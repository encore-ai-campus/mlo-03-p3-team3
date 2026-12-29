"""받은 문장 파일(posts, comments, replies, chats .jsonl)을 검사한다.

    python3 check_phrases.py phrases            # 형식과 내용 검사
    python3 check_phrases.py phrases --topics 5 # 시범분처럼 소재가 일부만 있을 때

문제가 하나라도 있으면 1로 끝난다. 길이와 말투 비교, 사람이 볼 표본도 보여 준다.
"""

import argparse
import csv
import json
import random
import re
from collections import Counter
from pathlib import Path
from statistics import quantiles

HERE = Path(__file__).resolve().parent
BAD = {
    "링크": re.compile(r"https?://|www\.|\.(com|net|kr|io)\b", re.I),
    "핸들": re.compile(r"@\w"),
    "전화번호": re.compile(r"\d{2,4}[- .]\d{3,4}[- .]\d{4}"),
    "이메일": re.compile(r"\S+@\S+\.\S+"),
    "본문 해시태그": re.compile(r"#\S"),
    "없는 사진 언급": re.compile(
        r"사진(처럼|에서|에 |을 보|은 어제|은 오늘|첨부)|첨부(한|된)|위 사진|아래 사진"
    ),
    "계절이 다름(겨울에 씀)": re.compile(
        r"여름|에어컨|선풍기|무더|더위|덥다|더워|덥네|덥습|벚꽃|장마|단풍|냉면|물놀이|피서|모기|매미"
    ),
    "요일·날짜": re.compile(r"[월화수목금토일]요일|크리스마스|추석|설날|\d+월 ?\d+일"),
    "한글에 붙은 외국어 조각": re.compile(
        r"[가-힣][a-z]{3,}|[a-z]{3,}[가-힣](?![은는이가을를의에도로와과랑])"
    ),
    "채우지 않은 자리": re.compile(r"\{\w*\}|\[[^\]]*\]|OO|○○|\b00 ?님"),
    "AI 말투": re.compile(r"언어 모델|인공지능으로서|AI로서|물론입니다[.!]"),
    "다른 문자": re.compile(
        r"[\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u024f\u1e00-\u1eff\u3040-\u30ff\u4e00-\u9fff\u0400-\u04ff\u0e00-\u0e7f\ufffd]"
    ),
    "화자 번호": re.compile(r"\d번\s?님|화자\s?\d"),
    "깨진 끝": re.compile(r"[/\\|]\s*$|-_ ?-|\*\*"),
    "물음표가 잘못 붙음": re.compile(r"(나도 그래|(?<!안 )고마워|응원할게|응원해)\s*\?"),
}
# 톡방에는 글만 보낸다. 사진이나 영상이 올라와 있는 것처럼 말하면 안 된다.
SENT = re.compile(
    r"사진 속|사진으로 (봤|보|만)|현상본|방 사진|사진들? (보낼|올릴)|(보낸|올린|올라온) (사진|영상)"
    r"|사진이 (너무|생각보다)|사진 결과 나온"
)
POLITE_END = re.compile(r"(요|니다|니까|세요|죠|까요|네요)[\s.!?~…ㅋㅎㅠㅜ^)]*$")
# 댓글은 글만 보고 쓴다. 사진을 보고 있는 것처럼 말하면 안 된다.
SEEN = re.compile(
    r"(찍으셨네|찍었네|찍었다|담겼|담았|담으셨)|(사진|그림자|빛|색감|구도).{0,12}(예쁘|예뻐|멋지|좋네|좋다|대박)"
    r"|보정|밝게 조절|조금만 밝|어디서 찍|언제 찍|어떻게 찍|한참 봤"
)
FIELDS = {
    "posts": {"id", "topic", "casual", "title", "content", "tags"},
    "comments": {"id", "kind", "topic", "casual", "content"},
    "replies": {"id", "kind", "topic", "casual", "content"},
    "chats": {"id", "people", "casual", "topic", "lines"},
}


def texts(name: str, item: dict) -> list[str]:
    if name == "chats":
        return [line["text"] for line in item["lines"]]
    return ([item["title"]] if name == "posts" else []) + [item["content"]]


def shape(name: str, item: dict, topics: set[str]) -> list[str]:
    if missing := FIELDS[name] - item.keys():
        return [f"빠진 필드 {sorted(missing)}"]
    out = []
    if not isinstance(item["casual"], bool):
        out.append("casual은 true/false")
    if item["topic"] is not None and item["topic"] not in topics:
        out.append(f"모르는 소재 {item['topic']}")
    if any(not isinstance(t, str) or not t.strip() or t != t.strip() for t in texts(name, item)):
        return [*out, "빈 글이나 앞뒤 공백"]
    if name == "posts":
        if item["topic"] is None:
            out.append("글에는 소재가 필요함")
        if len(item["title"]) > 100 or len(item["content"]) > 2000:
            out.append("글이 너무 김")
        tags = item["tags"]
        if len(tags) > 5 or any(not t or re.search(r"[\s#]", t) or len(t) > 30 for t in tags):
            out.append("태그 형식")
    elif name == "chats":
        who = [line["who"] for line in item["lines"]]
        if not 2 <= item["people"] <= 5 or set(who) != set(range(item["people"])):
            out.append("people과 who가 맞지 않음")
        if any(len(line["text"]) > 100 for line in item["lines"]) or not 4 <= len(who) <= 20:
            out.append("대화 길이")
    else:
        kinds = {"comment"} if name == "comments" else {"reply", "thanks"}
        if item["kind"] not in kinds:
            out.append(f"모르는 kind {item['kind']}")
        if len(item["content"]) > 500:
            out.append("댓글이 너무 김")
    return out


def pieces(text: str) -> set[str]:
    text = re.sub(r"\s+", "", text)
    return {text[n : n + 4] for n in range(max(1, len(text) - 3))}


def look_alike(items: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """네 글자 조각의 70% 이상이 같은 쌍. 조각이 드문 것부터 찾아 빠르게 본다."""
    sets = {key: pieces(text) for key, text in items if len(text) >= 12}
    seen = Counter(piece for own in sets.values() for piece in own)
    index, out = {}, []
    for key, own in sets.items():
        rare = sorted(own, key=lambda p: (seen[p], p))[: len(own) - int(len(own) * 0.7) + 1]
        near = {other for piece in rare for other in index.get(piece, ())}
        for other in near:
            both = len(own & sets[other])
            if both / len(own | sets[other]) >= 0.7:
                out.append((other, key))
        for piece in rare:
            index.setdefault(piece, []).append(key)
    return out


def spread(values: list[int]) -> str:
    if len(values) < 2:
        return str(values)
    cut = quantiles(values, n=100, method="inclusive")
    return "/".join(f"{cut[n - 1]:.0f}" for n in (10, 25, 50, 75, 90))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    ap.add_argument("--topics", type=int, help="들어 있어야 하는 소재 수. 기본은 전체")
    ap.add_argument("--sample", type=int, default=12)
    ap.add_argument("--clean", type=Path, help="문제가 있는 것을 뺀 사본을 쓸 폴더")
    args = ap.parse_args()
    with (HERE.parent / "personas/personas_v2.csv").open(encoding="utf-8-sig") as f:
        topics = {row["자주_다루는_소재"] for row in csv.DictReader(f)}
    korean = json.loads((HERE / "korean-posts.json").read_text(encoding="utf-8"))
    problems, ids, rng = Counter(), Counter(), random.Random(1)
    shown: dict[str, list[str]] = {}
    kept: dict[str, list[dict]] = {}
    broken: set[str] = set()

    def report(what: str, where: str) -> None:
        problems[what] += 1
        shown.setdefault(what, []).append(where)

    for name in FIELDS:
        path = args.folder / f"{name}.jsonl"
        if not path.exists():
            report("파일 없음", path.name)
            continue
        items = []
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            try:
                item = json.loads(line)
                wrong = shape(name, item, topics)
            except (json.JSONDecodeError, KeyError, TypeError, AttributeError) as error:
                report("읽을 수 없는 줄", f"{name}:{number} {type(error).__name__}")
                continue
            for what in wrong:
                report(what, f"{name}:{number}")
            if wrong:
                continue
            items.append(item)
            ids[item["id"]] += 1
            for text in texts(name, item) + item.get("tags", []):
                if name == "comments" and SEEN.search(text):
                    report("사진을 보는 듯한 댓글", f"{item['id']} {text[:60]}")
                    broken.add(item["id"])
                if name == "chats" and SENT.search(text):
                    report("없는 사진을 본 대화", f"{item['id']} {text[:60]}")
                    broken.add(item["id"])
                for what, pattern in BAD.items():
                    if pattern.search(text):
                        report(what, f"{item['id']} {text[:60]}")
                        broken.add(item["id"])
        kept[name] = items
        if not items:
            continue
        whole = [(item["id"], " ".join(texts(name, item))) for item in items]
        same = Counter(text for _, text in whole)
        for text, n in same.items():
            if n > 1:
                report("같은 글", f"{name} {n}번 {text[:50]}")
        pairs = [(a, b) for a, b in look_alike(whole)]
        by_id = dict(whole)
        pairs = [(a, b) for a, b in pairs if by_id[a] != by_id[b]]
        if len(pairs) > len(items) * 0.02:
            for a, b in pairs:
                report("거의 같은 글(2% 초과)", f"{by_id[a][:40]} | {by_id[b][:40]}")
        body = [t for item in items for t in texts(name, item)[-1 if name != "chats" else 0 :]]
        real = korean["post" if name == "posts" else "reply"]["length_chars_no_media"]
        polite = [
            sum(bool(POLITE_END.search(texts(name, i)[-1])) for i in items if i["casual"] is c)
            / max(1, sum(i["casual"] is c for i in items))
            for c in (True, False)
        ]
        print(f"\n[{name}] {len(items):,}개, 비슷한 쌍 {len(pairs):,}개")
        print(f"  길이 10/25/50/75/90% {spread([len(t) for t in body])}", end="")
        print(
            ""
            if name == "chats"
            else "  (실제 "
            + "/".join(f"{real[k]:.0f}" for k in ("p10", "p25", "p50", "p75", "p90"))
            + ")"
        )
        print(f"  존댓말로 끝남: 반말 {polite[0]:.0%}, 존댓말 {polite[1]:.0%}")
        if polite[0] > 0.1:
            report("반말인데 존댓말", f"{name} {polite[0]:.0%}")
        for word in ("진짜", "비 ", "날씨", "대박"):
            share = sum(word in text for _, text in whole) / len(whole)
            if share > 0.12:
                print(f"  '{word.strip()}'가 든 것 {share:.0%}")
        if name in ("posts", "comments"):
            cells = Counter((i["topic"], i["casual"]) for i in items if i["topic"])
            have = {topic for topic, _ in cells}
            want = args.topics or len(topics)
            print(
                f"  소재 {len(have)}개, 소재·말투마다 {min(cells.values(), default=0)}~{max(cells.values(), default=0)}개"
            )
            if len(have) < want or any((t, c) not in cells for t in have for c in (True, False)):
                report("소재나 말투가 빠짐", f"{name} {len(have)}/{want}")
        else:
            print(
                f"  나눔: {dict(Counter((i.get('kind') or i['people'], '반말' if i['casual'] else '존댓말') for i in items))}"
            )
        for item in rng.sample(items, min(args.sample // 4, len(items))):
            print("   ·", " / ".join(texts(name, item))[:160])
    for key, n in ids.items():
        if n > 1:
            report("번호 겹침", key)
    print(
        "\n"
        + (
            "문제 없음"
            if not problems
            else "문제 " + ", ".join(f"{k} {n}" for k, n in problems.items())
        )
    )
    if args.clean:
        args.clean.mkdir(parents=True, exist_ok=True)
        for name, items in kept.items():
            good = [i for i in items if i["id"] not in broken]
            text = "".join(json.dumps(i, ensure_ascii=False) + "\n" for i in good)
            (args.clean / f"{name}.jsonl").write_text(text, encoding="utf-8", newline="\n")
        print(f"{len(broken)}개를 빼고 {args.clean}에 저장")
    for what, where in shown.items():
        for line in where[:15]:
            print(f"  {what}: {line}")
    return bool(problems)


if __name__ == "__main__":
    raise SystemExit(main())
