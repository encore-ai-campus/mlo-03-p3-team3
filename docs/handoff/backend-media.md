# 백엔드 handoff: 사진 업로드와 화면 연동 후속 작업

2026-12-21 · 관련 [이슈 #127](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/127)·[PR #128](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/128) · 대상: 안전·운영(`media`), 콘텐츠(`posts`), 계정·관계(`social`), 탐색·소통(`notifications`·`chat`)

[게시글에 사진을 첨부](../post-create.md)하거나 [로컬 저장소를 선택](../../infra/local/README.md#미디어-저장소-선택)할 때는 현재 구현을 따르세요. 이 문서는 화면 구현부터 백엔드 연동까지의 변경 이력과 후속 작업을 보존합니다.

## 현재 구현과 확인이 필요한 항목

| 항목 | 구현 또는 확인 범위 |
| --- | --- |
| 사진 업로드와 삭제 | [미디어 라우터](../../services/sns/backend/tmi_sns/modules/media/router.py)는 `POST /api/media`와 `DELETE /api/media/{media_id}`를 제공합니다. [의존성](../../services/sns/backend/requirements.txt)에 Pillow와 python-multipart가 포함됩니다. |
| 글과 사진 연결 | [미디어 서비스](../../services/sns/backend/tmi_sns/modules/media/service.py)는 본인이 올린 미첨부 사진을 연결하고 글 삭제 시 사진을 분리합니다. 장기 미첨부 사진을 정리하는 별도 배치(BE-MED-03)의 실행 여부는 확인되지 않았습니다. |
| 저장소와 프록시 | [Nginx 설정 사본](../../infra/nginx/README.md)과 [격리 MinIO 안내](../minio-media.md)가 있습니다. 아래 서버 미적용 표시는 당시 기록이며 현재 서버 적용 여부는 이 문서에서 판단할 수 없습니다. |
| 채팅 사진 | [채팅 라우터](../../services/sns/backend/tmi_sns/modules/chat/router.py)는 `POST /api/rooms/{room_id}/messages/attachment`로 첨부를 받습니다. 일반 메시지의 `message_type`은 여전히 `text`와 `post_share`를 받습니다. |
| 응답 필드 제안 | [알림](../../services/sns/backend/tmi_sns/modules/notifications/schemas.py)의 `followed_by_me`와 [대화방](../../services/sns/backend/tmi_sns/modules/chat/schemas.py)의 `created_by`는 각 응답 모델에 직접 정의되어 있지 않습니다. |

## 2026년 12월 21일 인수인계 배경

PR #128에서 프론트엔드는 사진 선택·검사·미리보기와 `POST /api/media` 호출을 구현했습니다. 당시에는 백엔드에 미디어 API가 없어 사진을 붙이면 “사진 저장소가 아직 준비되지 않았어요”라는 안내가 나왔고 사진 없는 글만 등록할 수 있었습니다.

아래 0절은 후속 브랜치의 진행 상황입니다. 1~9절은 프론트엔드 수정 없이 사진을 연결하기 위해 제안한 당시의 계약과 작업 순서입니다.

## 0. 진행 상황 (feat/be-media)

| 항목 | 상태 |
| --- | --- |
| `POST /api/media`·`DELETE /api/media/{id}` (§2) | 구현. 상세용(가로 최대 1600px)과 목록용(480px) WebP 두 벌 저장, 응답에 `thumb_url` 추가 |
| 설정 (§3) | 구현. 경로는 **선택 2** `posts/{year}/{month}/{uuid}.{ext}`(DB로만 게시물 연결). `{post_id}`를 넣으면 `pending`으로 채운다 |
| `media_ids`·`PostDetail.media`·`thumbnail_url`·글 삭제 연동 (§4) | 구현. 작은 사진이 있으면 목록에서 먼저 사용한다 |
| 프로필 사진 (§4) | 구현. 올리기, 변경, 제거, 공개 프로필 응답 |
| 미첨부 정리 배치 (§4) | 미구현(BE-MED-03) |
| 로컬 Compose (§6) | 구현. `MEDIA_SERVE_LOCAL=1`이면 FastAPI가 `/media/` 제공 |
| 서버 NFS·Nginx (§5) | 미적용(인프라 작업) |

목록용 사진은 DB 컬럼을 늘리지 않고 상세 키에서 이름만 바꾼 키(`<uuid>_t480.webp`)에 둔다.

## 1. 이미 있는 것

| 항목 | 위치 | 상태 |
| --- | --- | --- |
| `media_assets` 테이블 | [install.sql](../../database/schema/install.sql) · [ERD §4](../design/erd.md) | 설치됨. **DB 변경 없이** 쓸 수 있다 |
| `MediaAsset` ORM | `services/sns/backend/tmi_sns/modules/posts/models.py` | 있음 |
| `profiles.avatar_media_id` | `services/sns/backend/tmi_sns/modules/accounts/models.py` | 있음(FK → media_assets) |
| `PostDetail.media`, `PostSummary.thumbnail_url`, `UserSummary.avatar_url` | `posts/schemas.py`, `common/schemas.py` | 필드만 있고 항상 비어 있음 |
| `services/sns/backend/tmi_sns/modules/media/` | 모듈 폴더 | `.gitkeep`만 있음 |
| API 계약 | [사용자 API §2 POST /api/media](../design/api-spec-user.md) | 정의됨 |

## 2. 만들 API (안전·운영 · BE-MED-01·02·04)

### POST /api/media

- 인증: 회원(`ActiveUser`). 빈도 제한을 둔다(제안: 회원별 1분 20장).
- 요청: `multipart/form-data`, 필드 이름 `file`. 프론트는 `Content-Type`을 직접 넣지 않는다(브라우저가 boundary를 붙인다).
- 검사(서버가 최종): 확장자·`Content-Type`이 아니라 **파일 내용(시그니처)**으로 JPEG·PNG·WebP만 허용, 5MB 초과 거부. SVG·GIF·HEIC는 지금 받지 않는다(SVG는 스크립트 위험).
- 처리: EXIF(위치 정보) 제거, 너비·높이 기록, 원본보다 크게 늘리지 않는다. 저장 형식은 WebP를 권장한다.
- 저장: `media_assets`에 `kind=image`, `status=uploaded`, `owner_id=현재 회원`, `post_id=NULL`.
- 응답 `201`: `{ "id": 12, "url": "/media/…", "width": 1080, "height": 720, "status": "uploaded" }`
- 오류: 형식 422, 크기 413 또는 422, 미인증 401, 정지 회원 403, 저장 실패 503. 본문은 `{"detail": "사용자에게 보일 한국어"}`(프론트가 그대로 보여 준다).

### DELETE /api/media/{id}

- 업로더 본인만, `status=uploaded`(아직 글에 안 붙은 것)만 삭제. 남의 것은 404, 첨부된 것은 409. 응답 204.

### 파일 제공 `GET /media/...`

- HAProxy는 `/api`만 FastAPI로 보내므로 `/media/`는 Nginx가 정적 파일로 제공한다.
- 저장 키는 추측할 수 없는 UUID로 만든다. 숨김·삭제 글의 사진 접근 차단(BE-MED-04)은 1차에서는 키를 추측하기 어렵게 하는 것으로 대신한다.

## 3. 설정 (core/config.py · .env.example)

```env
STORAGE_BACKEND=local
MEDIA_ROOT=/srv/tmi/media
MEDIA_URL_PREFIX=/media/
POST_MEDIA_PATH=posts/{year}/{month}/{post_id}/{uuid}.{ext}
PROFILE_MEDIA_PATH=profiles/{user_id}/{uuid}.{ext}
```

- `Settings`에 위 값을 추가하고, 값이 없으면 `POST /api/media`가 503을 낸다(기존 DB 미설정 관례와 같음).
- 응답 `url` = `MEDIA_URL_PREFIX` + `storage_key`.

> **결정 필요 · 경로의 `{post_id}`:** 사진은 글을 올리기 **전에** 업로드되므로(`post_id=NULL`) 업로드 시점에는 게시물 번호가 없다. 둘 중 하나를 정한다.
> 1. 업로드할 때 `posts/{year}/{month}/pending/{uuid}.{ext}`에 두고, 글에 붙일 때 `{post_id}/` 아래로 옮기며 `storage_key`를 바꾼다(파일 이동 실패 시 처리 필요).
> 2. 경로를 `posts/{year}/{month}/{uuid}.{ext}`로 바꾸고 게시물 연결은 DB(`media_assets.post_id`)로만 한다(권장: 단순하고 옮길 일이 없다).

## 4. 게시물·프로필 연결

| 작업 | 담당 | 내용 |
| --- | --- | --- |
| `PostCreate.media_ids` | 콘텐츠 | 선택, 최대 4개. 본인 소유·`status=uploaded`만 허용(아니면 422). 글 저장과 **같은 트랜잭션**에서 `post_id`·`sort_order`·`status=attached`를 채우고 `post.created` outbox에 함께 기록. 지금 `PostCreate`에 필드가 없어 프론트가 보낸 `media_ids`는 무시된다 |
| `PostDetail.media` | 콘텐츠 | `id`, `kind`(`image`·`video`), `url`, `thumb_url`, `width`, `height`. `sort_order` 순 |
| `PostSummary.thumbnail_url`·`thumbnail_kind` | 콘텐츠 | 첫 첨부 파일의 표시 URL과 종류. 작은 사진 파일이 없는 사진과 영상은 원본 URL을 사용한다 |
| 글 삭제 | 콘텐츠 | 글이 `deleted`가 되면 연결 사진도 `status=deleted` |
| 프로필 사진 | 계정·관계 | `PATCH /api/me/profile`에 `avatar_media_id`(본인 업로드만), `UserSummary.avatar_url` 채우기. 저장 경로는 `PROFILE_MEDIA_PATH` |
| 미첨부 정리 | 안전·운영 | 24시간 지난 `uploaded`를 지우는 배치(BE-MED-03, P1) |

## 5. 서버 저장소 (Blue/Green)

FastAPI 2대(`fastapi-01`·`fastapi-02`)가 각자 자기 디스크에 저장하면, 전환 뒤 다른 서버에서 올린 사진이 보이지 않는다. 공용 저장소가 필요하다.

| 서버 | 역할 | 연결 |
| --- | --- | --- |
| storage vm (NFS) | 사진 원본 보관 | `/srv/tmi/media` 공유 |
| fastapi-01·02 | 업로드 저장 | NFS를 **읽기·쓰기**로 `MEDIA_ROOT`에 연결 |
| nginx-01·02 | `/media/` 제공 | NFS를 **읽기 전용**으로 연결, `location /media/ { alias /srv/tmi/media/; }` |

- 실제 서버 주소와 계정은 이 문서와 Git에 적지 않는다. 서버 설정 사본은 비밀값을 뺀 채 `infra/nginx/`에 둔다(현재 `.gitkeep`만 있음).
- 업로드 크기 제한: Nginx·HAProxy의 요청 본문 한도가 5MB보다 커야 한다(예: Nginx `client_max_body_size 6m`).
- 배포 순서: NFS 연결과 Nginx `/media/` 설정 → 백엔드 배포. 반대로 하면 업로드는 되는데 사진이 404가 된다.

## 6. 로컬 개발

- `infra/local/compose.yaml`의 backend에 사진용 볼륨을 추가하고 `MEDIA_ROOT`를 그 경로로 둔다. Vite 개발 서버에서는 `/media` 요청도 backend로 넘기거나 FastAPI에서 로컬 전용 정적 경로를 연다.
- 확인용 사진은 직접 만든 합성 이미지만 쓴다.

## 7. 의존성 (requirements.txt)

| 패키지 | 이유 |
| --- | --- |
| `python-multipart` | FastAPI가 `multipart/form-data`(`UploadFile`)를 읽는 데 필요. 지금 없다 |
| `Pillow` | 파일 내용 확인, EXIF 제거, WebP 변환, 너비·높이 계산 |

새 의존성은 PR에 필요성과 영향을 적고 안전·운영 확인을 받는다([팀 가이드라인 §8](../team/guideline.md#8-pr리뷰배포)).

## 8. 함께 고치면 좋은 API

| API | 담당 | 내용 | 이유 |
| --- | --- | --- | --- |
| `GET /api/me/notifications` | 탐색·소통 | 항목에 `followed_by_me` 추가(팔로우 알림만) | 알림 패널의 "맞팔로우" 버튼이 이미 팔로우한 상대에게도 보인다 |
| `RoomResponse` | 탐색·소통 | `created_by`(handle) 추가 | 대화 정보에 방장을 표시할 수 없다 |
| 채팅 사진 | 탐색·소통 | `message_type`에 `image` 추가(ERD에는 있음, 스키마는 `text`·`post_share`만) | handoff 메시지 화면의 사진 보내기(P1) |

## 9. 테스트 기준

`tests/backend/tests/media/`에 다음을 둔다([팀 가이드라인 §5](../team/guideline.md#5-테스트-규칙)).

- 정상: PNG·JPEG·WebP 업로드 201, 응답 `url`로 파일이 저장됨, EXIF 제거
- 검증 실패: 확장자만 바꾼 파일, SVG, 5MB 초과 → 422(또는 413)
- 권한: 미인증 401, 정지 회원 403, 남의 미디어 삭제 404, 남의 `media_ids`로 글 작성 422
- 반복: 같은 `media_id`를 두 글에 붙이면 두 번째는 422
- 트랜잭션: 글 저장이 실패하면 `media_assets`가 `uploaded`로 남음
- 프론트 연동 확인: 로컬 Compose에서 만들기 → 사진 1~4장 → 공유하기 → 피드·상세·프로필 격자에 사진 표시
