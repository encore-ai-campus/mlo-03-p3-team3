import importlib.util
import sys
import unittest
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
"""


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


if __name__ == "__main__":
    unittest.main()
