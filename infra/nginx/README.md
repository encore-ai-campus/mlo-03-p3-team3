# Nginx 가상 호스트와 공용 미디어

2026년 12월 24일에 확인한 Nginx 1.24 두 대의 설정 사본입니다. 두 서버에 같은 서비스별 가상 호스트를 두고 [HAProxy](../haproxy/README.md)가 내부 포트를 선택합니다. [세 화면을 배포](../jenkins/README.md#서버-배치와-배포-스크립트)한 뒤에는 각 Host의 정적 파일과 저장 방식별 미디어 경로를 따로 확인하세요.

| 화면 | 설정 | 포트 | 웹 루트 | 미디어 설정 |
| --- | --- | --- | --- | --- |
| SNS | [tmi-sns.conf](sites-available/tmi-sns.conf.example) | 8080 | `/var/www/html` | 포함 |
| 관리자 | [tmi-admin.conf](sites-available/tmi-admin.conf.example) | 8081, 80 | `/var/www/tmi-admin` | 포함 |
| 광고주 | [tmi-advertiser.conf](sites-available/tmi-advertiser.conf.example) | 8082, 80 | `/var/www/tmi-advertiser` | 예제에 추가. 적용본 확인 필요 |

- 8080~8082에서 Host가 포트와 맞지 않으면 [기본 블록](sites-available/tmi-default.conf.example)이 404를 반환합니다.
- 서비스별 블록에 직접 보낸 `/api`·`/api/` 요청과 `/assets/` 아래의 없는 파일은 404를 반환합니다. Vue 화면 경로는 `index.html`로 연결합니다. `/index.html` 요청 시 파일이 없으면 503을 반환합니다.
- [Jenkins 화면 설치 스크립트](../jenkins/install_frontend.sh)는 80번에서 Host별 응답과 배포한 `index.html`을 비교합니다. SNS는 기존 기본 사이트가 이 요청을 받고 관리자와 광고주는 각 가상 호스트가 받습니다.

## 파일 배치

[nginx.conf](nginx.conf.example)는 `/etc/nginx/conf.d/*.conf`와 `/etc/nginx/sites-enabled/*`를 읽습니다. 두 서버 모두 `sites-available` 아래의 `tmi-*.conf` 네 개와 아래 기본 사이트 하나를 `sites-enabled`에서 링크합니다. 백업은 두 include 경로 밖에 둡니다.

공통 파일의 `ssl_protocols`는 원본에 남은 설정입니다. 이 사본의 가상 호스트는 HTTP로 수신하며 외부 HTTPS 연결은 HAProxy에서 처리합니다.

| 서버 | `sites-available/default`에 해당하는 사본 | 80번의 차이 |
| --- | --- | --- |
| 1번 | [default-1](sites-available/default-1.example) | IPv4·IPv6 기본 서버에서 SNS 화면 제공 |
| 2번 | [default-2](sites-available/default-2.example) | 초기 설정의 `/api/` 프록시가 남아 있음 |

2번의 `LEGACY_API_HOST`는 기존 기본 사이트 전용입니다. 서비스별 가상 호스트의 API는 HAProxy에서 처리합니다.

## 미디어와 검증

| 요청 | `STORAGE_BACKEND=local` | `STORAGE_BACKEND=s3` |
| --- | --- | --- |
| 화면과 정적 파일 | 가상 호스트의 웹 루트 | 가상 호스트의 웹 루트 |
| 공개 이미지·동영상 `/media/` | Nginx가 공용 마운트의 파일 제공 | [HAProxy](../haproxy/README.md#요청-경로)가 SNS FastAPI로 전달하고 Nginx 직접 접근 차단 |
| 채팅 첨부 | [SNS 채팅 API](../../docs/minio-media.md#버전과-동작)에서 권한 확인 | 같은 API에서 권한 확인. `/media/chat/` 직접 접근 차단 |

[MinIO 전환](../../docs/minio-media.md) 시 두 노드의 모든 가상 호스트에서 같은 include에 [차단 설정](snippets/tmi-media-s3.conf.example)을 사용합니다. 광고주 사이트와 80번 기본 사이트까지 직접 접근이 404인지 확인합니다.

기본 로컬 모드의 [공통 설정](snippets/tmi-media.conf.example)은 `/media/`를 `/srv/tmi/media/`에 연결합니다. 1번의 로컬 스토리지를 2번이 같은 경로에 NFS로 마운트합니다. 웹 화면을 배포할 때 이 경로에 파일을 복사하지 않습니다. `findmnt -T /srv/tmi/media`로 마운트를 확인하고 양쪽에서 같은 이미지의 HTTP 상태와 크기를 비교합니다.

[빈 변수 목록](.env.example)의 세 Host는 HAProxy와 일치시킵니다. `NGINX_USER`는 워커 실행 계정입니다. 예제는 원본 디렉터리 구조를 보여 주며 `.example` 파일에 실제 값을 채워 커밋하지 않습니다. 치환할 때는 목록에 있는 변수만 지정해 `$uri`, `$host` 등 Nginx 변수를 보존합니다.

저장소 루트에서 `bash infra/haproxy/check-config.sh`를 실행하면 두 서버의 기본 사이트를 각각 포함한 설정을 검사합니다. [검사 환경과 범위](../haproxy/README.md#격리-검사)를 참고합니다.
