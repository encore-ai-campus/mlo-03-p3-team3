# TMI 관리자

관리자 호스트에서 운영 계정으로 로그인해 회원과 게시물을 조회하고 신고를 검토합니다. `/api/admin` 아래에서 역할에 따라 관제 메뉴와 통계를 제공합니다.

DB와 앱을 함께 실행하려면 [로컬 Compose](../../infra/local/README.md)를 사용하세요. 아래에서는 MariaDB를 준비한 뒤 백엔드와 프론트엔드를 각각 실행합니다.

| 실행 방법 | 화면 | FastAPI 문서 |
| --- | --- | --- |
| 직접 실행 | [localhost:5174](http://localhost:5174/) | [localhost:8001/docs](http://localhost:8001/docs) |
| Compose | [localhost:15174](http://localhost:15174/) | [localhost:18001/docs](http://localhost:18001/docs) |

## 백엔드

`services/admin/backend/`에서 Python 3.12 이상 가상환경을 활성화하고 셸에 환경 변수를 설정하세요.

- `DATABASE_URL`에 로컬 MariaDB 연결 문자열을 지정하세요.
- 로컬 HTTP 환경에서는 `COOKIE_SECURE=0`과 `ALLOWED_ORIGINS=http://localhost:5174`을 사용하세요.
- 여러 앱을 같은 호스트에서 열 때는 `SESSION_COOKIE_NAME=tmi_admin_session`으로 세션 쿠키를 구분하세요.

```bash
python -m pip install -r requirements.txt
python -m uvicorn main:app --port 8001
```

컨테이너로 실행하려면 같은 폴더에서 다음 명령을 사용하세요. 이 예제로는 앱 기동을 확인할 수 있습니다. DB 요청도 확인하려면 컨테이너에서 접근 가능한 `DATABASE_URL`과 위 설정을 개인 환경 파일에 저장하고 이미지 이름 앞에 `--env-file <파일 경로>`를 추가하세요.

```bash
docker build -t tmi-admin .
docker run --rm -p 127.0.0.1:8001:8000 tmi-admin
```

## 프론트엔드

새 터미널에서 `services/admin/frontend/`로 이동하고 Node.js 24로 실행하세요.

```bash
npm ci
npm run dev
```

[Vite](frontend/vite.config.js)는 `/api` 요청을 기본적으로 `http://127.0.0.1:8001`에 전달합니다. API 주소를 바꾸려면 실행 전에 `TMI_BACKEND_URL`을 설정하세요.

## 연결 확인

직접 실행한 화면에서 [`GET /api/health`](http://localhost:5174/api/health)의 `status`가 `ok`이면 Vite를 통해 백엔드가 응답한 것입니다.

1. 개인용 로컬 DB에만 [시연 계정과 합성 데이터](../../docs/admin-prototype.md#로컬-시연-데이터)를 준비하세요. 공유 DB에서는 시드 명령을 실행하지 마세요.
2. 관리자 화면에 로그인한 뒤 [접근 권한](http://localhost:5174/api/admin/access)에서 `role`과 `sections`를 확인하세요. 세션이 없으면 `401`, 허용되지 않은 역할이면 `403`을 반환합니다.
3. 관리자와 운영자는 회원·게시물·[신고](../../docs/admin-safety.md)를 조회할 수 있습니다. 통계 메뉴는 관리자와 분석가에게 보입니다.

로컬 Compose는 Kafka와 Spark를 시작하지 않습니다. [통계 시연](../../docs/admin-prototype.md#개인용-통계-시연)에서 사용하는 합성 데이터와 실제 배치 결과를 구분하세요. 집계가 비어 있으면 먼저 `GET /api/admin/freshness`에서 집계 시점을 확인하세요.

## 테스트와 API

`frontend/`에서 `npm run lint`, `npm run test`, `npm run build`를 실행하세요. 백엔드 검사 환경은 [공통 개발 규칙](../../docs/development-guide.md#검사와-ci)을 따르세요. [API 설계 문서](../../docs/design/api-spec-admin.md)와 상단의 FastAPI 문서에서 요청과 응답을 확인할 수 있습니다.
