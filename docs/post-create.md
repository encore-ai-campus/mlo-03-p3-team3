# 게시글 작성

[SNS 앱](../services/sns/README.md)에 로그인한 뒤 본인 계정으로 글을 작성하고 저장 결과를 확인합니다. 사진은 선택 사항입니다.

## 로컬 실행

1. [로컬 Compose](../infra/local/README.md)로 시작하거나 [신규 설치 안내](../database/schema/README.md)에 따라 MariaDB를 준비하세요. Compose가 앱까지 실행 중이면 4단계로 이동하세요.
2. 백엔드 실행 환경에 `DATABASE_URL`을 설정하세요. 연결 문자열 형식은 [환경 변수 예시](../services/sns/backend/.env.example)를 참고하세요. 비밀번호에 URL 예약 문자가 포함되어 있으면 퍼센트 인코딩하세요. `DATABASE_URL`을 설정하지 않으면 게시글 작성 API는 `503`을 반환합니다.
3. [로컬 개발 방법](development-guide.md#로컬-개발)에 따라 백엔드와 프론트엔드를 시작하세요. Vite가 `/api` 요청을 `127.0.0.1:8000`의 백엔드로 전달합니다.
4. Vite가 출력한 주소에서 로그인한 뒤 **새 게시물 만들기**를 여세요. 사진을 선택하거나 사진 없이 글쓰기 화면으로 이동하세요.
5. 제목과 본문을 입력하고 **공유하기**를 누르세요. 저장에 성공하면 [작성 화면](../services/sns/frontend/src/views/posts/ComposeView.vue)이 글 상세 화면으로 전환됩니다. 주소의 `#/post/{id}`에서 글 번호를 확인하고 필요하면 MariaDB의 `posts` 테이블과 대조하세요. 실패하면 입력 내용을 유지한 상태에서 오류 안내를 확인하세요.

## API

로그인한 활성 회원의 세션 쿠키와 함께 `POST /api/posts`에 JSON을 전송하세요. 제목은 1~100자, 본문은 1~2,000자이며 서버가 양쪽 공백을 제거한 뒤 길이를 검사합니다.

```json
{"title": "첫 게시글", "content": "안녕하세요!"}
```

성공하면 `201 Created`와 게시글 상세 정보를 반환합니다. 아래는 응답의 일부입니다. 전체 필드는 [SNS OpenAPI](http://localhost:18000/docs)와 [게시글 스키마](../services/sns/backend/tmi_sns/modules/posts/schemas.py)에서 확인하세요.

```json
{"id": 1, "title": "첫 게시글", "content": "안녕하세요!"}
```

### 사진과 태그 추가

1. [미디어 API](../services/sns/backend/tmi_sns/modules/media/router.py)에 사진마다 `POST /api/media?purpose=post` 요청을 보내세요. `multipart/form-data`의 `file` 필드에 파일 하나를 넣습니다.
2. `201` 응답의 `id`를 모아 표시할 순서대로 `media_ids`에 넣으세요. 본인이 올린 미첨부 사진을 중복 없이 최대 4장까지 연결할 수 있습니다.
3. 아래 예시의 `31`과 `32`를 실제 응답 ID로 바꿔 게시글을 작성하세요. `tags`에는 태그를 최대 5개까지 보낼 수 있습니다.

```json
{"title": "산책", "content": "공원에서 찍은 사진입니다.", "media_ids": [31, 32], "tags": ["산책"]}
```

### 수정과 삭제

[게시글 라우터](../services/sns/backend/tmi_sns/modules/posts/router.py)는 작성자 권한을 검사합니다. 삭제를 확인할 때는 개인용 DB에 새로 만든 테스트 글의 ID를 사용하세요.

| 요청 | 동작과 성공 응답 |
| --- | --- |
| `PATCH /api/posts/{post_id}` | `title`, `content`, `tags`, `background_color` 중 하나 이상을 보내세요. `200`과 수정된 글을 반환합니다. 기존 사진은 교체할 수 없습니다. |
| `DELETE /api/posts/{post_id}` | [삭제 처리](../services/sns/backend/tmi_sns/modules/posts/service.py)는 `status`를 `deleted`로 바꾸고 삭제 시각을 기록하며 첨부 사진을 분리합니다. `204 No Content`를 반환합니다. |

본문을 수정하면 태그가 다시 계산됩니다. 본문에 없는 태그를 유지하려면 `tags`도 함께 보내세요.

### 오류 확인

| 응답 | 확인할 사항 |
| --- | --- |
| `401` · `403` | 로그인 세션과 계정 상태를 확인하세요. 수정·삭제는 작성자만 할 수 있습니다. |
| `404` | 글 번호가 맞는지, 이미 삭제된 글인지 확인하세요. |
| `409` | 숨김 처리된 글은 수정할 수 없습니다. 광고는 광고주 앱에서 편집하세요. |
| `422` | 필수 값, 글 번호 형식, 빈 수정 요청, 태그 수, 사진의 소유자와 첨부 상태를 확인하세요. |
| `429` | 회원당 1분에 글 5건, 사진 업로드 20건까지 허용합니다. 잠시 기다린 뒤 다시 시도하세요. |
| `503` | DB 연결과 저장소 상태를 확인하세요. |

## 인증 도입 전 테스트 기록

<details>
<summary>이전 구현의 명령과 응답 보기</summary>

> 아래는 계정 기능이 준비되기 전 작성자 정보 없이 테스트하던 절차입니다. 당시 화면에는 저장 후 글 번호가 표시됐습니다. 현재 앱은 아래 실행 경로, 테스트 플래그, 영구 삭제 방식을 사용하지 않습니다. 이 명령은 실행하지 마세요.

### 게시글 수정 테스트

작성자 권한 검증이 추가되기 전에는 로컬 테스트 DB를 연결하고 `POST_UPDATE_TEST_ENABLED=1`을 설정한 경우에만 수정 API를 사용합니다. 아래 명령은 `DATABASE_URL`을 설정한 뒤 `backend/`에서 실행합니다.

```bash
POST_UPDATE_TEST_ENABLED=1 .venv/bin/python -m uvicorn app.main:app --reload
```

`POST /api/posts`로 만든 테스트 게시글의 ID를 경로에 넣고 바꿀 필드를 전송합니다.

```bash
curl -fsS -X PATCH http://127.0.0.1:8000/api/posts/1 \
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

2. 글쓰기 화면이나 `POST /api/posts`로 삭제할 테스트 글을 새로 만듭니다.
   다른 터미널에서 해당 글 번호를 입력하고 삭제합니다.

   ```bash
   read -r POST_ID
   curl -i -X DELETE "http://127.0.0.1:8000/api/posts/${POST_ID}"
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

</details>
