# simulation

가상 사용자(페르소나)로 TMI의 사용 패턴을 재현하고 검색 부하를 측정합니다. [앱 코드](../services/)와 분리되어 있으며 앱 서버 배포 대상에 포함되지 않습니다. [가상 사용자 실행기](live/README.md)는 시뮬레이션 PC에서 별도로 실행합니다.

| 목적 | 시작 문서 | 실행 영향 |
| --- | --- | --- |
| 사용자 분포와 하루 활동 계획 만들기 | [페르소나 생성](#페르소나-만들기) | 로컬 파일을 생성합니다. `--simulate`는 분포를 출력합니다. |
| 이벤트 유실·중복 검사 | [가상 행동 이벤트](events/README.md) | 파일 생성과 Kafka·API 전송은 별도 단계입니다. |
| 가입부터 방문·검색·반응까지 재현 | [가상 사용자 실행기](live/README.md) | `dry-run`으로 시작하세요. 실제 전송은 계정·콘텐츠·알림과 광고 예산에 영향을 줍니다. |
| 검색 처리량과 지연 비교 | [부하 시험](loadtest/README.md) | 기존 결과는 전송 없이 비교할 수 있습니다. 새 측정에는 별도 시험 대상이 필요합니다. |

공유 자원에 쓰거나 부하를 주기 전에 대상, 허용 시간, 중지 기준과 정리 범위를 팀과 확인하세요. [가상 회원 명단](../data-pipelines/transforms/VIRTUAL_MEMBERS.md)과 이벤트의 합성 표시는 서로 다른 기준입니다.

```text
simulation/
├── personas/   # 페르소나 생성·하루 행동 계획 (표준 라이브러리만 사용)
├── events/     # 가상 행동 이벤트 만들기·보내기·대조
├── live/       # 운영 서비스에 가입해 하루를 보내는 가상 사용자
└── loadtest/   # 시나리오 데이터 적재 + locust 검색 부하 시나리오
```

## 원칙

- 페르소나는 **가상 인물**입니다. 수집 데이터에서는 분포(집계값, `archetype_stats.json`)만 가져오고 실제 사용자의 이름·소개·글은 쓰지 않습니다.
- 생성 결과물(CSV·md·계획 파일)은 커밋하지 마세요. 같은 결과를 비교하려면 입력 파일, 기준 날짜와 시드를 기록하세요.
- 공유 DB·서버에 데이터를 넣거나 부하를 주는 작업은 팀과 시간을 맞춘 뒤 실행하세요. [저장소 지침](../AGENTS.md)을 참고하세요.
- DB 계정·비밀번호는 환경 변수로만 전달하세요.

## 페르소나 만들기

저장소 루트에서 실행하세요. 이미 같은 이름의 생성 파일을 사용 중이면 먼저 별도 폴더에 보관하세요. [실시간 실행기](live/prepare.py)도 `personas_v2.csv`를 사용합니다.

```bash
cd simulation/personas
python generate.py --n 1000 --out personas_data.csv          # 분포 기반 가상 프로필
python build.py personas_data.csv personas_v2.csv personas_v2  # 분류·행동 열 + 페르소나 md
python generate.py --n 10000 --out personas_data_10000.csv && \
  python build.py personas_data_10000.csv personas_v2_10000.csv --no-md   # 부하 테스트용 1만 명
python plan_day.py --csv personas_v2_10000.csv --users 5000 --date 2026-12-22   # 하루 계획 → plans/
python plan_day.py --simulate 7                                # 1주 분포 확인(파일 안 씀)
```

- `features.py`는 수집 서버에서 원본 데이터로 집계만 뽑을 때 씁니다(결과: `archetype_stats.json`). 원본 데이터는 저장소에 없습니다.
- 분류 축과 행동 규칙: [personas/PERSONA_TYPES.md](personas/PERSONA_TYPES.md), 데이터 기반 v2와 규모: [personas/PERSONAS_FROM_DATA.md](personas/PERSONAS_FROM_DATA.md)

## 행동 이벤트 만들기

[이벤트 생성기](events/README.md)는 체류 시간과 동영상 시청 이벤트를 만들어 시험용 Kafka나 수집 API로 보내고, 유실과 중복을 확인합니다. 채팅 메시지 이벤트도 만듭니다.

## 가상 사용자

[가상 사용자 실행기](live/README.md)를 사용하면 페르소나가 정해진 시각에 로그인해 피드, 검색, 글, 톡방, 광고를 씁니다. 배포된 기능만 골라 켜고, 시뮬레이션 PC에서 cron으로 실행됩니다.

## 데이터 요구가 늘었을 때

| 더할 것 | 고칠 곳 | 설치하는 것 |
| --- | --- | --- |
| 가상 사용자의 행동 | `simulation/live` | 시뮬레이션 PC가 매일 `main`에서 받아 감 |
| 집계 | `data-pipelines/transforms`, 목록은 `infra/jenkins/install_spark.sh`의 `batches`·`streams` | `infra/jenkins/install_spark.sh` |
| 이상 탐지 | `data-pipelines/transforms/abuse_watch.py`, 규칙은 관리자 화면의 정책 | `infra/jenkins/install_spark.sh` |
| 새 이벤트 | `contracts/events`, 보내는 서비스의 코드 | 서비스 배포 |

이벤트 수집과 집계·탐지를 먼저 준비하세요. 이후 가상 사용자를 실행하면 활동 기록이 집계까지 전달되는지 확인할 수 있습니다.

## 부하 테스트

[검색 부하 테스트](loadtest/README.md)에서 전체 단계 실행(`run_stages.py`)과 측정 비교(`compare.py`), 비로그인 동시성 계단 시험, 성장 시나리오별 용량 추정 방법을 확인하세요.

2026-12-23 v0.11.0에서 MariaDB 검색은 초당 12.6건이 상한이었고, Elasticsearch 검색(임시 구성)은 초당 25건까지 처리했습니다. 자세한 내용은 [검색 엔진 비교](../docs/design/search-es-mariadb-comparison.md)와 [loadtest/README.md](loadtest/README.md)에 있습니다.
