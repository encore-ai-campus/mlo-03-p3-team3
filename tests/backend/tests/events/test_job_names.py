"""예약 이름, Spark 앱 이름, 예약 시각을 infra/spark/README.md의 규칙과 대조한다."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
CODE = ROOT / "data-pipelines/transforms"
TIMERS = {
    path.stem.split("@")[1]: path for path in (ROOT / "infra/systemd").glob("tmi-*-batch@*.timer")
}
STREAMS = ("usage_hourly", "abuse_watch", "post_surge", "user_interest_live")
FILES = {"rank_recent": "search_rank_hourly"}  # 예약 이름과 파일 이름이 다른 작업
HOURLY = {"rank_recent", "hourly_tags", "content_hourly"}


@pytest.mark.parametrize("job", sorted({*TIMERS, *STREAMS}))
def test_app_name_is_the_job_id(job):
    source = (CODE / f"{FILES.get(job, job)}.py").read_text("utf-8")
    names = {name.split(" ")[0] for name in re.findall(r'"(tmi-[^"]+)"', source)}
    assert "tmi-" + job.replace("_", "-") in names


@pytest.mark.parametrize("job", sorted(TIMERS))
def test_daily_batches_leave_the_hourly_slot(job):
    text = TIMERS[job].read_text("utf-8")
    clock = r"^OnCalendar=.*\*-\*-\* (\*|\d\d(?:,\d\d)*):(\d\d):00"
    [(hour, minute)] = re.findall(clock, text, re.M)
    assert (hour == "*") == (job in HOURLY)
    if job != "ad_mart":  # 규칙보다 먼저 06:00에 자리 잡았다.
        assert (int(minute) < 14) == (job in HOURLY)
