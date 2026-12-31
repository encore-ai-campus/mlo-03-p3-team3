import importlib.util
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

PATH = Path(__file__).resolve().parents[1] / "infra/jenkins/switch_haproxy.py"
IPS = {"blue": "10.0.0.4", "green": "10.0.0.5"}
CONFIG = """\
frontend web
    bind *:80
    default_backend fastapi-server

backend fastapi-server
    server fastapi1 10.0.0.4:8000 check
    server fastapi2 10.0.0.5:8000 check backup

backend admin-api
    option httpchk GET /api/health
    server a1 10.0.0.4:8020 check inter 2s  # 관리자
    server a2 10.0.0.5:8020 backup check inter 2s

backend advertiser-api
    server d1 10.0.0.4:8010 check
    server d2 10.0.0.5:8010 check backup

backend nginx-server
    server nginx1 10.0.0.2:80 check backup
    server nginx2 10.0.0.3:80 check

backend sns-web
    server w1 10.0.0.2:8080 check
    server w2 10.0.0.3:8080 check backup

backend admin-web
    server x1 10.0.0.2:8081 check
    server x2 10.0.0.3:8081 check backup

backend advertiser-web
    server y1 10.0.0.2:8082 check
    server y2 10.0.0.3:8082 check backup
"""
SITES = ["www.example.com", "admin.example.com", "ads.example.com"]


def load():
    # fcntl은 리눅스에만 있다. 설정을 바꾸는 부분만 시험하므로 빈 모듈로 대신한다.
    spec = importlib.util.spec_from_file_location("switch_haproxy", PATH)
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, {"fcntl": mock.Mock()}):
        spec.loader.exec_module(module)
    return module


switch = load()


class SwitchTest(unittest.TestCase):
    def test_moves_every_service_and_keeps_other_lines(self):
        changed = switch.change(CONFIG, IPS, "green")
        pools = switch.find(changed, IPS)
        self.assertEqual({p["port"] for p in pools.values()}, {"8000", "8010", "8020"})
        self.assertTrue(all(p["blue"][2] and not p["green"][2] for p in pools.values()))
        self.assertIn("server a1 10.0.0.4:8020 check inter 2s backup # 관리자", changed)
        self.assertIn("server a2 10.0.0.5:8020 check inter 2s\n", changed)
        self.assertEqual(
            changed.split("backend nginx-server")[1], CONFIG.split("backend nginx-server")[1]
        )
        self.assertEqual(changed.count("\n"), CONFIG.count("\n"))

    def test_switching_back_restores_the_same_state(self):
        back = switch.change(switch.change(CONFIG, IPS, "green"), IPS, "blue")
        self.assertEqual(switch.find(back, IPS), switch.find(CONFIG, IPS))

    def test_stops_when_a_service_is_missing(self):
        before_split = CONFIG.split("backend admin-api")[0]
        with self.assertRaisesRegex(RuntimeError, "8010.*8020"):
            switch.change(before_split, IPS, "green")

    def test_stops_when_target_is_already_active_or_state_is_mixed(self):
        with self.assertRaisesRegex(RuntimeError, "대기 서버가 아닙니다"):
            switch.change(CONFIG, IPS, "blue")
        mixed = CONFIG.replace(
            "server d2 10.0.0.5:8010 check backup", "server d2 10.0.0.5:8010 check"
        )
        with self.assertRaisesRegex(RuntimeError, "advertiser-api"):
            switch.change(mixed, IPS, "green")

    def test_stops_when_one_color_is_missing(self):
        single = CONFIG.replace("    server a2 10.0.0.5:8020 backup check inter 2s\n", "")
        with self.assertRaisesRegex(RuntimeError, "admin-api"):
            switch.change(single, IPS, "green")


class SwitchWebTest(unittest.TestCase):
    """화면 전환. 서버와 HAProxy 대신 설정 파일만 바꿔 본다."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.config = Path(folder.name) / "haproxy.cfg"
        self.config.write_text(CONFIG)
        self.new = b"new"  # 서비스 주소에서 보이는 화면
        for name, value in (
            ("CONFIG", self.config),
            ("open", mock.mock_open()),
            ("install", self.config.write_text),
            ("up", lambda pools, target, active: True),
            ("page", lambda site, server="": b"new" if server else self.new),
        ):
            changed = mock.patch.object(switch, name, value, create=name == "open")
            changed.start()
            self.addCleanup(changed.stop)

    def run_main(self, mode):
        args = ["switch", mode, "green", "10.0.0.2", "10.0.0.3", *SITES]
        with mock.patch.object(sys, "argv", args), redirect_stdout(io.StringIO()):
            switch.main()
        return self.config.read_text()

    def test_moves_only_web_ports(self):
        self.assertEqual(self.run_main("check"), CONFIG)
        changed = self.run_main("switch")
        self.assertEqual(changed.split("backend sns-web")[0], CONFIG.split("backend sns-web")[0])
        self.assertEqual(changed.count("10.0.0.2:808"), 3)
        for port in switch.WEB_PORTS:
            self.assertRegex(changed, f"10.0.0.2:{port} check backup\n")
            self.assertRegex(changed, f"10.0.0.3:{port} check\n")

    def test_old_frontend_job_can_still_cut_and_extend_this_file(self):
        """Jenkins의 frontend 작업을 Jenkinsfile.web으로 바꾼 뒤 지운다."""
        source = PATH.read_text(encoding="utf-8").split("\nif __name__ ==")[0]
        source += "\nSERVICES = {'8080': 'www', '8081': 'admin', '8082': 'ads'}\n"
        old = {"__name__": "old"}
        with mock.patch.dict(sys.modules, {"fcntl": mock.Mock()}):
            exec(compile(source, "old", "exec"), old)
        ips = {"blue": "10.0.0.2", "green": "10.0.0.3"}
        self.assertEqual(len(old["find"](CONFIG, ips)), 3)
        self.assertEqual(old["change"](CONFIG, ips, "green"), self.run_main("switch"))

    def test_restores_when_the_site_shows_the_old_page(self):
        self.new = b"old"
        with self.assertRaisesRegex(RuntimeError, SITES[0]):
            self.run_main("switch")
        self.assertEqual(self.config.read_text(), CONFIG)


if __name__ == "__main__":
    unittest.main()
