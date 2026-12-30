# HAProxy 서비스 라우팅

[설정 사본](haproxy.cfg.example)은 2026년 12월 24일에 확인한 HAProxy 2.8의 `/etc/haproxy/haproxy.cfg`를 기준으로 합니다. 주소와 인증서 경로는 [빈 변수 목록](.env.example)으로 분리했습니다. 저장소의 변경은 운영 서버에 자동으로 반영되지 않습니다.

## 요청 경로

HAProxy가 HTTP를 HTTPS로 전환하고 TLS를 처리합니다. 요청의 Host와 경로를 보고 화면은 [Nginx](../nginx/README.md)로, API는 FastAPI로 직접 보냅니다. [배포 시 전환 단위](../jenkins/README.md#서버-배치와-배포-스크립트)는 화면과 API로 나뉩니다. API를 전환하면 아래 세 앱의 FastAPI 풀이 함께 바뀝니다.

| 서비스 | Host 변수 | 화면 풀 · 포트 | API 풀 · 포트 |
| --- | --- | --- | --- |
| SNS | `SNS_HOST` | `nginx-server` · 8080 | `fastapi-server` · 8000 |
| 관리자 | `ADMIN_HOST` | `nginx-admin` · 8081 | `fastapi-admin` · 8020 |
| 광고주 | `ADS_HOST` | `nginx-advertiser` · 8082 | `fastapi-advertiser` · 8010 |

- `/api`, `/api/` 하위 경로와 `/docs`, `/redoc`, `/openapi.json`으로 시작하는 요청이 API 규칙에 해당합니다. SNS 채팅의 `/api/ws/`도 이 경로를 따릅니다.
- 관리자·광고주 API 규칙을 각 화면 규칙보다 먼저 평가합니다. 두 Host에 해당하지 않는 요청은 SNS 풀로 갑니다. 이때 화면은 Nginx 8080에서 Host가 다르면 404가 됩니다. API 접근 권한은 FastAPI에서 확인합니다.
- 화면 검사는 각 Host를 지정해 `GET /`을 호출하고 API 검사는 `GET /api/health`를 호출합니다. 실제 서비스 확인 시에는 인증서가 해당 도메인을 포함하는지, 화면이 참조한 JS가 열리는지, API 응답이 JSON인지도 확인합니다.

[MinIO 전환](../../docs/minio-media.md) 때만 `#S3# ` 표식을 제거합니다. 허용한 세 Host의 미디어 요청은 인증 헤더를 제거한 뒤 SNS FastAPI 풀로 전송합니다. 격리 검사는 두 모드의 설정과 세 HTTPS 호스트의 합성 WebP·MP4 응답, Nginx 직접 접근 차단을 검사합니다.

## 설정값과 슬롯

도메인에는 프로토콜과 포트를 제외한 소문자 호스트명을 넣습니다. `NGINX_1`·`NGINX_2`와 `FASTAPI_1`·`FASTAPI_2`에는 각 서버 주소만 넣습니다. `TLS_PEM_PATH`는 HAProxy에서 읽을 수 있는 인증서 경로입니다. 개인 키와 인증서 파일은 저장소에 넣지 않습니다.

`STATS_BIND`는 통계 리스너의 바인딩 주소입니다. [Jenkins 전환 스크립트](../jenkins/switch_haproxy.py)는 서버 내부에서 `127.0.0.1:9000/stats;csv`를 읽습니다. 검사에서는 루프백에만 바인딩합니다.

사본의 `backup`은 확인 당시 각 풀의 첫 번째 서버에 붙어 있습니다. 실제 활성 서버는 배포 때 달라집니다. 최신 설정과 통계의 활성·대기 표시 및 UP 상태를 함께 확인합니다. [배포 명세](../jenkins/README.md)에 따라 FastAPI 세 풀의 대기 슬롯을 일치시키고 SNS의 풀 이름과 서버 이름을 유지합니다.

## 격리 검사

저장소 루트에서 Bash, Docker, OpenSSL, GNU gettext의 `envsubst`를 사용합니다.

```bash
bash infra/haproxy/check-config.sh
```

[검사 스크립트](check-config.sh)는 문서용 주소와 일회용 인증서로 임시 사본을 만듭니다. HAProxy 2.8에서 `haproxy -c`를, Nginx 1.24에서 기본 사이트 두 종류에 대해 각각 `nginx -t`를 실행합니다. Nginx는 컨테이너 내부에서 예제 화면으로 80번의 Host 분기, 서비스 포트의 SPA 경로, 잘못된 Host의 404 응답까지 검사합니다. 운영 DNS, 인증서 유효성, 백엔드 기동 여부는 별도로 확인합니다.
