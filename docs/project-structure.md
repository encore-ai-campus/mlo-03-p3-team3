# 프론트엔드·백엔드 폴더 구조

`frontend/`는 Vue 화면을 만드는 곳이고, `backend/`는 화면에서 호출하는 FastAPI API와 서비스 로직을 만드는 곳입니다.

## 프론트엔드

```text
frontend/
├── index.html       # Vue 앱을 불러오는 HTML
├── public/          # 그대로 제공하는 정적 파일
└── src/
    ├── main.js      # Vue 앱 생성과 마운트
    ├── App.vue      # 앱의 루트 컴포넌트
    ├── views/       # 로그인, 피드처럼 URL에 연결되는 화면
    ├── components/  # 게시글 카드, 버튼 같은 화면 구성 요소
    ├── router/      # URL과 화면 연결
    ├── api/         # 백엔드 API 호출
    ├── stores/      # 로그인 상태처럼 여러 화면에서 공유하는 데이터
    ├── composables/ # 여러 컴포넌트에서 재사용하는 Vue 로직
    └── assets/      # 화면에서 사용하는 이미지와 스타일
```

## 백엔드

`posts/` 아래 파일은 기능을 구현할 때 추가할 예시입니다.

```text
backend/
├── app/
│   ├── main.py      # FastAPI 실행 시작점과 /api/health
│   ├── core/        # 앱 공통 설정
│   ├── db/          # MariaDB 연결과 ORM 세션
│   └── modules/
│       ├── accounts/ # 회원가입, 로그인, 프로필
│       ├── posts/    # 게시글, 댓글
│       │   ├── __init__.py   # Python 패키지 표시
│       │   ├── router.py     # API 경로와 HTTP 요청 처리
│       │   ├── schemas.py    # 요청 데이터 검증과 응답 형식
│       │   ├── service.py    # 작성 권한 확인 등 기능 로직
│       │   ├── models.py     # 게시글 테이블의 ORM 모델
│       │   └── repository.py # DB 조회·저장 코드가 커지면 분리
│       ├── social/   # 팔로우, 좋아요
│       └── feed/     # 피드 조회, 정렬
├── migrations/      # DB 테이블 구조 변경 이력
└── tests/           # 백엔드 테스트
```

`accounts/`, `social/`, `feed/`도 같은 패턴으로 필요한 파일을 추가합니다. 예를 들어 `feed/`가 기존 게시글과 팔로우 데이터를 조회하는 기능이라면 `router.py`, `schemas.py`, `service.py`부터 시작하면 됩니다.

예를 들어 게시글 기능을 만들면 화면은 `frontend/src/views/`, API 호출 코드는 `frontend/src/api/`, 서버 로직은 `backend/app/modules/posts/`에 둡니다.

`frontend/src/features/`는 초기 폴더 구성에 있었던 경로로, 현재 `.gitkeep`만 들어 있습니다.

게시글 작성 화면, API와 MariaDB 마이그레이션 실행 방법은 [게시글 작성](post-create.md)을 참고합니다.
