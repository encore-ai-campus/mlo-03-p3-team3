# 공통 개발 규칙

팀 합의용 초안입니다. 코드 위치는 [프로젝트 폴더 구조](project-structure.md), 기획은 [TMI 기획서](planning/tmi-service-spec.md), 서비스 분담과 추가 규칙은 [서비스 분담](team/service-roles.md)·[팀 추가 가이드라인](team/guideline.md)을 참고합니다.

## 로컬 개발

백엔드는 Python 3.12 이상을 사용합니다. 저장소 루트에서 아래 명령을 실행합니다.

```bash
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt   # 서버 의존성 + ruff 등 개발 도구
.venv/bin/python -m uvicorn app.main:app --reload
```

프론트엔드는 Node.js 24를 사용합니다. 저장소 루트에서 아래 명령을 실행합니다.

```bash
cd frontend
npm ci
npm run dev
```

Windows에서는 `.venv/bin/python` 대신 `.venv\Scripts\python.exe`를 씁니다.

환경 변수가 추가되면 `.env.example`에 변수 이름과 예시 값을 적습니다. 실제 비밀번호와 토큰은 각자의 `.env`에 둡니다.

## 검사와 CI

PR 전 저장소 루트에서 전체 검사를 실행합니다. 실패한 단계에서 멈추고 이후 단계는 실행하지 않습니다.

```bash
python scripts/verify.py            # 전체
python scripts/verify.py backend    # backend | frontend | repo
```

| 영역 | 검사 |
| --- | --- |
| backend | `ruff check .`, `ruff format --check .`, `pytest` |
| frontend | `npm run lint`(ESLint), `npm test`(Vitest), `npm run build` |
| repo | `python scripts/verify_team_skills.py`, PR의 `git diff --check` |

GitHub Actions([ci.yml](../.github/workflows/ci.yml))가 `develop`·`main` 대상 PR과 `develop` push에서 같은 검사를 실행합니다. 배포는 `main` 병합 후 Jenkins가 맡습니다(CI는 Actions, CD는 Jenkins). 테스트를 하나도 찾지 못하면 실패로 처리합니다.

## Codex와 Git

[팀 공용 스킬 8종과 사용 예시](team-skills.md)를 참고합니다. 저장소 루트에서 `python scripts/verify_team_skills.py`로 구성을 확인합니다.

- 저장소 루트에서 Codex를 열고 [AGENTS.md](../AGENTS.md)의 공통 지침을 사용합니다. 공용 스킬, 플러그인, MCP를 도입하면 이 문서에 용도와 설정 방법을 기록합니다.
- 최신 `develop`에서 `feat/posts`처럼 기능별 브랜치를 만듭니다. 커밋 메시지는 `feat: 게시글 작성 API 추가`처럼 `유형: 변경 내용` 형식으로 씁니다.
- 기능 PR은 `develop`을 대상으로 엽니다. Codex가 관련 테스트를 직접 실행하고, PR의 GitHub Actions CI가 모두 통과하면 팀원 승인 0명 기준으로 머지합니다. GitHub에 필수 검사가 설정돼 있으면 해당 검사도 통과해야 합니다.
- 배포할 기능이 `develop`에 모이면 기능 간 연동과 필요한 DB 마이그레이션을 검증합니다. 검증을 마친 뒤 `develop → main` 배포 PR을 열고, 팀 리뷰와 명시적인 머지 요청을 거쳐 머지합니다.

### GitHub 라벨

- 이슈와 PR을 등록할 때 GitHub에 이미 있는 `type:` 라벨 하나와 작업 범위에 해당하는 `area:` 라벨을 붙입니다. 예를 들어 게시글 수정 API의 버그라면 `type: bug`와 `area: backend`를 사용합니다. 프론트엔드와 백엔드를 함께 바꾼 PR에는 해당 영역 라벨을 모두 붙입니다.
- `deploy:` 라벨은 `develop → main` 배포 PR에만 붙입니다. PR이 `main`에 머지되면 Jenkins가 해당 라벨에 지정된 대상을 Blue/Green 방식으로 무중단 배포합니다.

| 배포 라벨 | Jenkins 배포 대상 |
| --- | --- |
| `deploy: backend` | FastAPI 백엔드 서버(WAS) |
| `deploy: frontend` | Nginx 웹 서버의 Vue 빌드 파일 |

양쪽을 배포하는 PR에는 두 라벨을 함께 붙입니다. 머지하기 전에 PR의 대상 브랜치와 배포 라벨이 요청받은 배포 범위와 일치하는지 확인합니다.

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
- API는 `/api`로 시작합니다. 게시글은 `/api/posts`를 표준 경로로 씁니다(현재 `POST /api/posts`, `PATCH·DELETE /api/posts/{id}` 구현, 목록 `GET /api/posts`는 미구현). 나머지 경로 제안은 [기획서 §5.5](planning/tmi-service-spec.md#55-api-계약-제안)를 따릅니다.
- 게시글이 없으면 `404`와 `{"detail": "게시글을 찾을 수 없습니다."}`를 반환합니다. 피드 페이지네이션은 구현 전에 요청 파라미터와 다음 페이지 응답 필드를 합의합니다.

## DB 변경과 PR 전 확인

- DB 테이블을 변경하면 ORM 모델과 `backend/migrations/`의 마이그레이션을 같은 PR에 넣습니다. 로컬 DB에 적용한 뒤 관련 조회와 저장을 확인합니다. `main`의 마이그레이션과 충돌하면 각 변경의 담당자가 적용 순서를 함께 정리합니다.
- 무중단 배포 중에는 구·신 코드가 같은 DB를 씁니다. 컬럼 삭제·이름 변경은 한 번에 하지 않고 추가 → 보완 → 전환 → 정리 순서로 나눕니다([팀 추가 가이드라인 §3](team/guideline.md#3-db마이그레이션-규칙)).
- 프론트엔드 변경은 `npm run lint`·`npm test`·`npm run build`와 화면에서, 백엔드 변경은 ruff·pytest와 해당 API의 응답으로 확인합니다. 실행한 명령과 결과는 PR에 적습니다.
- 백엔드 연결은 `curl -fsS http://127.0.0.1:8000/api/health`로 확인합니다. 배포 환경의 웹과 API 연결은 HAProxy 주소에서 확인합니다.
