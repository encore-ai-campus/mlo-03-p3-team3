"""실제 Logstash 프로세스의 결과를 계약 예제와 비교한다."""

import argparse
import os
import tempfile
from pathlib import Path

from runtime import logstash


def main():
    if not __debug__:
        raise RuntimeError("검증에는 Python 최적화 옵션을 사용할 수 없습니다")
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "mode", choices=["check", "filter", "integration", "failures", "isolated"]
    )
    args = parser.parse_args()
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="ls245-") as tmp:
        root = Path(tmp)
        if args.mode == "check":
            with logstash(root, check=True):
                pass
            assert "Configuration OK" in (root / "console").read_text()
        else:
            from importlib import import_module

            import_module(args.mode).verify(root)
    print(f"PASS {args.mode}")


if __name__ == "__main__":
    main()
