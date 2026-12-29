# 팀 로컬 개발 환경

Docker Desktop 또는 Docker Engine과 Docker Compose 2.23.1 이상을 사용한다. Python, Node.js, MariaDB 10.11.14는 컨테이너에서 실행한다.

## 처음 실행할 때

프로젝트 루트에서 다음 명령을 실행한다. 이미 `.env`가 있다면 복사 단계를 건너뛴다.

```bash
cd infra/local
cp .env.example .env
```

Windows PowerShell에서는 `Copy-Item .env.example .env`로 복사할 수 있다.

1. `.env`의 `DB_PASSWORD`와 `DB_ROOT_PASSWORD`에 서로 다른 임의의 영문·숫자 조합을 입력한다. `openssl rand -hex 24`를 두 번 실행하면 각각 생성할 수 있다. 실제 `.env`는 Git에 올리지 않는다.
2. 다른 서비스가 같은 포트를 쓰고 있다면 `.env`에서 해당 포트만 변경한다. 개인용 `.local-dev`도 실행 중이면 겹치는 포트를 변경한다.
3. 아래 명령으로 실행한다. 처음에는 이미지 다운로드와 패키지 설치에 몇 분 걸릴 수 있다.

```bash
docker compose up -d --build
docker compose ps
```

이후에도 `infra/local`에서 명령을 실행한다.

| 서비스 | 기본 접속 주소 |
| --- | --- |
| SNS | http://localhost:15173 · http://localhost:18000/docs |
| 관리자 | http://localhost:15174 · http://localhost:18001/docs |
| 광고주 | http://localhost:15175 · http://localhost:18002/docs |
| MariaDB | `127.0.0.1:3306` · DB `tmi` · 사용자 `sns_user` |

[연결 확인](http://localhost:15173/api/health)에서 `"status":"ok"`가 나오면 Vue 개발 서버에서 FastAPI까지 연결된 상태다. 포트를 변경했다면 주소에도 변경한 값을 사용한다.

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

Vue와 FastAPI 소스 수정은 자동 반영된다. 일부 프로젝트만 실행할 때는 `docker compose up -d --build frontend`, `docker compose up -d --build admin-frontend`, `docker compose up -d --build advertiser-frontend` 중에서 선택한다. 로그 확인은 Ctrl+C로 끝낸다.

## DB 초기화와 변경 사항

처음 실행할 때 새 볼륨 `erd_v02_data`에 [install.sql](../../database/schema/install.sql)을 한 번 적용하고 [grants.sql](grants.sql)로 로컬 계정 권한을 설정한다. SNS·공용 DB는 `tmi`, 광고 DB는 `tmi_ads`, 관제·집계 DB는 `tmi_admin`이다. 앱 계정은 집계 테이블을 읽을 수 있고 감사 로그와 광고비 원장에는 조회와 추가만 가능하다.

이전 Compose 사용자는 같은 폴더에서 `docker compose up -d --build`를 실행한다. 이전 `db_data` 볼륨은 보존되며 새 DB는 빈 업무 데이터로 시작한다. 기존에 실행 중인 개인용 Compose와 포트가 겹치면 `.env`의 포트를 바꾼다.

DB에 접속해 `DB_PASSWORD`를 입력한 뒤 아래 명령으로 설치 결과를 확인한다.

```sql
SELECT TABLE_SCHEMA, COUNT(*) FROM information_schema.TABLES
WHERE TABLE_SCHEMA IN ('tmi', 'tmi_ads', 'tmi_admin') GROUP BY TABLE_SCHEMA;
```

`tmi` 24개, `tmi_ads` 14개, `tmi_admin` 28개가 나오면 정상이다. [상세 검증 방법](../../database/schema/README.md)도 참고한다.

기존 볼륨에는 설치 SQL이나 비밀번호 변경이 자동 반영되지 않는다. 이후 스키마 변경은 담당자가 적용 이력을 확인하고 누락된 마이그레이션만 별도 실행한다. 신규 설치본에 이미 포함된 SQL을 다시 실행하지 않는다.

**`docker compose down -v`는 로컬 DB 데이터와 패키지 캐시까지 삭제한다.** 데이터를 보존하려면 `-v` 없이 종료한다.

### 관제 환경 확인

시연 데이터 생성 후 `docker compose exec admin-backend python -m tmi_admin.tools.check_console`로 필수 테이블, 회원·게시글·신고 수, 활성 관리자 유무를 확인한다. 이 검사는 데이터를 수정하지 않는다. 이전 `sns_dev` 볼륨을 새 MariaDB에 직접 연결하지 않는다.

## 미디어 저장소 선택

기본 `STORAGE_BACKEND=local`은 기존 볼륨을 사용한다. [격리 MinIO](../../docs/minio-media.md)를 사용할 때만 `s3`와 백엔드 전용 설정을 지정한다. 별도 실습 버킷을 사용하고 사설 CA 파일은 세 백엔드가 읽을 수 있게 마운트한다. Compose는 프론트엔드에 모드만 전달한다. 세 Vite 서버는 S3 모드의 `/media` 요청을 SNS `http://backend:8000`으로 보낸다. Compose 밖에서는 `TMI_MEDIA_URL`에 SNS 백엔드 주소를 지정한다. 미디어 요청에서만 인증 헤더를 제거한다.
