# 팀 로컬 개발 환경

Docker Compose로 SNS, 관리자, 광고주 앱과 MariaDB를 함께 실행하고 화면, API, DB 연결을 차례로 확인합니다. Docker Desktop 또는 Docker Engine과 Docker Compose 2.23.1 이상을 준비하세요. Python, Node.js, MariaDB 10.11.14는 컨테이너에서 실행합니다.

## 처음 실행할 때

저장소 루트에서 사용하는 셸에 맞는 명령을 실행하세요. 두 예제 모두 `.env`가 없을 때만 복사합니다. 이후 명령은 `infra/local`에서 실행하세요.

**Bash**

```bash
cd infra/local
if [ ! -e .env ]; then cp .env.example .env; fi
```

**Windows PowerShell**

```powershell
cd infra/local
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

1. 새 DB를 만들 때만 `.env`의 `DB_PASSWORD`와 `DB_ROOT_PASSWORD`에 서로 다른 임의의 영문·숫자 조합을 입력하세요. `openssl rand -hex 24`를 두 번 실행해 생성할 수 있습니다. 실제 `.env`는 커밋하지 마세요.
2. 기존 DB 볼륨이 있으면 해당 볼륨을 만들 때 사용한 비밀번호를 유지하세요. `.env`를 잃어버렸다면 기존 값을 복구한 뒤 진행하세요.
3. 다른 앱이나 개인용 `.local-dev`와 겹치는 포트만 `.env`에서 바꾸세요.
4. 컨테이너를 시작하세요. 처음에는 이미지 다운로드와 패키지 설치에 몇 분이 걸릴 수 있습니다.

```bash
docker compose up -d --build
docker compose ps
```

## 연결 확인

`docker compose ps`에서 기동 상태와 공개 포트를 확인하세요. 포트를 바꿨다면 아래 주소에 변경한 값을 사용하세요.

| 앱 | 화면 | OpenAPI 문서 | Vite를 통한 API 응답 |
| --- | --- | --- | --- |
| [SNS](../../services/sns/README.md) | [로그인 또는 피드](http://localhost:15173/) | [18000/docs](http://localhost:18000/docs) | [연결 확인](http://localhost:15173/api/health) |
| [관리자](../../services/admin/README.md) | [관리자 로그인](http://localhost:15174/) | [18001/docs](http://localhost:18001/docs) | [연결 확인](http://localhost:15174/api/health) |
| [광고주](../../services/advertiser/README.md) | [광고주 로그인](http://localhost:15175/) | [18002/docs](http://localhost:18002/docs) | [연결 확인](http://localhost:15175/api/health) |

1. 각 화면이 열리는지 확인하세요. 로그인 전이라면 로그인 화면이 표시될 수 있습니다.
2. 각 OpenAPI 문서에서 해당 앱의 경로가 보이는지 확인하세요. 연결 확인 링크에서 `"status":"ok"`가 나오면 Vue 개발 서버를 통해 FastAPI가 응답한 것입니다.
3. [SNS 공개 피드](http://localhost:15173/api/feed)가 `200`과 목록을 반환하는지 확인하세요. 빈 DB의 목록은 비어 있을 수 있습니다. `503`이면 백엔드와 DB 로그에서 접속 정보와 테이블 오류를 확인하세요.
4. 권한이 있는 계정으로 각 화면에 로그인한 후 [관리자 접근 권한](http://localhost:15174/api/admin/access)과 [광고주 캠페인](http://localhost:15175/api/advertiser/campaigns)을 확인하세요. `401`이면 로그인 세션을, `403`이면 역할과 계정 연결 상태를 확인하세요.

## 자주 쓰는 명령

| 작업 | 명령어 |
| --- | --- |
| 시작 또는 설정 변경 반영 | `docker compose up -d --build` |
| 실행이 중단된 컨테이너까지 확인 | `docker compose ps -a` |
| 최근 로그와 실시간 로그 확인 | `docker compose logs --tail 100 -f` |
| 백엔드 의존성 재설치 | `docker compose up -d --build backend` |
| 프론트엔드 의존성 재설치 | `docker compose restart frontend` |
| DB 접속 | `docker compose exec db mariadb -u sns_user -p tmi` |
| 종료하고 DB 데이터 유지 | `docker compose down` |

Vue와 FastAPI 소스 변경은 자동으로 반영됩니다. 로그 확인은 Ctrl+C로 끝내세요. 앱 하나와 해당 의존 서비스만 띄우려면 다음 중 하나를 실행하세요.

- SNS는 `docker compose up -d --build frontend`를 실행하세요.
- 관리자는 `docker compose up -d --build admin-frontend`를 실행하세요.
- 광고주는 `docker compose up -d --build advertiser-frontend`를 실행하세요.

## DB 초기화와 변경 사항

빈 `erd_v02_data` 볼륨으로 처음 실행할 때 [install.sql](../../database/schema/install.sql)을 한 번 적용하고 [grants.sql](grants.sql)로 로컬 계정 권한을 설정합니다. SNS·공용 DB는 `tmi`, 광고 DB는 `tmi_ads`, 관제·집계 DB는 `tmi_admin`입니다. 앱 계정은 집계 테이블을 읽을 수 있고 감사 로그와 광고비 원장에는 조회와 추가만 가능합니다.

이전 Compose 환경에서도 같은 폴더에서 `docker compose up -d --build`를 실행하세요. 이전 `db_data` 볼륨은 유지됩니다. 새 볼륨은 업무 데이터가 없는 상태로 시작합니다. 이전 `sns_dev` 볼륨을 새 MariaDB에 직접 연결하지 마세요.

기본 접속 정보는 `127.0.0.1:3306`, DB `tmi`, 사용자 `sns_user`입니다. 위의 DB 접속 명령을 실행하고 프롬프트에 `DB_PASSWORD`를 입력한 뒤 설치 결과를 확인하세요.

```sql
SELECT TABLE_SCHEMA, COUNT(*) FROM information_schema.TABLES
WHERE TABLE_SCHEMA IN ('tmi', 'tmi_ads', 'tmi_admin') GROUP BY TABLE_SCHEMA;
```

현재 `install.sql`의 테이블 정의는 `tmi` 25개, `tmi_ads` 14개, `tmi_admin` 36개입니다. 이전 설치 기준인 24개·14개·28개와 차이가 있습니다. 개수가 다르면 [상세 검증 방법](../../database/schema/README.md)에 따라 테이블과 마이그레이션 이력을 확인하세요.

기존 볼륨에는 설치 SQL이나 비밀번호 변경이 자동 반영되지 않습니다. 담당자가 적용 이력을 확인한 뒤 누락된 마이그레이션만 별도로 실행하세요. 신규 설치본에 이미 포함된 SQL은 다시 실행하지 마세요.

**데이터를 유지하려면 `docker compose down`으로 종료하세요.** `docker compose down -v`는 로컬 DB, 미디어, 채팅 사진, 패키지 캐시 볼륨을 삭제합니다.

### 관제 환경 확인

[로컬 시연 데이터](../../docs/admin-prototype.md#로컬-시연-데이터)를 준비한 뒤 `docker compose exec admin-backend python -m tmi_admin.tools.check_console`을 실행하세요. 필수 테이블, 회원·게시글·신고 수, 활성 관리자 유무를 확인합니다. 데이터를 수정하지 않습니다.

## 미디어 저장소 선택

기본값 `STORAGE_BACKEND=local`은 기존 볼륨을 사용합니다. [격리 MinIO](../../docs/minio-media.md)를 사용할 때만 `s3`와 백엔드 전용 설정을 지정하세요. 별도 실습 버킷을 사용하고 사설 CA 파일은 세 백엔드가 읽을 수 있게 마운트하세요.

Compose는 프론트엔드에 저장소 모드만 전달합니다. 세 Vite 서버는 S3 모드의 `/media` 요청을 SNS 백엔드 `http://backend:8000`으로 보냅니다. Compose 밖에서는 `TMI_MEDIA_URL`에 SNS 백엔드 주소를 지정하세요. 프록시는 미디어 요청에서만 인증 헤더를 제거합니다.
