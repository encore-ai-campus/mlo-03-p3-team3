# simulation

가상 사용자(페르소나)로 TMI 사용 패턴을 재현하고, 그 패턴으로 부하 테스트를 하는 도구 모음이다. 서비스 코드(`packages/`, `services/`)와 분리되어 있고 서버 배포 대상이 아니다.

```text
simulation/
├── personas/   # 페르소나 생성·하루 행동 계획 (표준 라이브러리만 사용)
├── events/     # 가상 행동 이벤트 만들기·보내기·대조
├── live/       # 운영 서비스에 가입해 하루를 보내는 가상 사용자
└── loadtest/   # 시나리오 데이터 적재 + locust 검색 부하 시나리오
```

## 원칙

- 페르소나는 **가상 인물**이다. 수집 데이터에서는 분포(집계값, `archetype_stats.json`)만 가져오고 실제 사용자의 이름·소개·글은 쓰지 않는다.
- 생성 결과물(CSV·md·계획 파일)은 커밋하지 않는다. 시드가 고정이라 아래 명령으로 같은 결과를 다시 만든다.
- 공유 DB·서버에 데이터를 넣거나 부하를 주는 작업은 팀과 시간을 맞춘 뒤 실행한다(AGENTS.md 6절).
- DB 계정·비밀번호는 환경변수로만 넘긴다.

## 페르소나 만들기

```bash
cd simulation/personas
python generate.py --n 1000 --out personas_data.csv          # 분포 기반 가상 프로필
python build.py personas_data.csv personas_v2.csv personas_v2  # 분류·행동 열 + 페르소나 md
python generate.py --n 10000 --out personas_data_10000.csv && \
  python build.py personas_data_10000.csv personas_v2_10000.csv --no-md   # 부하 테스트용 1만 명
python plan_day.py --csv personas_v2_10000.csv --users 5000 --date 2026-12-22   # 하루 계획 → plans/
python plan_day.py --simulate 7                                # 1주 분포 확인(파일 안 씀)
```

- `features.py`는 수집 서버에서 원본 데이터로 집계만 뽑을 때 쓴다(결과: `archetype_stats.json`). 원본 데이터는 저장소에 없다.
- 분류 축과 행동 규칙: [personas/PERSONA_TYPES.md](personas/PERSONA_TYPES.md), 데이터 기반 v2와 규모: [personas/PERSONAS_FROM_DATA.md](personas/PERSONAS_FROM_DATA.md)

## 행동 이벤트 만들기

[events/README.md](events/README.md): 체류 시간과 동영상 시청 이벤트를 만들어 시험용 Kafka나 수집 API로 보내고, 유실과 중복을 확인한다. 채팅 메시지 이벤트도 만든다.

## 가상 사용자

[live/README.md](live/README.md): 페르소나가 정해진 시각에 로그인해 피드, 검색, 글, 톡방, 광고를 쓴다. 배포된 기능만 골라 켜고, 시뮬레이션 PC에서 cron으로 돈다.

## 데이터 요구가 늘었을 때

| 더할 것 | 고칠 곳 | 설치하는 것 |
| --- | --- | --- |
| 가상 사용자의 행동 | `simulation/live` | `infra/jenkins/install_simulator.py` |
| 집계 | `data-pipelines/transforms`, 목록은 `infra/jenkins/install_spark.sh`의 `batches`·`streams` | `infra/jenkins/install_spark.sh` |
| 이상 탐지 | `data-pipelines/transforms/abuse_watch.py`, 규칙은 관리자 화면의 정책 | `infra/jenkins/install_spark.sh` |
| 새 이벤트 | `contracts/events`, 보내는 서비스의 코드 | 서비스 배포 |

순서는 이벤트, 집계·탐지, 가상 사용자다. 받을 곳이 먼저 있어야 가상 사용자로 끝까지 확인할 수 있다.

## 부하 테스트

[loadtest/README.md](loadtest/README.md): 전체 단계 실행(`run_stages.py`)과 측정 비교(`compare.py`), 비로그인 동시성 계단, 성장 시나리오 용량 추정.

2026-12-23 v0.11.0에서 MariaDB 검색은 초당 12.6건이 상한이었고, Elasticsearch 검색(임시 구성)은 초당 25건까지 처리했다. 자세한 내용은 [검색 엔진 비교](../docs/design/search-es-mariadb-comparison.md)와 [loadtest/README.md](loadtest/README.md)에 있다.
