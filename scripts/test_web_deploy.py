"""web_deploy.py 단위 테스트. GitHub, HAProxy, 디스코드에는 접속하지 않는다."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from email.message import Message
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

import data_deploy
import web_deploy as deploy

SHA = "a" * 40
GOOD = ["deploy: backend", "deploy: green", "release: patch"]


def stats(first: str, second: str, pool="fastapi-server", prefix="fastapi") -> str:
    """HAProxy 상태표. first와 second는 '상태 사용중 대기'."""
    lines = ["# pxname,svname"]
    for number, state in ((1, first), (2, second)):
        up, active, backup = state.split()
        row = [""] * 21
        row[0], row[1], row[17], row[19], row[20] = pool, f"{prefix}{number}", up, active, backup
        lines.append(",".join(row))
    return "\n".join(lines)


BLUE_ACTIVE = stats("UP 1 0", "UP 0 1")
GREEN_ACTIVE = stats("UP 0 1", "UP 1 0")


def pull(labels, **changed) -> dict:
    head = {"ref": "develop", "repo": {"full_name": deploy.REPO}}
    pr = {"merged_at": "t", "merge_commit_sha": SHA, "base": {"ref": "main"}, "head": head}
    return {**pr, "labels": [{"name": name} for name in labels], **changed}


class DeployTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.reason = Path(folder.name) / "reason"
        self.commit = "p1 p2\nMerge pull request #1 from develop"
        self.replies: dict[str, object] = {"github": [pull(GOOD)], "stats": BLUE_ACTIVE}
        self.asked: list[str] = []
        self.git = MagicMock(side_effect=lambda *a: self.commit if a[0] == "log" else "")
        environ = {"HA_STATS": "http://haproxy/stats;csv", "BUILD_NUMBER": "7"}
        for changed in (
            patch.object(deploy, "urlopen", self.open),
            patch.object(deploy, "git", self.git),
            patch.object(deploy, "reason_file", lambda: self.reason),
            patch.object(deploy.time, "sleep"),
            patch.dict(os.environ, environ),
        ):
            changed.start()
            self.addCleanup(changed.stop)

    def open(self, request, timeout):
        name = "stats" if isinstance(request, str) else "github"
        self.asked.append(name)
        reply = self.replies[name]
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO((reply if isinstance(reply, str) else json.dumps(reply)).encode())

    def run_main(self, *args) -> str:
        with redirect_stdout(io.StringIO()) as out:
            deploy.main([*args])
        return out.getvalue().strip()

    def failed(self, *args) -> str:
        with self.assertRaises(Exception):
            self.run_main(*args)
        return self.reason.read_text(encoding="utf-8") if self.reason.exists() else ""

    def test_label_slot_must_be_the_standby(self):
        self.assertEqual(self.run_main("decide", "backend", SHA), "green")
        self.git.assert_called_with("cat-file", "-e", f"{SHA}:infra/jenkins/install_backend.sh")
        self.replies["stats"] = GREEN_ACTIVE
        self.assertIn("대기 슬롯 상태 불일치", self.failed("decide", "backend", SHA))

    def test_second_run_of_a_finished_deploy_is_skipped(self):
        done = f"backend blue -> green (192.0.2.2) {SHA[:8]}"
        self.replies["stats"] = GREEN_ACTIVE
        with patch.dict(os.environ, TMI_LAST=done):
            self.assertEqual(self.run_main("decide", "backend", SHA), "skip")
            # 되돌려서 green이 다시 대기 쪽이면 같은 커밋도 배포한다.
            self.replies["stats"] = BLUE_ACTIVE
            self.assertEqual(self.run_main("decide", "backend", SHA), "green")
        self.replies["stats"] = GREEN_ACTIVE
        for other in (
            done.replace(SHA[:8], "b" * 8),
            done.replace("blue -> green", "green -> blue"),
            "",
        ):
            with patch.dict(os.environ, TMI_LAST=other):
                self.assertIn("대기 슬롯 상태 불일치", self.failed("decide", "backend", SHA))

    def test_other_commits_are_skipped(self):
        self.assertEqual(self.run_main("decide", "frontend", SHA), "skip")
        self.replies["github"] = [pull(GOOD, merge_commit_sha="b" * 40)]
        self.asked.clear()
        self.assertEqual(self.run_main("decide", "backend", SHA), "skip")
        self.assertEqual(self.asked, ["github"] * 3)

    def test_plain_commit_does_not_ask_github(self):
        self.commit = "p1\ndocs: 회의록"
        self.assertEqual(self.run_main("decide", "backend", SHA), "skip")
        self.assertEqual(self.asked, [])
        self.commit = "p1\nfeat: 한 커밋으로 병합 (#12)"
        self.assertEqual(self.run_main("decide", "backend", SHA), "green")

    def test_wrong_labels_stop(self):
        self.replies["github"] = [pull([*GOOD, "deploy: blue"])]
        self.assertIn("PR 라벨 검사 실패", self.failed("decide", "backend", SHA))
        self.assertNotIn("stats", self.asked)

    def test_standby_needs_both_servers_healthy(self):
        self.assertEqual(self.run_main("standby", "backend"), "green")
        self.replies["stats"] = GREEN_ACTIVE
        self.assertEqual(self.run_main("standby", "backend"), "blue")
        for state in ("DOWN 0 1", "UP 1 0"):
            self.replies["stats"] = stats("UP 1 0", state)
            self.assertIn("서버 DOWN", self.failed("standby", "backend"))
        self.replies["stats"] = stats("UP 1 0", "UP 0 1", "nginx-server", "nginx")
        self.assertEqual(self.run_main("standby", "frontend"), "green")

    def test_reasons_do_not_carry_error_text(self):
        limit = Message()
        limit["X-RateLimit-Remaining"] = "0"
        url = "https://api.github.com/repos/x"
        for error, wanted in (
            (HTTPError(url, 403, "secret", limit, None), "GitHub API HTTP 403 · 요청 한도 초과"),
            (HTTPError(url, 500, "secret", Message(), None), "GitHub API HTTP 500"),
            (URLError("secret: connection refused"), "대상 서버가 연결을 거부함"),
            (URLError("secret"), ""),
        ):
            self.replies["github"] = error
            self.reason.unlink(missing_ok=True)
            self.assertEqual(self.failed("decide", "backend", SHA), wanted)
            self.assertTrue(
                not wanted
                or deploy.SAFE.fullmatch(wanted)
                or wanted in dict(deploy.REASONS).values()
            )

    def test_messages(self):
        base = {"BUILD_NUMBER": "7", "DEPLOY_SHA": SHA, "DECISION": "deploy", "TMI_MS": "61000"}
        base |= {"OLD": "blue", "SLOT": "green", "TMI_STEP": "Switch HAProxy and verify"}

        def fields(detail="", **env):
            made = deploy.message("backend", {**base, **env}, detail)
            return made["title"], {f["name"]: f["value"] for f in made["fields"]}

        title, found = fields(TMI_RESULT="SUCCESS", TMI_VERIFIED="yes")
        self.assertEqual(title, "TMI | 백엔드 · FastAPI #7 | 전환 검증 완료")
        self.assertEqual((found["슬롯"], found["소요 시간"]), ("BLUE → GREEN", "1분 1초"))
        title, _ = fields(TMI_RESULT="SUCCESS", TMI_VERIFIED="yes", TMI_MS="180000")
        self.assertIn("[지연]", title)
        title, found = fields(TMI_RESULT="FAILURE")
        self.assertIn("[긴급 확인] 실패", title)
        self.assertEqual(found["실패 사유"], "HAProxy 전환 또는 전환 후 검증 실패")
        self.assertIn("우선 조치", found)
        title, found = fields("비밀 문장", TMI_RESULT="FAILURE", TMI_STEP="Package")
        self.assertEqual(found["실패 사유"], "배포 패키지 생성 또는 검사 실패")
        self.assertEqual(
            [line[0] for line in found["단계별 결과"].splitlines()], list("✅✅❌➖➖➖➖")
        )
        _, found = fields(TMI_RESULT="FAILURE", TMI_STEP="Select standby", TMI_FAIL_CODE="slot")
        self.assertEqual(found["실패 사유"], deploy.CODES["slot"])
        _, found = fields("sns · npm ci 실패", TMI_RESULT="FAILURE", TMI_STEP="Package")
        self.assertEqual(found["실패 사유"], "sns · npm ci 실패")

    def test_send_hides_the_webhook(self):
        opener = MagicMock()
        with patch.object(data_deploy, "build_opener", return_value=opener):
            for url in (
                "https://example.com/api/webhooks/1/x",
                "http://discord.com/api/webhooks/1/x",
            ):
                with patch.dict(os.environ, TMI_DISCORD_URL=url):
                    with self.assertRaisesRegex(SystemExit, "webhook format"):
                        data_deploy.send({})
            opener.open.assert_not_called()
            url = "https://discord.com/api/webhooks/1/secret"
            with patch.dict(os.environ, TMI_DISCORD_URL=url):
                opener.open.side_effect = URLError(url)
                with self.assertRaises(SystemExit) as caught:
                    data_deploy.send({})
        self.assertNotIn("secret", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
