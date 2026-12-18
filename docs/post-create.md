# 게시글 작성

홈 화면의 **글쓰기 화면**을 열어 제목과 본문을 입력합니다. 저장이 완료되면 글 번호가 표시되며, 실패하면 입력 내용이 유지됩니다. 계정 기능이 준비되기 전까지는 로컬 개발 환경에서 작성자 정보 없이 사용합니다.

## API

`POST /api/posts1`에 JSON을 전송합니다.

```json
{"title": "첫 게시글", "content": "안녕하세요!"}
```

서버는 앞뒤 공백을 제거한 뒤 제목 1~100자, 본문 1~2,000자를 검증합니다. 저장에 성공하면 `201 Created`와 다음 JSON을 반환합니다.

```json
{"id": 1, "title": "첫 게시글", "content": "안녕하세요!"}
```

유효하지 않은 입력에는 `422`, 저장소를 사용할 수 없거나 저장에 실패하면 `503`을 반환합니다.

### 게시글 수정 테스트

작성자 권한 검증이 추가되기 전에는 로컬 테스트 DB를 연결하고 `POST_UPDATE_TEST_ENABLED=1`을 설정한 경우에만 수정 API를 사용합니다. 아래 명령은 `DATABASE_URL`을 설정한 뒤 `backend/`에서 실행합니다.

```bash
POST_UPDATE_TEST_ENABLED=1 .venv/bin/python -m uvicorn app.main:app --reload
```

`POST /api/posts1`로 만든 테스트 게시글의 ID를 경로에 넣고 바꿀 필드를 전송합니다.

```bash
curl -fsS -X PATCH http://127.0.0.1:8000/api/posts1/1 \
  -H 'Content-Type: application/json' \
  -d '{"title":"수정한 제목"}'
```

`title`과 `content` 중 보낸 값만 바뀌고, 수정된 게시글이 `200`으로 반환됩니다. 게시글이 없으면 `404`, 빈 요청이나 유효하지 않은 값은 `422`, DB를 사용할 수 없으면 `503`을 반환합니다.

### 게시글 삭제 테스트

작성자 권한 검증이 준비되기 전까지 삭제 API는 기본적으로 꺼져 있습니다.
삭제하면 해당 행이 DB에서 영구적으로 삭제됩니다. 로컬 테스트 DB에만 연결하고
공유 환경에서는 `POST_DELETE_TEST_ENABLED`를 설정하지 않거나 `0`으로 유지합니다.

1. 아래 로컬 실행 절차에 따라 `DATABASE_URL`을 설정한 뒤 `backend/`에서 서버를 실행합니다.

   ```bash
   POST_DELETE_TEST_ENABLED=1 .venv/bin/python -m uvicorn app.main:app --reload
   ```

2. 글쓰기 화면이나 `POST /api/posts1`로 삭제할 테스트 글을 새로 만듭니다.
   다른 터미널에서 해당 글 번호를 입력하고 삭제합니다.

   ```bash
   read -r POST_ID
   curl -i -X DELETE "http://127.0.0.1:8000/api/posts1/${POST_ID}"
   ```

| 상황 | 응답 |
| --- | --- |
| 지정한 글 삭제 성공 | `204 No Content` (본문 없음) |
| 없는 글 또는 이미 삭제한 글 | `404` 게시글을 찾을 수 없습니다. |
| 삭제 테스트 비활성화 | `404` 게시글 삭제 테스트가 비활성화되어 있습니다. |
| 글 번호가 정수가 아님 | `422` |
| DB 미설정 또는 삭제 실패 | `503` |

테스트를 마치면 서버를 종료합니다. `backend/`에서 `.venv/bin/python -m pytest -q`를 실행하면
별도의 MariaDB 연결 없이 메모리 내 SQLite에서 게시글 수정과 삭제를 검증할 수 있습니다.

## 로컬 실행

1. 로컬 MariaDB에 개발 데이터베이스를 준비하고, 저장소 루트에서 마이그레이션을 한 번 실행합니다.

   ```bash
   mariadb -h 127.0.0.1 -u sns_user -p sns_dev < backend/migrations/001_create_posts.sql
   ```

2. 백엔드 실행 환경에 `DATABASE_URL`을 설정합니다. 연결 문자열 형식은 [환경 변수 예시](../backend/.env.example)를 참고하세요. 비밀번호에 URL 예약 문자가 포함되어 있으면 퍼센트 인코딩합니다. `DATABASE_URL`을 설정하지 않으면 게시글 작성 API는 `503`을 반환합니다.
3. [로컬 개발 방법](development-guide.md#로컬-개발)에 따라 백엔드와 프론트엔드를 시작합니다. Vite가 `/api` 요청을 `127.0.0.1:8000`의 백엔드로 전달합니다.
4. Vite가 출력한 주소에서 **글쓰기 화면**을 열고 제목과 본문을 등록합니다. 표시된 글 번호로 MariaDB의 `posts` 테이블에서 저장 결과를 확인합니다.
