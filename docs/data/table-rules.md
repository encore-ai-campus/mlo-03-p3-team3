# 표와 기능이 겹치지 않게 하는 규칙 (초안)

데이터 요청서 6개를 여러 사람이 나눠 개발합니다. **같은 데이터를 두 번 복사하거나 같은 숫자를 두 곳에서 계산하지 않기 위한 규칙입니다.** 이름과 폴더 규칙은 [메타데이터 관리 규칙](metadata.md)에 있습니다.

| 찾는 것 | 곳 |
| --- | --- |
| 이미 있거나 만들기로 한 표 | [표 목록](../../contracts/lake/tables.json) |
| 명세서 양식 | [요청서 양식](../planning/data-requests/TEMPLATE.md) |
| 데이터 PR 양식 | [PR 양식](../../.github/PULL_REQUEST_TEMPLATE/data.md) |

## 1. 표가 필요할 때

**데이터 사전과 표 목록을 기준으로 찾습니다. 중복이 없으면 추가하고, 중복이면 기존 것을 수정해 씁니다.**

```powershell
python scripts/verify_lake_tables.py --find posts
```

HDFS와 MariaDB의 표, [데이터 사전](gold-dictionary.md)의 열이 함께 나옵니다. "좋아요"처럼 뜻으로도 찾습니다. 실버의 열은 사전이 아직 초안 브랜치에 있어 나오지 않으므로 [`lake.py`](../../data-pipelines/transforms/lake.py)의 `TABLES`에서 확인합니다.

```mermaid
flowchart TD
    A["표가 필요함"] --> B{"한 행의 뜻이<br/>같은 표가 있나"}
    B -->|"있고 열도 충분함"| C["활용<br/>읽기만 함"]
    B -->|"있지만 열이 모자람"| D["열 추가<br/>기존 표와 사전을 수정"]
    B -->|"없음"| E["신규<br/>표 목록과 사전에 추가"]
    C --> F["명세서에 결정을 적음"]
    D --> F
    E --> F
    F --> G{"검사"}
    G -->|"중복이나 불일치"| B
    G -->|"통과"| H["개발하고 PR"]
```

| 결정 | 할 일 |
| --- | --- |
| **활용** | 읽기만 합니다. 표 목록은 고치지 않습니다 |
| **열 추가** | 그 표를 만드는 작업(`job`)의 담당과 정한 뒤, 맨 뒤에 NULL을 허용하는 열로 더하고 사전에 뜻을 적습니다 |
| **신규** | 표 목록에 `planned`로 한 줄, 골드와 AI-ready는 사전에 열과 뜻을 적은 뒤 개발합니다. 코드를 올릴 때 `built`로 바꿉니다 |

변경 후에는 저장소 루트에서 Python 3.12 이상으로 [계약 검사](../../scripts/verify_lake_tables.py)를 실행하세요. CI에서도 같은 검사를 실행합니다.

```bash
python scripts/verify_lake_tables.py
```

`--find`는 검색만 합니다. 인수 없이 실행하면 표 목록, 설치 SQL, 변환 코드, 골드·AI 데이터 사전을 대조합니다. `PASS`가 나오면 검사를 통과한 것입니다. `FAIL`이면 누락된 표, 생성 작업 불일치, 구현한 표의 `planned` 상태 등 출력된 항목을 수정하고 다시 실행하세요. 행의 의미가 같은지는 위의 기준으로 직접 확인하세요.

목록에 `planned`로 있는 표가 먼저 필요해졌다면 새 이름을 짓지 않습니다. **담당과 정하고 목록에 적힌 이름과 작업 파일로 만듭니다.**

## 2. 지킬 것

| 번호 | 규칙 | CI가 막는지 |
| --- | --- | --- |
| T1 | DB 표 하나의 브론즈 사본은 하나. 필요한 열이 다르면 그 사본에 열을 더함 | 막음 |
| T2 | 표 하나는 작업 하나만 씀. 다른 작업은 읽기만 함 | 막음 |
| T3 | 골드에서 기간과 기준이 같으면 한 표. 예: 회원의 하루는 `dt`, `user_id` 표 하나 | 막음 |
| T4 | 코드가 쓰는 표는 표 목록에, 골드와 AI-ready는 [데이터 사전](gold-dictionary.md)에도 있음 | 막음 |
| T5 | 이름이 같은 열은 어느 골드 표에서나 타입과 뜻이 같음. 뜻이 다르면 이름을 바꿈 | 타입만 막음 |
| T6 | 대신할 표가 생기면 옛 표는 `retiring`으로 두고 `use`에 새 표를 적음. 읽는 곳을 모두 옮긴 뒤 지움 | 형식만 확인 |
| T7 | 같은 계산은 함수 하나로 두고 불러 씀. 예: 활동 모으기는 `mart.py`의 `acts()` | 리뷰에서 확인 |
| T8 | 새 이벤트를 만들기 전에 `contracts/events/`에서 찾음. 있으면 값을 더함 | 리뷰에서 확인 |
| T9 | MariaDB에는 화면이 읽을 결과만 둠. 새 표는 [ERD](../design/erd.md)를 먼저 고치고 승인받음 | 리뷰에서 확인 |

검사는 코드에 적힌 표 이름을 읽습니다. **반복문 안에서 이름을 조합하는 표는 찾지 못하므로** 직접 등록해야 합니다.

## 3. 지금 겹치는 것

요청서와 이슈, 코드를 2026-12-29에 대조했습니다. **"합칠 방법"은 제안이며 각 담당이 확인해야 확정됩니다.**

| 겹치는 것 | 지금 | 합칠 방법 |
| --- | --- | --- |
| 글의 하루 사본 | 요청서 1은 `clean.posts`, 6은 `clean.post_authors`를 만들 계획. 5는 DB에서 바로 읽음 | `raw.db_posts` → `clean.posts` 하나. 6과 5는 여기의 `author_id`를 씀 |
| 회원의 하루 사본 | 옛 경로는 `raw.members_db`, `clean.members_db` | 요청서 5가 `raw.db_users`, `clean.users`를 씀. 기존 경로에서 사본이 발견되면 [전환 절차](../../data-pipelines/transforms/MEMBER_RETENTION.md#배포-단계)에 따라 이력을 복사하고, 전환 확인 후 옛 등록을 별도 PR에서 지움 |
| 첨부 파일의 사본 | 요청서 4가 `raw.db_ad_media`로 광고 것만 복사. 1은 전체를 복사할 계획 | `raw.db_media_assets`가 매일 쌓이면 4가 그것을 읽음 |
| 가상 회원 구분 | 요청서 4는 `session_id`로 짐작하고, 5는 회원 명단을 받음 | `clean.users`의 `is_virtual` 하나. 명단은 [`clean.virtual_members`](../../data-pipelines/transforms/VIRTUAL_MEMBERS.md) |
| 받은 좋아요, 댓글, 팔로워 | 요청서 5의 `fact_member_day`와 6의 `fact_creator_week`가 따로 계산 | `mart.py`의 `received()` 하나를 함께 씀(요청서 6이 만듦, 5는 옮길 예정). 자기 글에 한 반응은 둘 다 뺌. [옮기는 방법](../../data-pipelines/transforms/CREATOR_WEEKLY.md#받은-반응-공용-함수-martreceived) |
| 회원의 하루 활동 | `user_daily`와 `fact_member_day` | `fact_member_day`를 검증한 뒤 `user_daily`를 없앰 |
| 좋아요, 북마크, 팔로우 | 이벤트로 만든 `reactions`, `relations`와 요청서 1의 DB 사본 | **둘 다 둠.** 앞은 언제 눌렀는지, 뒤는 지금 켜져 있는지 |
| 글 노출과 광고 노출 | `fact_feed_impression`과 `fact_ad_impression` | **둘 다 둠.** 광고는 금액과 묶여 있음. 같은 뜻의 열은 이름을 맞춤 |
| 관심사 목록 | 요청서 1이 가입할 때 고를 목록이 필요함 | 새로 만들지 않고 `tmi_ads.ad_interests`를 활용 |
| 실험 | 요청서 1, 4, 5가 모두 씀 | 요청서 5에서 한 번만 만듦. `tmi_admin`의 실험 표 4개를 활용 |

## 4. 명세서부터 병합까지

| 순서 | 할 일 | 끝난 기준 |
| ---: | --- | --- |
| 1 | 열린 이슈와 PR에서 같은 작업을 찾음 | 있으면 그 이슈에 댓글로 나눌 범위를 정함 |
| 2 | 명세서의 "표 결정"을 채움 | 모든 표에 활용, 열 추가, 신규 가운데 하나가 적힘 |
| 3 | 신규 표를 목록에 `planned`로 등록하는 작은 PR을 먼저 병합 | 다른 사람이 `--find`로 찾을 수 있음 |
| 4 | 개발. PR은 사본, 분석 표, 화면, 학습 자료로 나눔 | PR 하나에 목적 하나 |
| 5 | [데이터 PR 양식](../../.github/PULL_REQUEST_TEMPLATE/data.md)으로 올림 | CI 통과. 남의 표를 바꿨으면 그 담당이 확인 |

두 PR이 같은 표를 등록하면 **먼저 병합된 쪽이 기준**입니다. 나중 PR은 최신 `develop`을 받아 그 표를 쓰게 고칩니다.

## 5. 정할 것

- [ ] [3장](#3-지금-겹치는-것)의 합칠 방법을 요청서 1, 5, 6의 담당이 확인
- [x] 두 팩트 모두 자기 반응을 먼저 빼고 셈(#430 합의). 요청서 5의 [GRW-D2](../planning/data-requests/05-member-retention.md#4-데이터-요구사항)에 반영
- [ ] 가상 회원 명단(`clean.virtual_members`)을 매일 몇 시에 만들지. 회원 일별 배치보다 먼저여야 함
- [ ] `ai.churn_training`의 열을 [공통 열](gold-dictionary.md#4-ai-ready-표)에 맞추기. 지금 코드에는 `sample_id`, `as_of_at`, `split`이 없고 특징 이름이 `f_`로 시작하지 않음
