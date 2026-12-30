# TMI SNS

회원가입, 피드 조회, 글쓰기, 채팅을 제공합니다. 공개 피드는 로그인 전에도 읽을 수 있습니다.

DB와 앱을 함께 실행하려면 [로컬 Compose](../../infra/local/README.md)를 사용하세요. 아래에서는 MariaDB를 준비한 뒤 백엔드와 프론트엔드를 각각 실행합니다.

| 실행 방법 | 화면 | FastAPI 문서 |
| --- | --- | --- |
| 직접 실행 | [localhost:5173](http://localhost:5173/) | [localhost:8000/docs](http://localhost:8000/docs) |
| Compose | [localhost:15173](http://localhost:15173/) | [localhost:18000/docs](http://localhost:18000/docs) |

## 백엔드

`services/sns/backend/`에서 Python 3.12 이상 가상환경을 활성화하고 셸에 환경 변수를 설정하세요.

- `DATABASE_URL`에 로컬 MariaDB 연결 문자열을 지정하세요.
- 로컬 HTTP 환경에서는 `COOKIE_SECURE=0`과 `ALLOWED_ORIGINS=http://localhost:5173`을 사용하세요.

```bash
python -m pip install -r requirements.txt
python -m uvicorn main:app --port 8000
```

컨테이너로 실행하려면 같은 폴더에서 다음 명령을 사용하세요. 이 예제로는 앱 기동을 확인할 수 있습니다. DB 요청도 확인하려면 컨테이너에서 접근 가능한 `DATABASE_URL`과 위 설정을 개인 환경 파일에 저장하고 이미지 이름 앞에 `--env-file <파일 경로>`를 추가하세요.

```bash
docker build -t tmi-sns .
docker run --rm -p 127.0.0.1:8000:8000 tmi-sns
```

## 프론트엔드

새 터미널에서 `services/sns/frontend/`로 이동하고 Node.js 24로 실행하세요.

```bash
npm ci
npm run dev
```

[Vite](frontend/vite.config.js)는 `/api` 요청을 기본적으로 `http://127.0.0.1:8000`에 전달합니다. API 주소를 바꾸려면 실행 전에 `TMI_BACKEND_URL`을 설정하세요.

## 연결 확인

직접 실행한 화면에서 [`GET /api/health`](http://localhost:5173/api/health)의 `status`가 `ok`이면 Vite를 통해 백엔드가 응답한 것입니다.

[공개 피드](http://localhost:5173/api/feed)에서 `200`과 목록을 확인하세요. 새 DB에서는 목록이 비어 있어도 정상입니다. 로그인하지 않은 상태에서 채팅방 목록(`GET /api/rooms`)을 요청하면 `401`을 반환합니다.

회원가입 후 로그인하고 [게시글 작성](../../docs/post-create.md)에 따라 글을 등록하세요. `POST /api/posts`가 `201`과 글 번호를 반환하면 저장에 성공한 것입니다.

## 테스트와 API

`frontend/`에서 `npm run lint`, `npm run test`, `npm run build`를 실행하세요. 백엔드 검사 환경은 [공통 개발 규칙](../../docs/development-guide.md#검사와-ci)을 따르세요. [API 설계 문서](../../docs/design/api-spec-user.md)와 상단의 FastAPI 문서에서 요청과 응답을 확인할 수 있습니다.
