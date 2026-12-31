# AGENTS.md

## 1. 프로젝트 개요

- 본 프로젝트는 클린 SNS와 통합 관제 시스템 TMI를 개발한다. 배포 프로젝트는 services/sns, services/admin, services/advertiser에 둔다. 기준 기획서는 [docs/planning/tmi-service-spec.md](docs/planning/tmi-service-spec.md)다.
- 기능은 5개 서비스(계정·관계, 콘텐츠, 탐색·소통, 데이터·통계, 안전·운영)로 나누며 소유 경로는 [서비스 분담](docs/team/service-roles.md)을 따른다.
- 프론트엔드는 Vue, 백엔드는 FastAPI를 사용한다.
- 데이터베이스는 MariaDB를 사용한다.
- 모든 설명과 작업 결과는 한국어로 작성한다.

## 2. 작업 전 확인

- README.md를 확인한다.
- docs/project-structure.md를 확인한다.
- 설치·실행 명령과 협업 절차는 [공통 개발 규칙](docs/development-guide.md)을 확인한다.
- docs/ 하위의 관련 개발 규칙과 명세를 확인한다. 공통 규칙을 보완하는 API·DB·테스트·배포 규칙은 [팀 추가 가이드라인](docs/team/guideline.md)에 있다.
- 작업에 맞는 팀 공용 스킬([docs/team-skills.md](docs/team-skills.md))이 있으면 사용한다.
- 기존 코드와 폴더 구조를 파악한 후 작업한다.
- 작업 전 git status를 확인한다.

## 3. 공통 개발 원칙

- 요청받은 기능의 범위 내에서 작업한다.
- 기존 프로젝트 구조와 코드 스타일을 유지한다.
- 불필요한 추상화와 과도한 설계를 피한다.
- 중복 코드는 공통 함수 또는 컴포넌트로 분리한다.
- 요청과 관계없는 파일을 임의로 수정하지 않는다.
- 다른 개발자가 작성한 변경 사항을 보존한다.
- 새로운 라이브러리 도입 시 필요성과 영향을 설명한다.

## 4. 백엔드 규칙

- 각 서비스의 `backend/tmi_<서비스>/modules` 아래 기능별로 개발한다.
- router.py는 HTTP 요청과 응답을 담당한다.
- schemas.py는 Pydantic 기반 데이터 검증을 담당한다.
- service.py는 비즈니스 로직을 담당한다.
- models.py는 ORM 모델을 담당한다.
- DB 접근 로직이 커지면 repository.py로 분리한다.
- 환경설정은 백엔드 패키지의 core에서 관리한다.
- DB 연결은 백엔드 패키지의 db에서 관리한다.
- 인증 및 권한 검증을 서버에서 수행한다.
- 서비스별 배포·개발 의존성은 각 `backend/requirements.txt`와 `backend/requirements-dev.txt`에서 관리한다. 교차 서비스 검증 환경은 `tests/backend/requirements.txt`를 사용한다.
- 테스트는 `tests/backend/tests/<모듈>/test_*.py`에 둔다. 린트·포맷은 ruff, 테스트는 pytest를 사용한다(설정은 각 백엔드와 테스트 경로의 `pyproject.toml`).
- 게시글 표준 경로는 `/api/posts`다.

## 5. 프론트엔드 규칙

- Vue Composition API와 script setup을 사용한다.
- API 호출은 src/api에서 관리한다.
- 공통 UI는 src/components에서 관리한다.
- 페이지는 각 서비스의 frontend/src/views/에서 관리한다. 관리자 관제 화면은 services/admin/frontend/src/views/admin에 둔다. 레이아웃은 src/layouts에 둔다.
- 공통 상태는 src/stores에서 관리한다.
- 기존 디자인과 컴포넌트를 우선 활용한다.
- HAProxy가 `/api` 요청을 FastAPI로 직접 전달하므로 프론트엔드에서는 `/api`로 시작하는 상대 경로를 사용한다.
- 프론트엔드 의존성을 변경하면 `frontend/package.json`과 `frontend/package-lock.json`을 함께 갱신한다.
- 린트는 ESLint(`npm run lint`), 단위 테스트는 Vitest(`npm test`, `frontend/tests/unit/`)를 사용한다. `v-html`은 사용하지 않는다.

## 6. 데이터베이스 규칙

- 테이블명은 복수형 snake_case를 사용한다.
- 컬럼명은 snake_case를 사용한다.
- [확정 ERD](docs/design/erd.md)를 DB 설계 기준으로 삼는다. 기능 개발 전에 해당 테이블의 ERD, 적용된 SQL, ORM을 대조하고 기존 구조를 우선 사용한다.
- 기능 요청만으로 테이블·컬럼·타입·NULL 허용 여부·기본값·키·제약·인덱스를 임의로 변경하지 않는다. 설계와 구현이 다르거나 변경이 필요하면 차이, 이유, 기존 데이터·API·배포에 미치는 영향과 대안을 보고하고 사용자 승인 후 진행한다.
- 승인된 변경은 ERD, `database/migrations/`의 새 번호 SQL, 관련 ORM과 테스트, [신규 설치 SQL](database/schema/README.md)을 같은 PR에서 동기화한다. 이미 적용한 마이그레이션은 수정하거나 재사용하지 않는다.
- 신규 설치와 기존 데이터 업그레이드를 격리된 MariaDB에서 각각 검증한다. SQL 작성 요청은 공유·운영 DB 실행 권한을 포함하지 않는다.
- 데이터 레이크(`raw`, `clean`, `mart`, `ai`)의 표를 더하거나 바꾸기 전에 `python scripts/verify_lake_tables.py --find <낱말>`로 이미 있는 표를 찾고, [표 규칙](docs/data/table-rules.md)에 따라 활용·열 추가·신규를 정한다.
- 공유 DB의 데이터를 임의로 생성하거나 삭제하지 않는다.
- 명시적인 요청 없이 DROP, TRUNCATE 등을 실행하지 않는다.
- Blue/Green 무중단 배포 중 구·신 코드가 공존하므로 컬럼 삭제·이름 변경은 추가 → 보완 → 전환 → 정리 순서로 나눈다.

## 7. 보안 규칙

- 비밀번호, 토큰, API Key를 하드코딩하지 않는다.
- 실제 환경변수 파일을 Git에 포함하지 않는다.
- 민감한 정보를 로그에 출력하지 않는다.
- 클라이언트가 전달한 사용자 ID만으로 권한을 판단하지 않는다.

## 8. Git 규칙

- main 브랜치에 직접 Push하지 않는다.
- 기능 개발 요청에는 아래 흐름의 이슈 등록, 브랜치 생성, 커밋, 푸시, PR 생성, `develop` 머지와 완료 이슈 종료가 포함된다. 그 밖의 커밋과 푸시는 명시적인 요청이 있을 때 실행한다.
- 기능 PR은 `develop`을 대상으로 한다. 배포에 필요한 기능의 통합 검증을 마치면 `develop`에서 `main`으로 배포 PR을 올린다.
- `main` 대상 배포 PR을 머지할 때는 팀원 리뷰와 명시적인 머지 요청을 확인한다.
- 이슈와 PR을 등록할 때 저장소에 등록된 `type:` 라벨 하나, 작업 범위에 해당하는 `area:` 라벨, 소유 서비스의 `service:` 라벨(이슈에는 `priority:`도)을 [GitHub 라벨 규칙](docs/development-guide.md#github-라벨)에 따라 붙인다.
- `develop → main` 배포 PR에는 배포 대상(`deploy: backend`·`deploy: frontend`), 버전 하나(`release: major`·`minor`·`patch`) 라벨을 붙이고 슬롯(`deploy: blue`·`deploy: green`)은 `Deploy labels` 검사가 붙인 것을 머지 직전에 확인한다. `Deploy labels` 검사가 통과해야 한다. 병합하면 `Release` 워크플로가 `vX.Y.Z` 태그를 만든다([배포와 버전 관리](docs/development-guide.md#배포와-버전-관리)).
- 버전 태그와 GitHub Release는 워크플로가 만든다. 수동으로 태그를 만들거나 지우지 않는다.
- 다른 팀원의 코드를 임의로 삭제하거나 되돌리지 않는다.
- git reset --hard 및 강제 Push를 임의로 실행하지 않는다.
- 새 기능이나 버그 수정 범위가 정해지면 같은 작업의 이슈를 찾는다. 기존 이슈가 없으면 [이슈 작성 양식](docs/development-guide.md#github-이슈-작성-양식)에 따라 이 저장소의 GitHub에 이슈를 바로 등록하고 번호와 링크를 공유한다. 기존 이슈가 있으면 해당 이슈를 사용한다.

### 기능 개발 흐름

1. 기능 범위를 확인하고 위 규칙에 따라 해당 GitHub 이슈를 찾거나 등록한다.
2. 최신 `origin/develop`을 기준으로 `feat/<작업명>` 브랜치를 만든다.
3. 기능을 구현하고 관련 테스트를 직접 실행한다. 테스트가 실패하면 수정한 뒤 다시 실행한다. 검증한 이번 작업의 변경만 커밋한다.
4. 작업 브랜치를 푸시하고 `develop`을 대상으로 [PR 작성 양식](docs/development-guide.md#pr-작성-양식)에 맞춰 PR을 생성한다. 본문에 관련 이슈 번호와 검증 결과를 적고, 이슈와 PR 링크를 공유한다.
5. 관련 테스트와 PR의 GitHub Actions CI(backend·frontend·repo)가 통과하면 팀원 승인 0명 기준으로 `develop`에 머지한다. GitHub에 필수 검사가 설정돼 있으면 해당 검사도 통과한 뒤 머지한다. 검증이 끝나지 않았으면 PR에서 대기 중인 조건을 공유한다.
6. GitHub에서 PR이 머지된 것을 확인하면 이번 PR로 완료한 이슈를 `completed` 사유로 닫고 결과를 공유한다.

## 9. 인프라 및 실행 규칙

- 인프라 설정은 `infra/`(비밀값을 제거한 사본만), 데이터 파이프라인 코드는 `data-pipelines/`, 이벤트 스키마는 `contracts/events/`에 둔다.
- CI는 GitHub Actions(`.github/workflows/ci.yml`), 배포(CD)는 `main` 병합 후 Jenkins가 수행한다. CI 통과와 배포 성공은 따로 확인한다.
- 요청 없이 VM을 생성하거나 삭제하지 않는다.
- 공유 서버의 서비스 및 설정을 임의로 변경하지 않는다.
- 요청 없이 부하 테스트를 실행하지 않는다.
- Kafka 토픽 및 HDFS 데이터를 임의로 삭제하지 않는다.
- 테스트를 위해 실행한 프로세스는 작업 종료 후 정리한다.

## 10. 작업 완료 기준

- 변경한 파일 목록을 설명한다.
- 구현한 기능을 설명한다.
- 가능한 범위에서 관련 테스트를 수행한다. PR 전에는 저장소 루트에서 `python scripts/verify.py`를 실행한다. 테스트 0건, 미실행, 실패를 구분해 보고한다.
- 테스트 결과와 실행 방법을 안내한다.
- 검증하지 못한 사항을 명확히 알린다.
- API, DB 구조 변경 시 관련 문서를 함께 수정한다.
