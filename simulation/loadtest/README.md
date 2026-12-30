# 검색 부하 테스트

팀 통합 검색 `/api/search`의 성능을 재고, 검색 엔진(MariaDB·Elasticsearch)이나 버전을 바꾼 결과를 같은 조건으로 비교합니다. 페르소나 성장 시나리오로 용량도 추정합니다.
기준은 [검색 성능 요구사항과 측정 기록](../../docs/design/search-performance-requirements.md)에 있습니다. 2026년 12월 22~23일의 [측정 기록](#측정-기록)은 아래에 따로 정리했습니다.

## 실행 전 확인

1. 기존 결과만 비교한다면 [비교 도구](compare.py)에 결과 폴더를 지정하세요. 새 부하는 필요하지 않습니다.
2. 새 측정에서는 시험 대상, 허용 시간과 부하, 중지 기준을 팀과 합의하세요. [전체 단계](run_stages.py)는 `--smoke`도 실제 로그인과 요청을 수행합니다. `--monitor`는 지정한 호스트에 SSH로 접속합니다.
3. 버전과 검색어 파일, 게시물 수, 백엔드와 색인 상태를 기록하세요. [주의 사항](#주의)에서 DB 쓰기와 정리 범위를 확인하세요. `--cleanup` 후에도 검색 이벤트와 색인 문서가 남을 수 있습니다.
4. 실행 중에는 실패율과 응답 시간을 확인하세요. 전체 단계 실행기는 단계 종료 시 실패율이 5%를 넘거나 응답 서버가 바뀌면 중단합니다. [계단 시나리오](locustfile.py)는 별도로 최근 30초의 지연과 실패율을 확인합니다.
5. 기본 `runs/` 아래의 실행별 `meta.json`에서 완료 단계와 중지 사유를 확인하세요. 중간에 멈춘 단계는 이후 측정의 성공 범위에서 제외하세요.

## 도구 선택

| 파일 | 하는 일 |
|---|---|
| `run_stages.py` | 비교용 전체 단계(약 1시간 40분)를 한 번에 실행하고 서버 CPU와 조건을 함께 남깁니다 |
| `compare.py` | 측정 결과 여러 개를 단계별로 나란히 비교합니다 |
| `locustfile.py` | 로그인 사용자 검색·추천 피드 부하. 지속(`steady`) 또는 계단(`ladder`, 중단 기준 포함) |
| `burst.py` | 비로그인 동시성 계단. 동시 요청 c건을 한꺼번에 보내 처리량 상한을 찾습니다 |
| `analyze.py` | 단계별 p50/p95/p99, 부트스트랩 95% 신뢰구간, 처리량, 서버 CPU 집계 |
| `capacity.py` | 실측값 + 성장 시나리오로 시점별 처리량 상한·예상 지연 추정(MariaDB, v0.7.0 기준) |
| `growth.py` | 같은 시나리오로 MariaDB와 Elasticsearch의 추정치를 나란히 계산(v0.10.0 기준) |
| `seed_tmi.py` | 가상 사용자·게시물을 `tmi` DB에 넣어 규모를 키웁니다(1년·2년 후 재현) |
| `queries.py` | 검색어 6종(흔함·중간·드묾·태그·사용자·없음). 운영 DB에서 뽑은 `queries_import.json`이 있으면 그것을, 없으면 페르소나 검색어로 흉내 냅니다. 이 파일은 수집 데이터에서 나온 단어라 커밋하지 마세요 |

## 준비

저장소 루트에서 의존성을 설치하세요.

```bash
pip install -r simulation/loadtest/requirements.txt
export LOAD_PASSWORD=...     # 부하용 계정 공통 비밀번호. 터미널에서만 입력하고 파일·저장소에 남기지 않는다
```

시험 조건에 맞는 계정을 선택하세요.

- 이관 계정: `LT_ACCOUNTS=accounts.txt` (한 줄에 이메일 하나). 운영 DB에 이미 있는 데이터로 잽니다
- 부하용 계정: `seed_tmi.py`가 만든 `load{n}@example.test`. 규모를 키워 1년·2년 후를 잴 때

## 실행

> **아래 명령 블록은 당시 측정 예시입니다.** 고정 주소와 모니터링 계정을 그대로 사용하지 마세요. `run_stages.py`와 `burst.py`는 `--host`를 생략하면 기존 서버 주소를 사용합니다. 허용된 시험 주소를 명시하고 필요한 단계만 선택하세요.

```bash
cd simulation/loadtest

# 0) 비교용 전체 단계 (약 1시간 40분). 비밀번호는 실행하면 차례로 물어본다
python run_stages.py --label es --note "v0.11.0, 게시물 35,770건" \
  --accounts accounts.txt --queries queries_import.json \
  --monitor app=계정@192.168.0.204 --monitor db=계정@192.168.0.206 --monitor es=계정@192.168.0.231
python compare.py 기준결과폴더 runs/mariadb-1223-1000 runs/es-1223-1400
# 도구만 점검할 때: --smoke, 50명까지 멈추지 않아 상한을 더 찾을 때: --stages 7

# 1) 비로그인 처리량 상한 (약 2.5시간)
python burst.py --out burst-out
python analyze.py burst-out

# 2) 로그인 계단 (최대 약 45분). 서버마다 CPU 기록을 같이 남기면 병목을 가릴 수 있다
LT_MODE=ladder LT_OUT=out locust -f locustfile.py --host https://192.168.0.201 --headless \
  --csv out/locust --html out/report.html
python analyze.py out --cpu-app mon-204.txt --cpu-db mon-206.txt

# 3) 지속 부하 (현재 피크 수준)
PER_USER_RPS=0.17 locust -f locustfile.py --host https://192.168.0.201 --headless -u 5 -r 1 -t 20m

# 4) 용량 추정
python capacity.py
python capacity.py --db-cores 4
python capacity.py --check    # 모델과 실측 비교
```

| 환경변수 | 기본값 | 뜻 |
|---|---|---|
| `LT_MODE` | `steady` | `ladder`면 계단 모양, `-u`·`-t` 무시 |
| `LT_TARGET` | `search` | `feed`는 추천 피드, `mix`는 검색 8 : 피드 2 |
| `LT_STEPS` | `2,4,6,8,12,16,24` | 계단 사용자 수. 측정상 상한이 약 3건/초라 0.5건/초 × 6–8명에서 꺾입니다 |
| `LT_STEP_SEC` / `LT_ROUNDS` / `LT_COOLDOWN` | 180 / 2 / 60 | 단계 길이, 회차, 회차 사이 휴식(초) |
| `PER_USER_RPS` | ladder 0.5, steady 1/30 | 사용자 1명의 초당 검색 수. 회원별 한도(1분 60회)보다 낮게 |
| `QUERY_SOURCE` | `import` | `persona`면 페르소나 관심사 검색어(`seed_tmi.py` 데이터용) |
| `LT_ACCOUNTS` | 없음 | 로그인 계정 목록 파일 |
| `LT_OUT` | `out` | `requests.csv` 저장 폴더 |

- 계단은 최근 30초 p95가 5초를 넘거나 실패가 5%를 넘으면 그 회차 남은 단계를 건너뜁니다(운영 대상 보호).
- 로그인(scrypt) 시 CPU 사용량이 높으므로 사용자 증가 속도(`-r`)는 2 안팎으로 설정하세요.
- 서버 CPU 기록: 각 서버에서 `top -b -d 5 -n 700 -w 200 | grep --line-buffered -E '^top -|^%Cpu|uvicorn|mariadbd' > mon.txt`

## 규모 키우기 (`seed_tmi.py`)

```bash
export DB_USER=... DB_PASSWORD=...    # 팀 DB 계정(공유 DB 쓰기는 팀 합의 후)
python seed_tmi.py --users 5000 --posts 820000 --months 6    # 현재 규모(오픈 6개월)
python seed_tmi.py --grow-to 3600000                           # 1년 후 규모
python seed_tmi.py --cleanup                                   # 부하 데이터 삭제
```

## 시나리오 수치 (페르소나 하루 계획 시뮬레이션 기준)

| 시점 | 사용자 | 하루 게시물 | 하루 검색 | 피크 검색 | 누적 게시물 |
|---|---|---|---|---|---|
| 현재(오픈 6개월) | 5,000 | 약 5,300 | 약 1만 | 초당 0.5~0.7 | 약 82만 |
| 1년 후 | 1만 | 약 1.06만 | 약 2만 | 초당 1~1.4 | 약 360만 |
| 2년 후 | 2만 | 약 2.1만 | 약 4만 | 초당 2~2.8 | 약 920만(추정) |

## 주의

- 운영 대상에 부하를 줄 때는 팀과 시간을 조율하세요(AGENTS.md). 측정 중 실제 사용자 검색도 느려집니다.
- 비로그인 검색은 접속 IP마다 1분 60건까지입니다(#143에서 HAProxy IP로 묶이던 문제를 고침). `burst.py`는 한 PC에서 보내므로 61초당 54건으로 묶어 두었습니다.
- 검색할 때마다 `event_outbox`에 `search.completed`가, 처음 보는 검색어는 `search_keywords`에 행이 생깁니다. `--cleanup`은 지우지 않으므로 테스트 시각을 기록해 두고 정리 방법을 팀과 합의하세요.
- Elasticsearch 검색을 켠 서버에서 `seed_tmi.py`로 넣은 글은 일괄 색인을 다시 해야 검색됩니다. `--cleanup`은 색인에 들어간 문서를 지우지 않습니다.
- 부하 데이터는 ID 1,000,000부터, 이메일 `load*@example.test`로 넣습니다. `--grow-to`로 복제한 게시물에는 해시태그 연결이 없습니다.
- 360만 건 단계 전에 DB 디스크 여유(게시물 테이블만 약 1.5~2GB)를 확인하세요. 206의 버퍼 풀은 2GB라 표와 인덱스가 이를 넘으면 측정값이 크게 나빠질 수 있습니다.

## 측정 기록

아래는 2026년 12월 22~23일 당시의 서버 구성과 시험 절차입니다. 이후의 [검색 색인 구성](../../infra/elasticsearch/README.md)과 [변경분 동기화](../../infra/logstash/README.md)를 먼저 확인하세요. 당시 수치와 추정값의 적용 범위는 해당 버전과 표본으로 한정합니다.

| 측정 | 검색 엔진 | 버전 | MariaDB 서버 | 처리량 상한 | 초당 3건에서 p95 |
|---|---|---|---|---:|---:|
| 2026-12-22 오전 | MariaDB | v0.6.0 | 1 vCPU, 2GB | 3.2건/초 | 1,748ms |
| 2026-12-22 오후 | MariaDB | v0.7.0 | 2 vCPU, 4GB | **9.7건/초** | 427ms |
| 2026-12-22 밤 | MariaDB | v0.10.0 | 2 vCPU, 4GB, 버퍼 풀 2GB | 재지 못함(#209) | 393ms |
| 2026-12-22 밤 | Elasticsearch(임시 구성) | v0.10.0 | 위와 같음 | 재지 못함(#209) | **118ms** |
| 2026-12-23 | MariaDB | v0.11.0 | 위와 같음 | 12.6건/초 | - |
| 2026-12-23 | Elasticsearch(임시 구성) | v0.11.0 | 위와 같음 | **25건/초까지 확인** | - |

두 엔진의 비교 결과는 [검색 엔진 비교](../../docs/design/search-es-mariadb-comparison.md)에 있다. v0.7.0 측정은 29,003건에 실패가 없었다. 상한에서 MariaDB CPU는 100%, FastAPI는 37~47%였다. v0.7.0의 단계별 값은 [검색 성능 계획](../../docs/design/search-performance-plan.md)에 있다.

## Elasticsearch와 비교하기 ([#144](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/144))

v0.7.0 결과와 바로 비교하면 **Elasticsearch만의 효과를 알 수 없다.** 그 뒤에 사용자 검색 개선(#179), 검색 기록 분리(#147), 버퍼 풀 확대(#145)도 들어갔기 때문이다. 같은 버전에서 엔진만 바꿔 두 번 잰다.

| 순서 | `--label` | 서버 설정 | 알 수 있는 것 |
|---|---|---|---|
| A | `mariadb` | `SEARCH_BACKEND=mariadb` | v0.7.0 이후 코드·설정 개선 효과 |
| B | `es` | `SEARCH_BACKEND=elasticsearch` | A와 비교해 **Elasticsearch의 효과** |

시작 전에 확인한다.
- 두 측정의 버전, 게시물 수, 받는 백엔드(fastapi-01 또는 02), 검색어 파일이 같은지. `compare.py`는 검색어 파일의 해시를 대조한다.
- 색인 건수가 공개 게시물 수와 맞는지. 새 글은 색인에 자동으로 들어가지 않으므로, 어긋났으면 [일괄 색인](../../infra/elasticsearch/README.md)을 다시 실행한다. 빠진 글이 있으면 결과가 적어져 실제보다 빠르게 나온다.
- 측정 중 배포, 색인, 백업이 없는지.
- 요청이 몰리면 멈추는 문제([#216](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/216))의 수정이 배포됐는지. 배포 전에는 64명 이상을 재지 않는다. 서버 CPU가 낮은데 응답이 30초로 늘면 엔진의 한계가 아니라 앱이 멈춘 것이다.

결과를 읽을 때 주의한다.
- 엔진이 바뀌는 것은 두 글자 이상 검색어의 `all`·`posts` 범위뿐이다(전체 요청의 약 85%). `users`·`tags`와 한 글자 검색은 계속 MariaDB를 쓰고, `all`도 회원·태그는 MariaDB에서 찾는다. `compare.py`의 "글 검색 전체"가 해당 요청만 모은 값이다.
- Elasticsearch가 응답하지 못하면 MariaDB로 대신하지 않고 503을 준다. 실패로 집계되며, 5%를 넘으면 그 단계에서 멈춘다.
- 병목이 DB에서 FastAPI나 Elasticsearch로 옮겨 갈 수 있으므로 서버 세 대의 CPU를 모두 기록한다. ES(192.168.0.231)는 MariaDB·FastAPI와 다른 PC에서 돌기 때문에, 엔진을 바꾸면 DB의 일이 다른 PC로 옮겨 간다.

## 2026-12-22 오전 측정 상세 (개선 전)

운영 경로 HAProxy → fastapi-01(1 vCPU, uvicorn 1프로세스) → MariaDB(1 vCPU, 2GB). 게시물은 당시 약 2.1만 건으로 계산했으나, 같은 날 확인한 실제 수는 35,768건이다.

| 측정 | 결과 |
|---|---|
| `burst.py` 비로그인 계단 (동시 1–48, 3회, 7,095건) | 동시 1: p50 374ms·p95 556ms. **처리량 상한 3.1건/초**, 동시 48에서 p95 15.2s |
| `locustfile.py` steady 비로그인 0.85건/초 × 20분 | p50 350ms·p95 530ms, 오류 0. 현재 피크 수요에서는 안정 |
| `locustfile.py` ladder 로그인 (2–24명 × 0.5건/초, 2회) | 3건/초까지 처리, **상한 3.23건/초**. 12명(6건/초)에서 p95 5.8s로 중단 |
| 서버 CPU (ladder 중 `top`) | 상한에서 **MariaDB CPU 100%**, FastAPI 13%. 디스크 대기 0% → **병목은 DB CPU** |

로그인 p50은 617ms로 비로그인 374ms보다 길었지만 원인은 확정하지 못했다. 로그인 2명 단계는 요청이 거의 모두 겹쳐 실행됐다. 개선 뒤 로그인 1명으로 잰 p50은 192ms였다.

### 용량 추정 (`capacity.py`)

2026-12-22 개선 후 측정값(v0.7.0, MariaDB 2 vCPU, 게시물 35,768건, 상한 9.7건/초)을 기준으로 한다. 임시 MariaDB에서 게시물을 3.6만 → 28.8만 건으로 늘리니 검색 1건의 DB CPU가 59ms → 355ms로 거의 직선으로 늘었다. 모델은 실측 1~8건/초의 p95와 11% 안에서 맞는다(`--check`).

| 지키려는 목표 (지금 구조, DB 2코어) | 최대 게시물 수(추정) |
|---|---:|
| 처리량 9건/초 이상 (SR-P3) | **약 3.9만 건** |
| 피크 3건/초에서 p95 1초 이하 (SR-P2) | 약 7.5만 건 |
| 피크 0.7건/초에서 p95 1초 이하 | 약 12.5만 건 |

- 게시물이 두 배(약 7.2만 건)가 되면 처리량 상한은 약 5.7건/초로 줄어든다.
- 흔한 단어는 게시물이 늘어도 거의 느려지지 않는다. 결과가 적거나 없는 단어가 글 전체를 훑어 느려진다.
- 코어를 늘려도 한 건의 속도는 그대로라, 게시물이 약 13만 건을 넘으면 코어 수와 관계없이 p95 1초를 지키기 어렵다.
- 추정치다. 표가 버퍼 풀(2GB)을 넘으면 실제가 더 나쁘다. 운영 PC의 물리 코어가 2개라 코어를 늘린 효과도 이보다 작을 수 있다.
- MariaDB 검색만 추정한다. Elasticsearch와 나란히 보려면 `growth.py`를 쓴다. v0.11.0의 실측 상한은 12.6건/초로, 이 모델의 기준(9.7건/초)보다 높다.
