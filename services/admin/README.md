# TMI 관리자

관리자 호스트에서 운영 계정으로 로그인합니다. 운영 관제와 기존 `/api/admin` API를 제공합니다.

## 백엔드

이 폴더의 `backend/`에서 가상환경을 활성화한 후 실행합니다.

- `DATABASE_URL`은 사용할 MariaDB를 가리킵니다.
- 로컬 개발에서 `COOKIE_SECURE=0`과 `ALLOWED_ORIGINS=http://localhost:5174`을 설정합니다. 환경 변수는 실행 전에 셸에 로드합니다.
- 로컬에서 여러 서비스를 함께 열 경우 `SESSION_COOKIE_NAME=tmi_admin_session`을 설정합니다.

```bash
python -m pip install -r requirements.txt
python -m uvicorn main:app --port 8001
```

같은 `backend/` 디렉터리에서 컨테이너를 빌드하고 실행할 수 있습니다.
DB를 쓰는 요청에는 컨테이너가 접근할 수 있는 `DATABASE_URL`을 설정합니다.

```bash
docker build -t tmi-admin .
docker run --rm -p 127.0.0.1:8001:8000 tmi-admin
```

`GET /api/health`로 앱 기동을 확인합니다.

## 프론트엔드

이 폴더의 `frontend/`에서 Node.js 24로 실행합니다.

```bash
npm ci
npm run dev
```

기본 주소는 http://localhost:5174입니다. 프론트엔드의 API 프록시 대상은 `TMI_BACKEND_URL`로 지정할 수 있습니다. DB까지 묶어 실행하려면 [로컬 Compose](../../infra/local/README.md)를 사용합니다.
