# 공통 개발 규칙

팀 합의용 초안입니다. 처음 기여한다면 [기여 가이드](../CONTRIBUTING.md)에서 이슈 작성부터 풀 리퀘스트(PR) 제출까지의 순서를 확인하세요.

[문서 홈](README.md) · [프로젝트 폴더 구조](project-structure.md) · [TMI 기획서](planning/tmi-service-spec.md) · [서비스 분담](team/service-roles.md) · [팀 추가 가이드라인](team/guideline.md) · [문서 작성 가이드](style-guide.md)

## 로컬 개발

세 앱을 함께 실행하려면 [Docker Compose 실행 안내](../infra/local/README.md)를 따르세요. 빈 DB 볼륨으로 처음 시작할 때 [확정 ERD 설치 SQL](../database/schema/README.md)이 자동으로 실행됩니다.

백엔드는 Python 3.12 이상, 프론트엔드는 Node.js 24를 사용합니다. 각 서비스 폴더의 README에 개별 실행 방법이 있습니다.

- [SNS](../services/sns/README.md)
- [관리자](../services/admin/README.md)
- [광고주](../services/advertiser/README.md)

전체 검사에 필요한 의존성을 설치하려면 Python 가상환경을 활성화하고 저장소 루트에서 다음 명령을 실행하세요.

```bash
python -m pip install -r tests/backend/requirements.txt
npm ci --prefix services/sns/frontend
npm ci --prefix services/admin/frontend
npm ci --prefix services/advertiser/frontend
```

환경 변수는 배포 환경이나 개인 셸에서 설정하세요. 실제 `.env` 파일과 인증 정보는 커밋하지 마세요.

## 검사와 CI

PR을 열기 전에 저장소 루트에서 전체 검사를 실행하세요. [검사 스크립트](../scripts/verify.py)는 첫 실패에서 멈춥니다. 이후 단계는 미실행(`NOT_RUN`)으로 기록하세요.

```bash
python scripts/verify.py
```

개발 중에는 `python scripts/verify.py backend`처럼 검사할 영역을 지정할 수 있습니다.

| 영역 | 검사 범위 |
| --- | --- |
| `backend` | 세 앱의 백엔드와 `tests/backend/`에서 `ruff check .`와 `ruff format --check .`를 실행하고, `tests/backend/`에서 pytest를 실행합니다. 수집한 테스트가 0건이면 실패합니다. |
| `frontend` | 세 앱의 프론트엔드에서 각각 `npm run lint`(ESLint), `npm run test`(Vitest), `npm run build`를 실행합니다. |
| `repo` | `python scripts/verify_team_skills.py`로 팀 공용 스킬을 확인하고 `python -m unittest discover -s scripts -p "test_*.py"`로 스크립트 테스트를 실행합니다. |
| `spark` | 배치 코드(`data-pipelines/transforms`), 그 시험, 레이크 표 목록(`contracts/lake`)이 바뀐 PR에서만 관련 Spark 시험을 나눠 실행합니다. 하나라도 건너뛰면 실패합니다. 로컬에서는 `tests/backend/requirements-spark.txt`를 설치하고 Java 17로 `python scripts/verify.py spark --since origin/develop`을 실행합니다. MariaDB 시험은 `CREATOR_TEST_ADMIN_URL`이 필요합니다. |

[GitHub Actions CI](../.github/workflows/ci.yml)는 `develop`·`main` 대상 PR, `develop` 푸시, 수동 실행에서 세 영역을 별도 작업으로 검사하고, 관련 PR에서는 `spark`도 검사합니다. `develop` 대상 PR은 [바뀐 파일과 관련된 검사](../scripts/affected.py)만 하고, 나머지는 전부 검사합니다. 로컬에서 같은 범위를 보려면 `python scripts/verify.py backend --since origin/develop`을 실행하세요. PR에서는 `repo` 작업이 대상 브랜치와의 차이에 `git diff --check`를 추가로 실행합니다. Markdown 링크와 이미지 경로는 별도로 확인하세요.

`main` 병합 후에는 Jenkins가 배포를 담당합니다. [배포와 버전 관리](#배포와-버전-관리)에서 실제 배포 여부와 활성 슬롯을 확인하는 방법을 참고하세요.

## Codex와 Git

[팀 공용 스킬 8종과 사용 예시](team-skills.md)를 참고합니다. 저장소 루트에서 `python scripts/verify_team_skills.py`로 구성을 확인합니다.

- 저장소 루트에서 Codex를 열고 [AGENTS.md](../AGENTS.md)의 공통 지침을 사용합니다. 공용 스킬, 플러그인, MCP를 도입하면 이 문서에 용도와 설정 방법을 기록합니다.
- 최신 `develop`에서 `feat/posts`처럼 기능별 브랜치를 만듭니다. 커밋 메시지는 `feat: 게시글 작성 API 추가`처럼 `유형: 변경 내용` 형식으로 씁니다.
- 기능 PR은 `develop`을 대상으로 엽니다. Codex가 관련 테스트를 직접 실행하고, PR의 GitHub Actions CI가 모두 통과하면 팀원 승인 0명 기준으로 머지합니다. GitHub에 필수 검사가 설정돼 있으면 해당 검사도 통과해야 합니다.
- 배포할 기능이 `develop`에 모이면 기능 간 연동과 필요한 DB 마이그레이션을 검증합니다. 검증을 마친 뒤 `develop → main` 배포 PR을 열고, 팀 리뷰와 명시적인 머지 요청을 거쳐 머지합니다.

### GitHub 라벨

라벨은 GitHub 저장소 라벨 목록을 기준으로 하며, 이 표와 다르면 표를 고칩니다.

| 분류 | 라벨 | 붙이는 곳 | 규칙 |
| --- | --- | --- | --- |
| 작업 유형 | `type: feature`·`bug`·`refactor`·`docs`·`test`·`chore` | 이슈·기능 PR | 정확히 하나 |
| 코드 영역 | `area: frontend`·`backend`·`database`·`contracts`·`data-pipelines`·`infra`·`repo` | 이슈·기능 PR | 바꾼 영역 모두 |
| 서비스 | `service: account`·`content`·`discovery`·`insight`·`ops` | 이슈·기능 PR | 소유 서비스([서비스 분담](team/service-roles.md)). 여러 서비스면 모두 |
| 우선순위 | `priority: P0`·`P1`·`P2` | 이슈 | 기획서 우선순위와 같게 |
| 상태 | `status: blocked`·`status: needs-decision` | 이슈·PR | 해당할 때만 지정하고 해소되면 제거합니다. |
| 배포 대상 | `deploy: backend`·`deploy: frontend` | `develop → main` PR | 배포할 대상 모두 |
| 배포 슬롯 | `deploy: blue`·`deploy: green` | `develop → main` PR | 배포 대상이 있으면 **정확히 하나**. 현재 대기(비활성) 슬롯을 선택합니다. |
| 릴리스 버전 | `release: major`·`minor`·`patch` | `develop → main` PR | **정확히 하나**. 병합 시 버전 태그 생성 |

예를 들어 게시글 수정 API의 P0 버그 이슈에는 `type: bug`, `area: backend`, `service: content`, `priority: P0` 라벨을 붙입니다.

#### 배포와 버전 관리

`develop → main` 배포 PR은 아래 순서를 따릅니다.

1. 현재 활성 슬롯을 확인합니다. 최신 [GitHub Release](https://github.com/encore-ai-campus/mlo-03-p3-team3/releases) 설명의 ‘배포 슬롯’과 Jenkins·HAProxy 상태를 대조합니다. 처음 배포라면 팀이 정한 슬롯을 씁니다.
   - **화면과 API는 같은 색을 씁니다.** 슬롯 라벨은 하나뿐이라, 색이 다른 채 두 배포 대상을 함께 붙이면 어느 슬롯을 골라도 한쪽은 대기 중이 아닙니다. 이때 Jenkins는 두 배포를 모두 시작하지 않고, 병합만 된 상태로 남습니다. SNS·관리자·광고주의 화면과 API를 모두 확인합니다.
   - 색이 다르면 라벨을 붙이기 전에 HAProxy에서 한쪽을 전환해 맞춥니다. 전환할 서버가 현재 버전이고 헬스 체크가 정상인지 먼저 확인합니다. 예전 버전이면 현재 버전을 그 서버에 먼저 배포합니다. 그대로 전환하면 서비스가 예전 코드로 돌아갑니다.
2. 배포 대상(`deploy: backend`·`frontend`), **비활성 슬롯**(`deploy: blue` 또는 `deploy: green`), 버전(`release: …`) 라벨을 붙입니다. 프론트·백엔드 계약이 함께 바뀌면 두 대상 라벨을 모두 붙입니다.
3. `Deploy labels` 검사(`.github/workflows/deploy-labels.yml`)가 라벨 조합을 확인합니다. 출발 브랜치가 `develop`이 아니거나 슬롯·버전 라벨이 빠지거나 겹치면 실패합니다. 서버에 배포하는 PR은 README 첫머리의 **기준 버전**도 이번 버전과 같아야 합니다. 배포 PR을 올리기 전에 `develop`에서 버전, 날짜, 바뀐 내용을 고칩니다. 문서만 반영하는 릴리스는 고치지 않아도 됩니다.
4. 팀 리뷰와 명시적 머지 요청 후 병합합니다. Jenkins가 대상·슬롯 라벨대로 대기 슬롯에 배포하고 헬스 체크 후 트래픽을 전환합니다.
5. `Release` 워크플로(`.github/workflows/release.yml`)가 병합 커밋에 `vX.Y.Z` 태그와 릴리스를 만들고 배포 대상·슬롯과 README가 바뀌었는지를 기록합니다. 배포를 확인하면 Jenkins 빌드 번호와 결과를 릴리스 설명에 덧붙입니다.
6. 문제가 생기면 이전 슬롯으로 되돌립니다. 되돌린 사실과 활성 슬롯을 릴리스 설명에 남깁니다.
7. 화면이나 API 한쪽만 배포하거나 되돌리면 두 색이 달라집니다. 릴리스 설명에 화면과 API의 활성 슬롯을 따로 적고, 다음 배포 전에 1번대로 맞춥니다.

버전은 [SemVer](https://semver.org/lang/ko/)를 따르며 1.0 전까지는 `v0.x.y`입니다.

| 라벨 | 버전 변화 | 언제 |
| --- | --- | --- |
| `release: major` | `v1.4.2 → v2.0.0` | 구버전 프론트·클라이언트가 깨지는 API·DB 변경(1.0 이후) |
| `release: minor` | `v0.3.1 → v0.4.0` | 기능 추가, 하위 호환되는 API 추가 |
| `release: patch` | `v0.3.1 → v0.3.2` | 버그 수정, 설정·문서 변경 |

> Jenkins Job은 병합된 PR의 `deploy: blue`·`deploy: green` 라벨을 읽고 HAProxy 상태와 비교합니다. 고른 슬롯이 대기 중이 아니면 배포하지 않습니다. Job 설정 변경은 인프라 담당이 Jenkins에서 진행합니다.

### GitHub 이슈 작성 양식

새 기능이나 버그 수정의 범위가 정해지면 Codex가 같은 작업의 기존 이슈를 확인합니다. 기존 이슈가 있으면 그 번호를 사용하고, 새 작업이면 아래 양식으로 GitHub에 바로 이슈를 등록한 뒤 번호와 링크를 공유합니다.

제목은 `게시글 작성 기능 구현`처럼 할 일을 한 줄로 씁니다. 담당자는 GitHub의 **Assignees**에서 지정합니다.

```markdown
## 목적
- 어떤 기능이 필요하거나 어떤 문제가 있는지 적습니다.

## 작업 범위
- 변경할 화면이나 API를 적습니다. 버그라면 재현 순서와 실제 결과를 적습니다.

## 완료 기준
- [ ] 어떤 동작을 확인하면 이 작업이 끝나는지 적습니다.
```

### PR 작성 양식

제목은 `feat: 게시글 작성 화면과 API 추가`처럼 변경 내용을 한 줄로 씁니다. 기능 PR 본문에는 `관련 이슈 #12`처럼 번호를 적습니다. Codex는 `develop` 머지를 확인한 뒤 이 PR에서 실제로 해결한 이슈를 `completed` 사유로 닫습니다. 배포가 완료 기준인 이슈는 `main` 대상 배포 PR 본문에 `Closes #12`를 사용합니다.

```markdown
## 작업 배경
- 변경이 필요한 이유를 적습니다. 관련 이슈가 있으면 링크합니다.

## 변경 내용
- 추가하거나 수정한 화면, API, 설정을 적습니다.

## 확인 방법과 결과
- 실행한 명령이나 확인 순서와 그 결과를 적습니다.

## 리뷰 참고 (선택)
- 중점적으로 봐줬으면 하는 부분, DB·환경 변수 변경, 화면 캡처 등을 적습니다.
```

## 기능 담당과 API

- 기능 담당자는 화면, API, 테스트를 함께 확인합니다. 공용 API를 바꿀 때는 다른 담당자와 요청·응답 형식, 오류 응답을 맞춥니다.
- API 경로는 `/api`로 시작합니다. [기획서 §5.5](planning/tmi-service-spec.md#55-api-계약-제안)는 경로 제안을 담고 있습니다. 구현된 계약은 해당 앱의 FastAPI `/docs`에서 확인하세요.
- [게시글 API](../services/sns/backend/tmi_sns/modules/posts/router.py)는 `/api/posts`에서 목록 조회(GET)와 작성(POST)을, `/api/posts/{post_id}`에서 상세 조회(GET)·수정(PATCH)·삭제(DELETE)를 처리합니다. 게시글이 없으면 [공통 오류 형식](../services/sns/backend/tmi_sns/core/errors.py)에 따라 HTTP 404와 `{"detail": "게시글을 찾을 수 없습니다.", "code": "NOT_FOUND"}`를 반환합니다.
- [피드 페이지네이션](../services/sns/backend/tmi_sns/modules/feed/router.py)을 변경할 때는 구현 전에 요청 매개변수(`limit`, `cursor`)와 다음 페이지 응답 필드(`next_cursor`)를 함께 합의하세요.

## DB 변경과 PR 전 확인

[확정 ERD](design/erd.md)를 기준으로 개발합니다. 기능 구현 중 설계와 다른 부분이 발견되면 변경 사유와 데이터·API·배포 영향을 공유하고 승인 후 진행합니다. 이미 적용한 SQL은 보존하고 새 번호로 변경을 기록합니다. [신규 설치용 SQL](../database/schema/README.md)은 기존 DB에 재실행하지 않습니다.

- 승인된 DB 테이블 변경은 ERD, ORM 모델, `database/migrations/`의 새 SQL, 신규 설치 SQL과 관련 테스트에 같은 PR로 반영합니다. 격리된 로컬 MariaDB에서 신규 설치와 기존 데이터 업그레이드를 각각 검증하고 관련 조회와 저장을 확인합니다. `main`의 마이그레이션과 충돌하면 각 변경의 담당자가 적용 순서를 함께 정리합니다.
- 무중단 배포 중에는 구·신 코드가 같은 DB를 씁니다. 컬럼 삭제·이름 변경은 한 번에 하지 않고 추가 → 보완 → 전환 → 정리 순서로 나눕니다([팀 추가 가이드라인 §3](team/guideline.md#3-db마이그레이션-규칙)).
- 프론트엔드 변경은 `npm run lint`·`npm test`·`npm run build`와 화면에서, 백엔드 변경은 ruff·pytest와 해당 API의 응답으로 확인합니다. 실행한 명령과 결과는 PR에 적습니다.
- SNS 백엔드를 기본 포트로 직접 실행했다면 `curl -fsS http://127.0.0.1:8000/api/health`로 연결을 확인하세요. 배포 환경의 웹과 API 연결은 HAProxy 주소에서 확인합니다.
